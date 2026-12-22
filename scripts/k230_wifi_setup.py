# K230 开机联网：由 /sdcard/main.py 在启动检测器前调用。
# 只连接 2.4GHz WiFi；SSID/密码从 /sdcard/hiwonder/config.json 读取，绝不打印密码。
# 任何异常或超时都直接返回，不能阻塞检测器启动。
# 安全标记：尝试联网前先建 /sdcard/termite/wifi_try；若联网卡死，下次上电看到
# 该标记就跳过联网直接启动检测器，避免反复卡死。
import os
import time

_CFG = '/sdcard/hiwonder/config.json'
_TRY = '/sdcard/termite/wifi_try'
_wifi_sta = None


def _wifi_log(msg):
    print('$BOOT_WIFI', msg)


def _wifi_clear_marker():
    try:
        os.remove(_TRY)
    except Exception:
        pass


def _wifi_marker_exists():
    try:
        os.stat(_TRY)
        return True
    except Exception:
        return False


def _wifi_read_creds():
    import ujson

    f = open(_CFG)
    raw = f.read()
    f.close()
    cfg = ujson.loads(raw)
    w = cfg.get('wifi', {}) or {}
    nets = w.get('networks_list', {}) or {}
    ssid = w.get('default_ssid') or ''
    pw = w.get('default_pwrd') or ''
    if not ssid:
        for name in nets:
            ssid = name
            pw = nets[name]
            break
    elif not pw and ssid in nets:
        pw = nets[ssid]
    return ssid, pw, bool(w.get('auto_connect', True))


def _wifi_has_ip(sta):
    try:
        ip = sta.ifconfig()[0]
        return sta.isconnected() and ip and ip != '0.0.0.0'
    except Exception:
        return False


def wifi_start(timeout_ms=8000):
    """连接 config.json 里保存的 WiFi；返回是否连上，不抛异常。"""
    global _wifi_sta
    if _wifi_marker_exists():
        _wifi_log('skip-prev-try')
        return False
    try:
        f = open(_TRY, 'w')
        f.write('1')
        f.close()
    except Exception as e:
        _wifi_log('marker-err %r' % (e,))
    try:
        ssid, pw, auto = _wifi_read_creds()
    except Exception as e:
        _wifi_log('cfg-err %r' % (e,))
        _wifi_clear_marker()
        return False
    if not auto:
        _wifi_log('auto-connect-off')
        _wifi_clear_marker()
        return False
    if not ssid:
        _wifi_log('no-ssid')
        _wifi_clear_marker()
        return False
    try:
        import network

        sta = network.WLAN(getattr(network, 'STA_IF', 0))
        _wifi_sta = sta
        sta.active(True)
        if not _wifi_has_ip(sta):
            sta.connect(ssid, pw)
            t0 = time.ticks_ms()
            while not _wifi_has_ip(sta):
                if time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
                    break
                time.sleep_ms(200)
        if _wifi_has_ip(sta):
            _wifi_log('connected ip=%s' % (sta.ifconfig()[0],))
            _wifi_clear_marker()
            return True
        _wifi_log('not-connected')
    except Exception as e:
        _wifi_log('err %r' % (e,))
    _wifi_clear_marker()
    return False
