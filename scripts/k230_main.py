# 由 scripts/make_k230_main.py 生成，请勿手改
from hw.start import *
import os

print('$BOOT termite-k230')

P = '/sdcard/termite/detector.py'
WIFI = '/sdcard/termite/wifi_setup.py'
EXPECT = 0xFB4C


def _crc16(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


try:
    os.stat(P)
    f = open(P)
    src = f.read()
    f.close()
    if _crc16(src.encode()) != EXPECT:
        print('$BOOT_SKIP crc')
    else:
        # 先联网（失败/超时不影响检测器），再启动检测器
        try:
            f = open(WIFI)
            _wifi_src = f.read()
            f.close()
            exec(_wifi_src)
            wifi_start()
        except Exception as e:
            print('$BOOT_WIFI load-err', repr(e))
        exec(src)
except Exception as e:
    print('$BOOT_ERR', repr(e))

print('$BOOT_EXIT')
