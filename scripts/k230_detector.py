# K230 检测器：YOLOv8n 320，无屏运行，通过 USB CDC 发送带 CRC 的检测帧
# 帧格式（ASCII 行，便于调试）：
#   $D,<seq>,<json>,<crc16>\n
#   json = {"w":640,"h":360,"fps":19.1,"d":[["person",x,y,w,h,score],...]}
#   crc16 = CRC-16/CCITT-FALSE(json)，4 位十六进制
from media.sensor import *
from media.display import *
from media.media import *
from libs.YOLO import YOLOv8

import gc
import os
import time
import ujson
from machine import FPIOA, Pin

KMODEL = '/sdcard/examples/kmodel/yolov8n_320.kmodel'
W, H = 640, 360
SEND_EVERY = 2          # 每 2 帧发一次（约 9~10 Hz）
MAX_SEC = 0             # 最大运行时长；到点自动退出回 REPL（0 = 永不退出）
# 2026-12-17 修复：原来 MAX_SEC=3600 导致 K230 运行约 60 分钟后静默退出，
# 主机表现为 /detections 归零（USB 仍在、无坏帧），必须物理重插。改为 0 后不再定时退出。
_txt = open('/sdcard/examples/05-AI-Demo/object_detect_yolov8n.py').read()
LABELS = ['person']
for _l in _txt.split('\n'):
    if _l.strip().startswith('labels'):
        try:
            LABELS = eval(_l.split('=', 1)[1].strip())
        except Exception:
            pass
        break


def crc16(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


PULSE_PIN = 50          # J2 4脚/IO50 -> Jetson pin7，每 1s 发一个 5ms 高脉冲
PULSE_MS = 1000
PULSE_WIDTH_MS = 5

sensor = None
yolo = None
pulse_pin = None
pulse_seq = 0
pulse_tick = -1
seq = 0
try:
    fpioa = FPIOA()
    fpioa.set_function(PULSE_PIN, FPIOA.GPIO50)
    pulse_pin = Pin(PULSE_PIN, Pin.OUT)
    pulse_pin.value(0)
    sensor = Sensor(fps=30)
    sensor.reset()
    sensor.set_framesize(w=W, h=H, chn=CAM_CHN_ID_0)
    sensor.set_pixformat(Sensor.YUV420SP, chn=CAM_CHN_ID_0)
    info = sensor.bind_info(x=0, y=0, chn=CAM_CHN_ID_0)
    Display.bind_layer(**info, layer=Display.LAYER_VIDEO1)
    sensor.set_framesize(w=W, h=H, chn=CAM_CHN_ID_2)
    sensor.set_pixformat(Sensor.RGBP888, chn=CAM_CHN_ID_2)
    Display.init(Display.VIRT, width=W, height=H, fps=30, to_ide=False)
    sensor.run()

    for _ in range(5):
        sensor.snapshot(chn=CAM_CHN_ID_2)

    yolo = YOLOv8(task_type='detect', mode='video', kmodel_path=KMODEL,
                  labels=LABELS, rgb888p_size=[W, H], model_input_size=[320, 320],
                  display_size=[W, H], conf_thresh=0.4, nms_thresh=0.45,
                  max_boxes_num=50, debug_mode=0)
    yolo.config_preprocess()
    print('$READY K230 detector')   # 主机看到这行就认为已就绪

    t0 = time.ticks_ms()
    next_pulse = time.ticks_add(t0, PULSE_MS)
    n = 0
    while True:
        if MAX_SEC > 0 and time.ticks_diff(time.ticks_ms(), t0) > MAX_SEC * 1000:
            print('$TIMEOUT', MAX_SEC)
            break

        # 对时脉冲：每 1s 拉高 GPIO50 5ms，记录上升沿的 K230 ticks_ms
        if time.ticks_diff(time.ticks_ms(), next_pulse) >= 0:
            pulse_pin.value(1)
            pulse_tick = time.ticks_ms()
            time.sleep_ms(PULSE_WIDTH_MS)
            pulse_pin.value(0)
            pulse_seq += 1
            next_pulse = time.ticks_add(next_pulse, PULSE_MS)
            if time.ticks_diff(time.ticks_ms(), next_pulse) > 0:
                next_pulse = time.ticks_add(time.ticks_ms(), PULSE_MS)

        img = sensor.snapshot(chn=CAM_CHN_ID_2)
        t_cap = time.ticks_ms()          # 采集时刻（K230 单调时钟）
        res = yolo.run(img.to_numpy_ref())
        n += 1

        if n % SEND_EVERY == 0:
            boxes, ids, scores = res[0], res[1], res[2]
            dets = []
            for i in range(len(boxes)):
                x, y, w, h = [int(v) for v in boxes[i]]
                cls = int(ids[i])
                name = LABELS[cls] if cls < len(LABELS) else str(cls)
                dets.append([name, x, y, w, h, round(float(scores[i]), 3)])

            dt = time.ticks_diff(time.ticks_ms(), t0)
            fps = round(n * 1000.0 / max(dt, 1), 1)
            payload = ujson.dumps({'w': W, 'h': H, 'fps': fps, 't': t_cap, 'd': dets,
                                   'p': pulse_tick, 'pn': pulse_seq})
            crc = crc16(payload.encode())
            seq += 1
            print('$D,%d,%s,%04X' % (seq, payload, crc))
        gc.collect()
except Exception as e:
    print('$ERR', repr(e))
finally:
    try:
        if sensor is not None:
            sensor.stop()
        if pulse_pin is not None:
            pulse_pin.value(0)
        Display.deinit()
        os.exitpoint(os.EXITPOINT_ENABLE_SLEEP)
        time.sleep_ms(200)
        MediaManager.deinit()
        print('$STOP')
    except Exception as e:
        print('$CLEANUP_ERR', repr(e))
