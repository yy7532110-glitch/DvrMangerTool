// 下列 ifdef 块是创建使从 DLL 导出更简单的
// 宏的标准方法。此 DLL 中的所有文件都是用命令行上定义的 DISKREAD_EXPORTS
// 符号编译的。在使用此 DLL 的
// 任何其他项目上不应定义此符号。这样，源文件中包含此文件的任何其他项目都会将
// DISKREAD_API 函数视为是从 DLL 导入的，而此 DLL 则将用此宏定义的
// 符号视为是被导出的。
#ifdef DISKREAD_EXPORTS
#define DISKREAD_API __declspec(dllexport)
#else
#define DISKREAD_API __declspec(dllimport)
#endif

// #define time_t __int32

#include "access_struct.h"

/*****************************search*********************************/
DISKREAD_API RDISK_HANDLE DR_Search_Init(char *pDev, LONGLONG offset, LONGLONG length);
DISKREAD_API int DR_Search_Quit(RDISK_HANDLE pRdisk);

#if 1//加密相关接口2018.12.09
DISKREAD_API int DR_GetEncrypt(RDISK_HANDLE pRdisk, unsigned int* pEncryptEnable);
DISKREAD_API int DR_SearchCheckEncrypt(RDISK_HANDLE pRdisk, unsigned char* pKey);
#endif

DISKREAD_API int DR_Search(RDISK_HANDLE pRdisk, SearchParam_t* pSearchParam, CCommList<RecordItem_t> *pRecList);
DISKREAD_API int DR_SearchUnit(RDISK_HANDLE pRdisk, unsigned int UnitNum, CCommList<RecordItem_t> *pRecList, CCommList<EventItem_t> *pEventList = NULL);
DISKREAD_API int DR_FreeSearch(CCommList<RecordItem_t> *pRecList);
DISKREAD_API int DR_FreeSearchUnit(CCommList<RecordItem_t> *pRecList, CCommList<EventItem_t> *pEventList = NULL);

DISKREAD_API int DR_GetDateInfo(RDISK_HANDLE pRdisk, CCommList<unsigned int> *pDateList);
DISKREAD_API int DR_FreeDateInfo(CCommList<unsigned int> *pDateList);

DISKREAD_API int DR_GetUnitList(RDISK_HANDLE pRdisk, CCommList<UnitItem_t> *pUnitList);
DISKREAD_API int DR_FreeUnitList(CCommList<UnitItem_t> *pUnitList);

DISKREAD_API int DR_GetBadUnitList(RDISK_HANDLE pRdisk, CCommList<UnitItem_t> *pUnitList);
DISKREAD_API int DR_FreeBadUnitList(CCommList<UnitItem_t> *pUnitList);

/*****************************read*********************************/
DISKREAD_API RDISK_HANDLE DR_Read_Init(char *pDev, LONGLONG offset, LONGLONG length);
DISKREAD_API int DR_Read_Quit(RDISK_HANDLE pRdisk);

DISKREAD_API int DR_GetInfo(RDISK_HANDLE pRdisk, EncodeParam_t* pEncodeParam, RecordItem_t* pRecordItem);

#if 1//加密相关接口2018.12.09
DISKREAD_API int DR_ReadCheckEncrypt(RDISK_HANDLE pRdisk, unsigned char* pKey);
#endif

DISKREAD_API READ_HANDLE* DR_StartRead(RDISK_HANDLE pRdisk, int RecordCount, RecordItem_t* pRecordItem);
DISKREAD_API int DR_StopRead(RDISK_HANDLE pRdisk, READ_HANDLE* pHandle);

DISKREAD_API int DR_SeekTime(RDISK_HANDLE pRdisk, READ_HANDLE* pHandle, LONGLONG* timeoffs);
DISKREAD_API int DR_SeekPos(RDISK_HANDLE pRdisk, READ_HANDLE* pHandle, unsigned int* offset);

DISKREAD_API int DR_ReadFrame(RDISK_HANDLE pRdisk, READ_HANDLE* pHandle, FrameInfo_t* pFrameInfo, void** pFrameData);
DISKREAD_API int DR_ReadNextIFrame(RDISK_HANDLE pRdisk, READ_HANDLE* pHandle, FrameInfo_t* pFrameInfo, void** pFrameData);
DISKREAD_API int DR_ReadPrevIFrame(RDISK_HANDLE pRdisk, READ_HANDLE* pHandle, FrameInfo_t* pFrameInfo, void** pFrameData);
DISKREAD_API int DR_FreeFrame(void** pFrameData);

DISKREAD_API READ_HANDLE* DR_StartUnitRead(RDISK_HANDLE pRdisk, int UnitId);
DISKREAD_API int DR_StopUnitRead(RDISK_HANDLE pRdisk, READ_HANDLE* pHandle);
DISKREAD_API int DR_ReadUnitFrame(RDISK_HANDLE pRdisk, READ_HANDLE* pHandle, FrameInfo_t* pFrameInfo, void** pFrameData);

/*****************************tool*********************************/
DISKREAD_API int DR_GetDiskDetail(PARTITION_INFO* pMediaPart, PrintDiskCb PrintCb, void* pArg);
DISKREAD_API int DR_GetMediaPartInfo(PARTITION_INFO* pMediaPart);
DISKREAD_API int DR_FormatMediaPart(PARTITION_INFO* pMediaPart, unsigned int ProductId);
DISKREAD_API int DR_DeleteUnit(PARTITION_INFO* pMediaPart, int UnitId);
DISKREAD_API int DR_ExportRawUnit(PARTITION_INFO* pMediaPart, int UnitId, ExportRawUnitCb ExportRawUnit, void* pArgs);


/*****************************C# search*********************************/
#if 1//支持C#的非模板类型搜索,按录像单元查询2019.09.09
DISKREAD_API RDISK_HANDLE COMM_InitSearch();
DISKREAD_API int COMM_QuitSearch(RDISK_HANDLE pRdisk);
DISKREAD_API int COMM_SearchUnitRecList(RDISK_HANDLE pRdisk, unsigned int UnitNum, RecordItem_t **pRecList);
DISKREAD_API int COMM_FreeUnitRecList(RecordItem_t *pRecList);
DISKREAD_API int COMM_GetUnitList(RDISK_HANDLE pRdisk, UnitItem_t **pUnitList);
DISKREAD_API int COMM_FreeUnitList(UnitItem_t *pUnitList);
#endif

