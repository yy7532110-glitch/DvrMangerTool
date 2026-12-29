// bridge_dynload.h - 用 GetProcAddress 动态解析 DiskRead.dll 的导出函数。
//
// 为什么需要它:
//   官方 SDK 只提供 MSVC 格式的 DiskRead.lib 与 C++ 名称修饰的函数声明。
//   用 MinGW(gcc) 构建时无法直接链接该 .lib, 而 DiskRead.dll 导出的是未修饰的
//   C 风格名字, 因此这里改用运行时解析, 并把每个导出名宏映射到函数指针,
//   使 bridge.cpp 的调用语句保持原样。
//
// 用法(仅 MinGW 构建): 定义 BRIDGE_DYNAMIC_DLL 后编译 bridge.cpp。
//   gcc -m32 -DBRIDGE_DYNAMIC_DLL bridge.cpp -o bridge.exe -lstdc++ -static
//
// 注意: CCommList<T> 由 bridge 本地实例化, 其成员仅为两个指针 + 计数,
//       与编译器无关; DiskRead.dll 只对该对象做节点操作, 不负责构造/析构,
//       因此跨编译器传递指针是安全的。

#ifndef BRIDGE_DYNLOAD_H
#define BRIDGE_DYNLOAD_H

#include <windows.h>
#include <stddef.h>
#include <string.h>

#include "access_struct.h"

typedef RDISK_HANDLE (*FN_SearchInit)(char *, LONGLONG, LONGLONG);
typedef int (*FN_SearchQuit)(RDISK_HANDLE);
typedef int (*FN_Search)(RDISK_HANDLE, SearchParam_t *, CCommList<RecordItem_t> *);
typedef int (*FN_SearchUnit)(RDISK_HANDLE, unsigned int,
                             CCommList<RecordItem_t> *, CCommList<EventItem_t> *);
typedef int (*FN_FreeSearch)(CCommList<RecordItem_t> *);
typedef int (*FN_FreeSearchUnit)(CCommList<RecordItem_t> *, CCommList<EventItem_t> *);
typedef int (*FN_GetDateInfo)(RDISK_HANDLE, CCommList<unsigned int> *);
typedef int (*FN_FreeDateInfo)(CCommList<unsigned int> *);
typedef int (*FN_GetUnitList)(RDISK_HANDLE, CCommList<UnitItem_t> *);
typedef int (*FN_FreeUnitList)(CCommList<UnitItem_t> *);
typedef int (*FN_GetBadUnitList)(RDISK_HANDLE, CCommList<UnitItem_t> *);
typedef int (*FN_FreeBadUnitList)(CCommList<UnitItem_t> *);
typedef RDISK_HANDLE (*FN_ReadInit)(char *, LONGLONG, LONGLONG);
typedef int (*FN_ReadQuit)(RDISK_HANDLE);
typedef int (*FN_GetInfo)(RDISK_HANDLE, EncodeParam_t *, RecordItem_t *);
typedef READ_HANDLE *(*FN_StartRead)(RDISK_HANDLE, int, RecordItem_t *);
typedef int (*FN_StopRead)(RDISK_HANDLE, READ_HANDLE *);
typedef int (*FN_SeekTime)(RDISK_HANDLE, READ_HANDLE *, LONGLONG *);
typedef int (*FN_ReadFrame)(RDISK_HANDLE, READ_HANDLE *, FrameInfo_t *, void **);
typedef int (*FN_FreeFrame)(void **);
typedef READ_HANDLE *(*FN_StartUnitRead)(RDISK_HANDLE, int);
typedef int (*FN_StopUnitRead)(RDISK_HANDLE, READ_HANDLE *);
typedef int (*FN_ReadUnitFrame)(RDISK_HANDLE, READ_HANDLE *, FrameInfo_t *, void **);
typedef int (*FN_GetMediaPartInfo)(PARTITION_INFO *);

/* 函数指针实例 (名字带 dyn_ 前缀, 再由下面的宏对外呈现原名) */
static FN_SearchInit        dyn_DR_Search_Init = NULL;
static FN_SearchQuit        dyn_DR_Search_Quit = NULL;
static FN_Search            dyn_DR_Search = NULL;
static FN_SearchUnit        dyn_DR_SearchUnit = NULL;
static FN_FreeSearch        dyn_DR_FreeSearch = NULL;
static FN_FreeSearchUnit    dyn_DR_FreeSearchUnit = NULL;
static FN_GetDateInfo       dyn_DR_GetDateInfo = NULL;
static FN_FreeDateInfo      dyn_DR_FreeDateInfo = NULL;
static FN_GetUnitList       dyn_DR_GetUnitList = NULL;
static FN_FreeUnitList      dyn_DR_FreeUnitList = NULL;
static FN_GetBadUnitList    dyn_DR_GetBadUnitList = NULL;
static FN_FreeBadUnitList   dyn_DR_FreeBadUnitList = NULL;
static FN_ReadInit          dyn_DR_Read_Init = NULL;
static FN_ReadQuit          dyn_DR_Read_Quit = NULL;
static FN_GetInfo           dyn_DR_GetInfo = NULL;
static FN_StartRead         dyn_DR_StartRead = NULL;
static FN_StopRead          dyn_DR_StopRead = NULL;
static FN_SeekTime          dyn_DR_SeekTime = NULL;
static FN_ReadFrame         dyn_DR_ReadFrame = NULL;
static FN_FreeFrame         dyn_DR_FreeFrame = NULL;
static FN_StartUnitRead     dyn_DR_StartUnitRead = NULL;
static FN_StopUnitRead      dyn_DR_StopUnitRead = NULL;
static FN_ReadUnitFrame     dyn_DR_ReadUnitFrame = NULL;
static FN_GetMediaPartInfo  dyn_DR_GetMediaPartInfo = NULL;

/* 让 bridge.cpp 里原有的 DR_xxx(...) 调用直接落到函数指针上 */
#define DR_Search_Init       dyn_DR_Search_Init
#define DR_Search_Quit       dyn_DR_Search_Quit
#define DR_Search            dyn_DR_Search
#define DR_SearchUnit        dyn_DR_SearchUnit
#define DR_FreeSearch        dyn_DR_FreeSearch
#define DR_FreeSearchUnit    dyn_DR_FreeSearchUnit
#define DR_GetDateInfo       dyn_DR_GetDateInfo
#define DR_FreeDateInfo      dyn_DR_FreeDateInfo
#define DR_GetUnitList       dyn_DR_GetUnitList
#define DR_FreeUnitList      dyn_DR_FreeUnitList
#define DR_GetBadUnitList    dyn_DR_GetBadUnitList
#define DR_FreeBadUnitList   dyn_DR_FreeBadUnitList
#define DR_Read_Init         dyn_DR_Read_Init
#define DR_Read_Quit         dyn_DR_Read_Quit
#define DR_GetInfo           dyn_DR_GetInfo
#define DR_StartRead         dyn_DR_StartRead
#define DR_StopRead          dyn_DR_StopRead
#define DR_SeekTime          dyn_DR_SeekTime
#define DR_ReadFrame         dyn_DR_ReadFrame
#define DR_FreeFrame         dyn_DR_FreeFrame
#define DR_StartUnitRead     dyn_DR_StartUnitRead
#define DR_StopUnitRead      dyn_DR_StopUnitRead
#define DR_ReadUnitFrame     dyn_DR_ReadUnitFrame
#define DR_GetMediaPartInfo  dyn_DR_GetMediaPartInfo

/* 解析结果: 0 成功, 非 0 失败(并打印缺失的导出名) */
static int bridge_load_diskread(void) {
    // Ignore the x64 PyInstaller DLL directory inherited from the parent.
    wchar_t path[MAX_PATH];
    DWORD n = GetModuleFileNameW(NULL, path, MAX_PATH);
    const wchar_t name[] = L"DiskRead.dll";
    wchar_t *slash = n && n < MAX_PATH ? wcsrchr(path, L'\\') : NULL;
    if (!slash || slash + 1 - path + sizeof(name) / sizeof(name[0]) > MAX_PATH) {
        printf("ERR invalid bridge path\n");
        return -1;
    }
    memcpy(slash + 1, name, sizeof(name));
    HMODULE mod = LoadLibraryExW(path, NULL,
        LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!mod) {
        printf("ERR 无法加载 DiskRead.dll (err=%lu)\n", GetLastError());
        fflush(stdout);
        return -1;
    }

    int missing = 0;
#define BIND(ptr, name)                                              \
    do {                                                             \
        *(FARPROC *)&(ptr) = GetProcAddress(mod, name);              \
        if (!(ptr)) { printf("ERR 缺少导出 %s\n", name); missing++; } \
    } while (0)

    BIND(dyn_DR_Search_Init,      "DR_Search_Init");
    BIND(dyn_DR_Search_Quit,      "DR_Search_Quit");
    BIND(dyn_DR_Search,           "DR_Search");
    BIND(dyn_DR_SearchUnit,       "DR_SearchUnit");
    BIND(dyn_DR_FreeSearch,       "DR_FreeSearch");
    BIND(dyn_DR_FreeSearchUnit,   "DR_FreeSearchUnit");
    BIND(dyn_DR_GetDateInfo,      "DR_GetDateInfo");
    BIND(dyn_DR_FreeDateInfo,     "DR_FreeDateInfo");
    BIND(dyn_DR_GetUnitList,      "DR_GetUnitList");
    BIND(dyn_DR_FreeUnitList,     "DR_FreeUnitList");
    BIND(dyn_DR_GetBadUnitList,   "DR_GetBadUnitList");
    BIND(dyn_DR_FreeBadUnitList,  "DR_FreeBadUnitList");
    BIND(dyn_DR_Read_Init,        "DR_Read_Init");
    BIND(dyn_DR_Read_Quit,        "DR_Read_Quit");
    BIND(dyn_DR_GetInfo,          "DR_GetInfo");
    BIND(dyn_DR_StartRead,        "DR_StartRead");
    BIND(dyn_DR_StopRead,         "DR_StopRead");
    BIND(dyn_DR_SeekTime,         "DR_SeekTime");
    BIND(dyn_DR_ReadFrame,        "DR_ReadFrame");
    BIND(dyn_DR_FreeFrame,        "DR_FreeFrame");
    BIND(dyn_DR_StartUnitRead,    "DR_StartUnitRead");
    BIND(dyn_DR_StopUnitRead,     "DR_StopUnitRead");
    BIND(dyn_DR_ReadUnitFrame,    "DR_ReadUnitFrame");
    BIND(dyn_DR_GetMediaPartInfo, "DR_GetMediaPartInfo");
#undef BIND

    return missing == 0 ? 0 : -1;
}

#endif // BRIDGE_DYNLOAD_H
