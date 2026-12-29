#ifndef __ACCESS_STRUCT__
#define __ACCESS_STRUCT__
#include "comm_av_struct.h"
#include "comm_list.cpp"

#define	RECBLK(v)	((v & 0xffff0000) >> 16)
#define	RECCHN(v)	((v >> 9) & 0x7f)
#define	RECSEG(v)	(v & 0x000001ff)
#define	RECBLKSEG(v)	(v & (~0x0000fe00))

//#define	USR_ODM_HZSJ

typedef void READ_HANDLE;
typedef void* RDISK_HANDLE;

typedef struct{
	unsigned char		video_type;//视频类型,0:DVR-H264,1:DVR-H265,2:IPC-H264,3:IPC-H265,4:
	unsigned char		frame_rate;//帧率
	unsigned char		resolution;//分辨率,0:D1,1:HD1,2:CIF,3:VGA,4:720P,5:1080P,6:WD1, 7:1080N, 8:QVGA
	unsigned char		audio_type;//音频编码类型,0:G726(40K),1:PCM,2:G711A,3:G711U,4:
	unsigned int		bit_rate;//码率
	unsigned int		gop;//关键帧间隔
	unsigned int		sample;//采样率,0:8k
	unsigned int		bitwidth;//位宽,0:8bit,1:16bit
	unsigned int		audio_frame_len;//音频帧长
	unsigned int		pal_ntsc;//0:pal,1:ntsc
}ChnParam_t;

typedef struct{
	unsigned int		pre_record_time;//报警预录时长
	unsigned int		delay_record_time;//报警延时时长
	unsigned int		media_chn;//开启媒体通道位图
	ChnParam_t 		media_chn_prop;
	unsigned char		vehicle_license[16];//车牌号
	unsigned char		vehicle_id[32];//ID编号
}EncodeParam_t;

typedef struct{
	long long			alarm_type;//报警类型
	unsigned int		record_id;//录像编号
	unsigned int		chn;//通道
	unsigned int		start_time;//开始时间
	unsigned int		end_time;//结束时间
	unsigned int		record_size;//大小(record_type==0时有效),pos位置(record_type==2时有效)
	unsigned int		record_type;//录像类型:0-完整片段,1-不完整模糊片段,2-不完整精确片段
}RecordItem_t;

typedef struct{
	long long			alarm_type;//报警类型
	unsigned int		alarm_id;//报警编号
	unsigned int		alarm_time;//报警时间
}EventItem_t;

typedef struct{
	unsigned int		unit_id;//单元编号
	unsigned int		unit_time;//起始时间
}UnitItem_t;

typedef struct{
	long long			alarm_type;//报警类型
	unsigned int		start_time;//开始时间
	unsigned int		end_time;//结束时间
	unsigned int		chn;//通道,0xffffffff表示所有通道,其他表示单通道
}SearchParam_t;

typedef struct{
	long long TotalSize;
	long long LeftSize;
}DiskSpaceInfo_t;

typedef struct{
	unsigned int ProductId;
	char path[128];
#ifdef _WIN32
	LONGLONG offset;
	LONGLONG length;
#endif
}PartAccess_t;

#ifdef _WIN32
typedef struct
{
    int num;
    LONGLONG offset;
    LONGLONG length;
} PARTITION_INFO;
#endif

typedef int (*PrintDiskCb)(void* pArgs, const char *format, ...);
typedef int (*ExportRawUnitCb)(unsigned char *pData, int DataLen, void* pArgs);

#ifdef _WIN32
void UnixTimeToSystemTime(time_t t, SYSTEMTIME* st);
void SystemTimeToUnixTime( SYSTEMTIME st, time_t *pt );
int DebugLog(const char *format, ...);
#define PRINT_ACCESS	//DebugLog
#else
#define PRINT_ACCESS	printf
#endif

#endif //__ACCESS_STRUCT__

