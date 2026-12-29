#ifndef __COMMON_STRUCT_H__
#define __COMMON_STRUCT_H__
#include "comm_av_struct.h"
#include "comm_bin_struct.h"
#include "comm_cb_struct.h"

#define MAX_AV_ENC_CHN_NUM	32

typedef struct{
	unsigned int		Resolution;//分辨率,0:D1,1:HD1,2:CIF,3:VGA,4:720P,5:1080P,6:WD1, 7:1080N, 8:QVGA
	unsigned int		FrameRate;//帧率
	unsigned int		BitRate;//码率
	unsigned int		Gop;//关键帧间隔
	unsigned char		AudioSwitch;//音频开关,0:关闭,1:打开
	unsigned char		AudioType;//音频编码类型,0:PCM,1:G711A,2:G711U,3:G726(40K),4:
	unsigned char		Sample;//采样率,0:8k
	unsigned char		Bitwidth;//位宽,0:8bit,1:16bit
	unsigned int		AudioFrameLen;//音频帧长
	unsigned int		PalNtsc;//0:PAL,1:NTSC
}AvChnParam_t;

typedef struct{
	unsigned int		ChnCount;
	unsigned int		ChnBitmap;//开启媒体通道位图
	unsigned int		EncodeType;//0-H264,1-H265
	AvChnParam_t		AvChn[MAX_AV_ENC_CHN_NUM];
}AvEncParam_t;

typedef struct{
	long long alarm_flag;
	unsigned int file_id;
	unsigned int start_time;
	unsigned int end_time;
	unsigned int file_type;
	unsigned int file_size;
	unsigned int disk_type;
	char file_name[128];
}FileItem_t;

typedef struct{
    	unsigned int  year; // 2015
    	unsigned int  month; // 12
    	unsigned int  date; // 31
    	unsigned int  hour; // 1
    	unsigned int  minute;// 1
    	unsigned int  second;// 1
    	unsigned int  weekday;
}CommTime_t;

typedef enum{
	DISK_PORT_UNKNOWN = 0,
	DISK_PORT_SATA1,
	DISK_PORT_SATA2,
	DISK_PORT_SATA3,
	DISK_PORT_SATA4,
	DISK_PORT_SD1,
	DISK_PORT_SD2,
	DISK_PORT_SD3,
	DISK_PORT_SD4,
	DISK_PORT_USB1,
	DISK_PORT_USB2,
	DISK_PORT_FLASH0,//config
	DISK_PORT_FLASH1,//nor ext
	DISK_PORT_FLASH2,//nand
	DISK_PORT_IMAX
}DISK_PORT_E;

#endif //__COMMON_STRUCT_H__

