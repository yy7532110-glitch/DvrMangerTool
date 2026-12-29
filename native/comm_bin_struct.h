#ifndef __COMMON_BIN_STRUCT_H__
#define __COMMON_BIN_STRUCT_H__

//不能去掉这个4字节对齐命令
#pragma pack(4)

/*GPS 数据结构*/
typedef struct
{ 
	char				cGpsStatus; 				//gps是否有效标识:A有效,V无效。
	char				cSpeedUnit; 				//速度单位,qdd attion 已经不起作用
	unsigned short		usSpeed;					//速度值,公里, *100
	unsigned char		cLatitudeDegree;			//纬度值的度
	char				cLatitudeCent; 				//纬度值的分
	unsigned char		cLongitudeDegree;			//经度值的度
	char				cLongitudeCent;				//经度值的分
	long				lLatitudeSec;				//纬度值的秒
	long				lLongitudeSec;				//经度值的秒
	unsigned short		usGpsAngle;					//gps夹角,已经放大了100倍, *100
	char				cDirectionLatitude;			//纬度的方向
	char				cDirectionLongitude;		// 经度的方向 

	unsigned short		usGpsAltitude;				//海拔高度
	unsigned char  		cSatelliteCount;    		//可视卫星总数
	unsigned char		positionMode; 					//定位模式:POSITION_MODE_MASK
	unsigned int 		HDOP; 				//水平精度因子*10
	
	//计算时好用
	double			 	dLatitude;		 			//纬度
	double				dLongitude;			 		//经度
	
	unsigned char 		tmTime[6];					//RMC时间

	/*qdd 2020.07.13  逆地理编码 获得的具体地点信息;
	 间隔5s刷新一次，或者经纬度偏移超过一定范围解析一次；
	 YLV400JT 使用；保存使用gb2312编码，否则显示不出来；
	 utf8需要转码；
	*/
	char 				gpsAddress[128];
	
}GPSData_s;

typedef struct
{ 
	char GpsLen;
	char GpsRaw[127];	
}GPSRaw_s;
typedef struct{
	short		status; // 0-不存在, 1-存在

	short		accx; 
	short		accy; 
	short		accz; 
	short		accunit;

	short		gyrox;
	short		gyroy;
	short		gyroz;
	short		gyrounit;

	short		Roll;//横滚角
	short		Pitch;//俯仰角
	short		Yaw;//航向角
	short		AngleUnit;//

	short		standard_x; 
	short		standard_y; 
	short		standard_z; 

	short		sensortype;	//gsensor类型，0、三轴，1、六轴
	short		reverse; 
}GSensor_t;

typedef struct{
	unsigned int Acc; // 0-, 1-
	unsigned int Lock; // 0-, 1-
	unsigned int Voltage; //
	unsigned int Io;
	unsigned int Analogue[2];	// 2个模拟量
	unsigned int Pulse;			//脉冲
	unsigned int Speed;// 速度
	int HddTemperature;  // 硬盘温度(单位0.01℃) DS18B20 MCU传过来的温度已经转换，并且放大了10倍 add cls 17/02/04 
	int BoardTemperature;// 主板温度(单位0.01℃)
	short TempChip;//温度检测芯片存在
	short HeatState;//加热状态 1:完成
}PeripheraStatus_t;
#pragma pack()

#endif //__COMMON_BIN_STRUCT_H__

