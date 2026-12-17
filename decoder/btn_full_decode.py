# -*- coding: utf-8 -*-
"""XMWXKG01LM 完整解码器（离线 / 实时）
  - 单击 0x4e0c / 双击 0x4e0d / 长按 0x4e0e
  - 极速模式 0x4c14: 0=多功能模式(单击/双击/长按)  1=极速单击模式(仅单击)
  - 电量 0x4803: 0~100%   低电量事件 0x4a01   设备被重置 0x4e1c

用法:
  python btn_full_decode.py                  # 实时监听
  python btn_full_decode.py capture.log      # 离线解日志
环境变量:
  MI_BEACONKEY_FILE   bindkey 文件路径（默认: 脚本同目录的 mi_beaconkey.txt）
  MI_BUTTON_MAC       按钮 MAC（默认 18:c2:3c:e4:31:49）
"""
import os, re, sys, io, json, time, asyncio
from Crypto.Cipher import AES

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", write_through=True)

HERE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.environ.get("MI_BEACONKEY_FILE") or os.path.join(HERE, "mi_beaconkey.txt")
if not os.path.exists(KEY_FILE):
    KEY_FILE = os.path.join(HERE, "..", "mi_beaconkey.txt")
KEY = bytes.fromhex(open(KEY_FILE).read().strip())

MAC = os.environ.get("MI_BUTTON_MAC", "18:c2:3c:e4:31:49").lower()
UUID_FE95 = "0000fe95-0000-1000-8000-00805f9b34fb"

OBJ = {
    0x4803: ("battery", "电量"),
    0x4a01: ("low_battery", "低电量事件"),
    0x4c14: ("mode", "模式"),
    0x4e0c: ("single", "单击"),
    0x4e0d: ("double", "双击"),
    0x4e0e: ("long", "长按"),
    0x4e1c: ("reset", "设备被重置"),
}
MODE_TXT = {0: "多功能模式（单击/双击/长按）", 1: "极速单击模式（仅单击）"}


def decrypt(payload: bytes):
    """payload = service_data 原始字节（frctrl 起）。返回 [(typecode, value), ...]；心跳返回 None"""
    if len(payload) < 6:
        return None
    fc = payload[0] | (payload[1] << 8)
    enc = (fc >> 3) & 1
    obj = (fc >> 6) & 1
    cap = (fc >> 5) & 1
    macinc = (fc >> 4) & 1
    if not obj:
        return None                      # 心跳 / 绑定请求，没有 object
    data = bytes([len(payload) + 2, 0x16, 0x95, 0xFE]) + payload
    i = 9
    if macinc:
        i += 6
    if cap:
        i += 1
        if data[i - 1] & 0x20:
            i += 1
    if enc:
        nonce = data[9:15] + data[6:9] + data[-7:-4]   # 前 6 字节必须是广播字节序（已用官方向量验证）
        ct, mic = data[i:-7], data[-4:]
        c = AES.new(KEY, AES.MODE_CCM, nonce=nonce, mac_len=4)
        c.update(b"\x11")
        pt = c.decrypt_and_verify(ct, mic)
    else:
        pt = data[i:]
    out = []
    s = 0
    while s + 3 <= len(pt):
        tc = pt[s] | (pt[s + 1] << 8)
        ln = pt[s + 2]
        out.append((tc, pt[s + 3:s + 3 + ln]))
        s += 3 + ln
    return out


def describe(tc, val: bytes):
    name, cn = OBJ.get(tc, ("unknown", "未知对象"))
    if tc == 0x4803 and val:
        return "%s 0x%04x  %s = %d%%" % (name, tc, cn, val[0])
    if tc == 0x4c14 and val:
        return "%s 0x%04x  %s = %d → %s" % (name, tc, cn, val[0], MODE_TXT.get(val[0], "?"))
    if tc in (0x4a01, 0x4e1c, 0x4e0c, 0x4e0d, 0x4e0e):
        return "%s 0x%04x  %s%s" % (name, tc, cn, (" val=" + val.hex()) if val else "")
    return "%s 0x%04x  %s val=%s" % (name, tc, cn, val.hex())


# ---------------- 离线 ----------------
def offline(path):
    rows = []
    for line in open(path, encoding="utf-8"):
        m = re.match(r"(?:\[)?(\d\d:\d\d:\d\d(?:\.\d+)?)\]?\s+rssi=(-?\d+) .*?raw=([0-9a-f]+)", line)
        if not m:
            m2 = re.match(r"(\d\d:\d\d:\d\d\.\d+) rssi=(-?\d+) .*?raw=([0-9a-f]+)", line)
            if not m2:
                continue
            m = m2
        t, rssi, raw = m.group(1), int(m.group(2)), bytes.fromhex(m.group(3))
        try:
            objs = decrypt(raw)
        except Exception as e:
            print("%s  DECRYPT_FAIL(%s)" % (t, e))
            continue
        if objs is None:
            continue
        for tc, val in objs:
            print("%s  rssi=%-4d %s" % (t, rssi, describe(tc, val)))
            rows.append((t, tc, val))
    print("\n—— 汇总 ——")
    from collections import Counter
    c = Counter(OBJ.get(tc, ("unknown",))[0] for _, tc, _ in rows)
    for k, v in c.items():
        print("  %-12s %d" % (k, v))


# ---------------- 实时 ----------------
async def live():
    from bleak import BleakScanner

    def cb(dev, adv):
        if dev.address.lower() != MAC:
            return
        if adv.rssi <= -120:      # Windows 离网通知（会重放最后一帧，rssi=-127），丢弃
            return
        sd = (adv.service_data or {}).get(UUID_FE95)
        if not sd:
            return
        try:
            objs = decrypt(bytes(sd))
        except Exception as e:
            print("[%s] DECRYPT_FAIL(%s)" % (time.strftime("%H:%M:%S"), e))
            return
        if objs is None:
            return
        for tc, val in objs:
            print("[%s] rssi=%-4d %s" % (time.strftime("%H:%M:%S"), adv.rssi, describe(tc, val)))

    print("监听 %s 中（Ctrl+C 退出）..." % MAC)
    sc = BleakScanner(detection_callback=cb)
    await sc.start()
    try:
        await asyncio.Future()
    finally:
        await sc.stop()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        offline(sys.argv[1])
    else:
        try:
            asyncio.run(live())
        except KeyboardInterrupt:
            pass
