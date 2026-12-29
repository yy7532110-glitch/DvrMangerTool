#ifndef __COMMON_CALLBACK_STRUCT_H__
#define __COMMON_CALLBACK_STRUCT_H__

//flags:日志等级
typedef int (*WriteLogCb)(const unsigned int flags, const char *format, ...);

typedef int (*MediaDataCb)(FrameInfo_t* pFrameInfo, char *pData, void *args);

typedef int (*YuvDataCb)(YuvFrame_t* pYuvFrame, char *pData, void *args);

typedef int (*YuvArryCb)(int ChnMap, YuvFrame_t* pYuvFrame/*, void* pY[], void* pYU[]*/, void *args);

typedef int (*SendChnYuvDataCb)(YuvFrame_t* pYuvFrame, char *pData, void *args);
typedef int (*HandleAllYuvDataCb)(int SrcChnCount, YuvFrame_t* pSrcYuvFrame, int* pDstChnCount, YuvFrame_t* pDstYuvFrame, void *args);

#endif //__COMMON_CALLBACK_STRUCT_H__

