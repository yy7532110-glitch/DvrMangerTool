// bridge.cpp - 32-bit bridge for reading DVR raw-partition recordings.
//
// Loads the vendor DiskRead.dll (x86) and exposes a small stdio protocol so a
// 64-bit host process (which cannot load the 32-bit DLL) can enumerate
// partitions / dates / units / bad_units / records (by time or by block/unit)
// and stream raw frames (by record or directly by storage unit).
//
// Build (x86): cl /EHsc /O2 bridge.cpp /link DiskRead.lib
//
// Commands:
//   parts                              -> list media partitions (text lines)
//   dates <part_idx>                   -> list recording dates on partition
//   units <part_idx>                   -> list recording units (blocks)
//   bad_units <part_idx>               -> list damaged/bad units
//   recs  <part_idx> <unit_id>         -> list records & events of a unit
//   search <part_idx> <start_time> <end_time> <chn> [alarm_type]
//                                      -> search records by time/channel/alarm
//   stream <part_idx> <record_id> <chn> <start_time> <end_time>
//          <record_size> <record_type> [seek_sec]
//                                      -> binary frame stream to stdout
//   unit_stream <part_idx> <unit_id> [chn_filter]
//                                      -> direct block/unit frame stream
//
// Text output: one line per item, "ERR <msg>" on failure.
// Frame stream protocol (little-endian, after an optional INFO record):
//   'INF1' + video_type(u8) + resolution(u8) + frame_rate(u8)
//          + audio_type(u8) + bit_rate(u32)
//   'FRM1' + pts(i64,us) + type(u32) + chn(u32) + len(u32) + data[len]
//   'END1'
//

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <io.h>
#include <windows.h>

#include "access_struct.h"

#if defined(BRIDGE_DYNAMIC_DLL)
// MinGW 构建: 运行时解析 DiskRead.dll 的导出, 不链接 MSVC 的 DiskRead.lib
#include "bridge_dynload.h"
#else
#include "DiskRead.h"
#endif

#define MAX_PARTS 32

static PARTITION_INFO g_parts[MAX_PARTS];
static int g_part_count = 0;

static void ensure_parts();

static const unsigned char MAGIC_INF[4] = { 'I', 'N', 'F', '1' };
static const unsigned char MAGIC_FRM[4] = { 'F', 'R', 'M', '1' };
static const unsigned char MAGIC_END[4] = { 'E', 'N', 'D', '1' };

static void set_binary_stdout() {
    _setmode(_fileno(stdout), _O_BINARY);
}

static void build_dev_path(char *buf, int buflen, int part_idx) {
    snprintf(buf, (size_t)buflen, "\\\\.\\PhysicalDrive%d",
             g_parts[part_idx].num);
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

static void ensure_parts() {
    if (g_part_count > 0) return;
    memset(g_parts, 0, sizeof(g_parts));
    g_part_count = DR_GetMediaPartInfo(g_parts);
    if (g_part_count < 0) g_part_count = 0;
}

static RDISK_HANDLE open_search(int part_idx) {
    if (part_idx < 0 || part_idx >= g_part_count) {
        printf("ERR bad part index %d\n", part_idx);
        fflush(stdout);
        return NULL;
    }
    char dev[64];
    build_dev_path(dev, sizeof(dev), part_idx);
    RDISK_HANDLE h = DR_Search_Init(dev, g_parts[part_idx].offset,
                                    g_parts[part_idx].length);
    if (!h) {
        printf("ERR DR_Search_Init failed for PhysicalDrive%d\n",
               g_parts[part_idx].num);
        fflush(stdout);
    }
    return h;
}

static void print_record_item(const RecordItem_t &r) {
    printf("REC %u %u %u %u %u %u %lld\n",
           r.record_id, r.chn, r.start_time, r.end_time,
           r.record_size, r.record_type, r.alarm_type);
}

// ---------------------------------------------------------------------------
// Commands
// ---------------------------------------------------------------------------

static void cmd_parts() {
    ensure_parts();
    for (int i = 0; i < g_part_count; i++) {
        printf("PART %d %lld %lld\n",
               g_parts[i].num, g_parts[i].offset, g_parts[i].length);
    }
    fflush(stdout);
}

static void cmd_dates(int part_idx) {
    ensure_parts();
    RDISK_HANDLE h = open_search(part_idx);
    if (!h) return;
    CCommList<unsigned int> dl;
    int n = DR_GetDateInfo(h, &dl);
    if (n < 0) {
        printf("ERR DR_GetDateInfo failed\n");
        DR_Search_Quit(h);
        fflush(stdout);
        return;
    }
    POS pos = dl.GetHeadPosition();
    while (pos) {
        unsigned int d = dl.GetNext(pos);
        printf("DATE %u\n", d);
    }
    DR_FreeDateInfo(&dl);
    DR_Search_Quit(h);
    fflush(stdout);
}

static void cmd_units(int part_idx) {
    ensure_parts();
    RDISK_HANDLE h = open_search(part_idx);
    if (!h) return;
    CCommList<UnitItem_t> ul;
    int n = DR_GetUnitList(h, &ul);
    if (n < 0) {
        printf("ERR DR_GetUnitList failed\n");
        DR_Search_Quit(h);
        fflush(stdout);
        return;
    }
    POS pos = ul.GetHeadPosition();
    while (pos) {
        UnitItem_t u = ul.GetNext(pos);
        printf("UNIT %u %u\n", u.unit_id, u.unit_time);
    }
    DR_FreeUnitList(&ul);
    DR_Search_Quit(h);
    fflush(stdout);
}

static void cmd_bad_units(int part_idx) {
    ensure_parts();
    RDISK_HANDLE h = open_search(part_idx);
    if (!h) return;
    CCommList<UnitItem_t> ul;
    int n = DR_GetBadUnitList(h, &ul);
    if (n < 0) {
        printf("ERR DR_GetBadUnitList failed\n");
        DR_Search_Quit(h);
        fflush(stdout);
        return;
    }
    POS pos = ul.GetHeadPosition();
    while (pos) {
        UnitItem_t u = ul.GetNext(pos);
        printf("BADUNIT %u %u\n", u.unit_id, u.unit_time);
    }
    DR_FreeBadUnitList(&ul);
    DR_Search_Quit(h);
    fflush(stdout);
}

static void cmd_recs(int part_idx, unsigned int unit_id) {
    ensure_parts();
    RDISK_HANDLE h = open_search(part_idx);
    if (!h) return;
    CCommList<RecordItem_t> rl;
    CCommList<EventItem_t> el;
    int n = DR_SearchUnit(h, unit_id, &rl, &el);
    if (n < 0) {
        printf("ERR DR_SearchUnit failed\n");
        DR_Search_Quit(h);
        fflush(stdout);
        return;
    }
    POS pos = rl.GetHeadPosition();
    while (pos) {
        RecordItem_t r = rl.GetNext(pos);
        print_record_item(r);
    }
    POS epos = el.GetHeadPosition();
    while (epos) {
        EventItem_t ev = el.GetNext(epos);
        printf("EVT %u %u %lld\n", ev.alarm_id, ev.alarm_time, ev.alarm_type);
    }
    DR_FreeSearchUnit(&rl, &el);
    DR_Search_Quit(h);
    fflush(stdout);
}

static void cmd_search(int part_idx, unsigned int start_time,
                       unsigned int end_time, unsigned int chn,
                       long long alarm_type) {
    ensure_parts();
    RDISK_HANDLE h = open_search(part_idx);
    if (!h) return;
    SearchParam_t sp;
    memset(&sp, 0, sizeof(sp));
    sp.start_time = start_time;
    sp.end_time = end_time;
    sp.chn = chn;
    sp.alarm_type = alarm_type;

    CCommList<RecordItem_t> rl;
    int n = DR_Search(h, &sp, &rl);
    if (n < 0) {
        printf("ERR DR_Search failed\n");
        DR_Search_Quit(h);
        fflush(stdout);
        return;
    }
    POS pos = rl.GetHeadPosition();
    while (pos) {
        RecordItem_t r = rl.GetNext(pos);
        print_record_item(r);
    }
    DR_FreeSearch(&rl);
    DR_Search_Quit(h);
    fflush(stdout);
}

static void write_info_header(const EncodeParam_t &ep) {
    fwrite(MAGIC_INF, 1, 4, stdout);
    unsigned char vt = ep.media_chn_prop.video_type;
    unsigned char res = ep.media_chn_prop.resolution;
    unsigned char fr = ep.media_chn_prop.frame_rate;
    unsigned char at = ep.media_chn_prop.audio_type;
    unsigned int br = ep.media_chn_prop.bit_rate;
    fwrite(&vt, 1, 1, stdout);
    fwrite(&res, 1, 1, stdout);
    fwrite(&fr, 1, 1, stdout);
    fwrite(&at, 1, 1, stdout);
    fwrite(&br, 1, 4, stdout);
}

static void write_frame_packet(const FrameInfo_t &fi, const void *pdata) {
    unsigned int len = fi.frame_len;
    fwrite(MAGIC_FRM, 1, 4, stdout);
    long long pts = fi.frame_pts;
    unsigned int ty = fi.frame_type;
    unsigned int ch = fi.frame_chn;
    fwrite(&pts, 1, 8, stdout);
    fwrite(&ty, 1, 4, stdout);
    fwrite(&ch, 1, 4, stdout);
    fwrite(&len, 1, 4, stdout);
    fwrite(pdata, 1, len, stdout);
}

static void cmd_stream(int part_idx, RecordItem_t rec, LONGLONG seek_sec) {
    ensure_parts();
    if (part_idx < 0 || part_idx >= g_part_count) {
        printf("ERR bad part index %d\n", part_idx);
        fflush(stdout);
        return;
    }
    char dev[64];
    build_dev_path(dev, sizeof(dev), part_idx);
    RDISK_HANDLE h = DR_Read_Init(dev, g_parts[part_idx].offset,
                                  g_parts[part_idx].length);
    if (!h) {
        printf("ERR DR_Read_Init failed for PhysicalDrive%d\n",
               g_parts[part_idx].num);
        fflush(stdout);
        return;
    }

    EncodeParam_t ep;
    memset(&ep, 0, sizeof(ep));
    DR_GetInfo(h, &ep, &rec);

    READ_HANDLE *rh = DR_StartRead(h, 0, &rec);
    if (!rh) {
        printf("ERR DR_StartRead failed\n");
        DR_Read_Quit(h);
        fflush(stdout);
        return;
    }

    if (seek_sec > 0) {
        LONGLONG offs = seek_sec;
        DR_SeekTime(h, rh, &offs);
    }

    set_binary_stdout();
    fflush(stdout);
    write_info_header(ep);

    while (1) {
        FrameInfo_t fi;
        memset(&fi, 0, sizeof(fi));
        void *pdata = NULL;
        int ret = DR_ReadFrame(h, rh, &fi, &pdata);
        if (ret != 0 || pdata == NULL) {
            if (pdata) DR_FreeFrame(&pdata);
            break;
        }
        if (fi.frame_len == 0) {
            DR_FreeFrame(&pdata);
            continue;
        }
        write_frame_packet(fi, pdata);
        DR_FreeFrame(&pdata);
    }

    fwrite(MAGIC_END, 1, 4, stdout);
    fflush(stdout);

    DR_StopRead(h, rh);
    DR_Read_Quit(h);
}

static void cmd_unit_stream(int part_idx, int unit_id, int chn_filter) {
    ensure_parts();
    if (part_idx < 0 || part_idx >= g_part_count) {
        printf("ERR bad part index %d\n", part_idx);
        fflush(stdout);
        return;
    }
    char dev[64];
    build_dev_path(dev, sizeof(dev), part_idx);
    RDISK_HANDLE h = DR_Read_Init(dev, g_parts[part_idx].offset,
                                  g_parts[part_idx].length);
    if (!h) {
        printf("ERR DR_Read_Init failed for PhysicalDrive%d\n",
               g_parts[part_idx].num);
        fflush(stdout);
        return;
    }

    READ_HANDLE *rh = DR_StartUnitRead(h, unit_id);
    if (!rh) {
        printf("ERR DR_StartUnitRead failed\n");
        DR_Read_Quit(h);
        fflush(stdout);
        return;
    }

    EncodeParam_t ep;
    memset(&ep, 0, sizeof(ep));

    set_binary_stdout();
    fflush(stdout);
    write_info_header(ep);

    while (1) {
        FrameInfo_t fi;
        memset(&fi, 0, sizeof(fi));
        void *pdata = NULL;
        int ret = DR_ReadUnitFrame(h, rh, &fi, &pdata);
        if (ret != 0 || pdata == NULL) {
            if (pdata) DR_FreeFrame(&pdata);
            break;
        }
        if (fi.frame_len == 0) {
            DR_FreeFrame(&pdata);
            continue;
        }
        if (chn_filter >= 0 && (int)fi.frame_chn != chn_filter) {
            DR_FreeFrame(&pdata);
            continue;
        }
        write_frame_packet(fi, pdata);
        DR_FreeFrame(&pdata);
    }

    fwrite(MAGIC_END, 1, 4, stdout);
    fflush(stdout);

    DR_StopUnitRead(h, rh);
    DR_Read_Quit(h);
}

// ---------------------------------------------------------------------------
// main
// ---------------------------------------------------------------------------

int main(int argc, char **argv) {
    set_binary_stdout();
#if defined(BRIDGE_DYNAMIC_DLL)
    if (bridge_load_diskread() != 0) return 2;
#endif
    if (argc < 2) {
        printf("ERR usage\n");
        return 1;
    }
    const char *cmd = argv[1];

    if (strcmp(cmd, "parts") == 0) {
        cmd_parts();
    } else if (strcmp(cmd, "dates") == 0 && argc >= 3) {
        cmd_dates(atoi(argv[2]));
    } else if (strcmp(cmd, "units") == 0 && argc >= 3) {
        cmd_units(atoi(argv[2]));
    } else if (strcmp(cmd, "bad_units") == 0 && argc >= 3) {
        cmd_bad_units(atoi(argv[2]));
    } else if (strcmp(cmd, "recs") == 0 && argc >= 4) {
        cmd_recs(atoi(argv[2]), (unsigned int)strtoul(argv[3], NULL, 10));
    } else if (strcmp(cmd, "search") == 0 && argc >= 6) {
        int part_idx = atoi(argv[2]);
        unsigned int st = (unsigned int)strtoul(argv[3], NULL, 10);
        unsigned int et = (unsigned int)strtoul(argv[4], NULL, 10);
        long chn_arg = strtol(argv[5], NULL, 10);
        unsigned int chn = (chn_arg < 0) ? 0xffffffffu
                                         : (unsigned int)strtoul(argv[5], NULL, 10);
        long long alarm_type = (argc >= 7) ? _strtoi64(argv[6], NULL, 10) : 0LL;
        cmd_search(part_idx, st, et, chn, alarm_type);
    } else if (strcmp(cmd, "stream") == 0 && argc >= 9) {
        RecordItem_t rec;
        memset(&rec, 0, sizeof(rec));
        rec.alarm_type = 0;
        rec.record_id = (unsigned int)strtoul(argv[3], NULL, 10);
        rec.chn = (unsigned int)strtoul(argv[4], NULL, 10);
        rec.start_time = (unsigned int)strtoul(argv[5], NULL, 10);
        rec.end_time = (unsigned int)strtoul(argv[6], NULL, 10);
        rec.record_size = (unsigned int)strtoul(argv[7], NULL, 10);
        rec.record_type = (unsigned int)strtoul(argv[8], NULL, 10);
        LONGLONG seek_sec = (argc >= 10) ? _strtoi64(argv[9], NULL, 10) : 0LL;
        cmd_stream(atoi(argv[2]), rec, seek_sec);
    } else if (strcmp(cmd, "unit_stream") == 0 && argc >= 4) {
        int part_idx = atoi(argv[2]);
        int unit_id = atoi(argv[3]);
        int chn_filter = (argc >= 5) ? atoi(argv[4]) : -1;
        cmd_unit_stream(part_idx, unit_id, chn_filter);
    } else {
        printf("ERR unknown command\n");
        return 1;
    }
    return 0;
}
