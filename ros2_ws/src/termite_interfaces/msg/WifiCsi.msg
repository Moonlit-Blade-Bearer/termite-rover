# ESP32-S3 Wi-Fi CSI 单帧（串口二进制协议 A5 5A ... 解析后发布）
std_msgs/Header header

# 固件发出序号（递增；用于丢帧统计）
uint32 device_seq

# 固件侧 32 位微秒时间戳（rx_ctrl.timestamp，仅链路诊断用）
uint32 device_ts

# 触发 CSI 的接收帧源 MAC（通常为 AP 或对端主机）
string src_mac

# rx_ctrl 元数据
uint8 channel
int8 rssi
uint8 rate
uint8 sig_mode
uint8 mcs
int8 noise_floor
uint8 agc_gain
uint8 ant

# CSI 原始 I/Q 有符号 int8（ESP32 约定 [imag, real] 交错；384 字节=192 对）
int8[] csi
