#ifndef __COMMON_AV_STRUCT_H__
#define __COMMON_AV_STRUCT_H__

typedef struct{
	long long			frame_pts;//帧时间戳
	unsigned int		frame_type;//帧类型:0-P帧,1-I帧,2-B帧,3-G726音频帧,4-报警帧,5-二进制帧,6-PCM音频帧
	unsigned int		frame_chn;//通道
	unsigned int		frame_len;//帧长度
}FrameInfo_t;

typedef struct{
	long long			alarm_type;//报警类型
	unsigned char		special_flag;//特殊标识,0-普通报警,1-特殊报警
	unsigned char		start_flag;//开始标识,0-结束报警,1-开始报警
	unsigned char		reserve[2];//保留
	unsigned int		ext_data_len;//附加信息长度
}EventHead_t;

typedef struct{
	unsigned int		binary_type;//二进制类型,0-GPS,1-GSENSOR,2-系统信息
	unsigned int		ext_data_len;//附加信息长度
}BinHead_t;

typedef struct{
	int Width;//画面宽度
	int Height;//画面高度
}YuvSize_t;
typedef struct{
	long long Pts;
	int Formate; // 0-YUV420,  1-RGB其他-无效(暂时保留)
	int Chn;
	YuvSize_t YuvSize;
	int DataLen; //画面数据长度
	void *pYdata;
	void *pUVdata;
}YuvFrame_t;

#endif //__COMMON_AV_STRUCT_H__

