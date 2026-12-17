# -*- coding: utf-8 -*-
"""XMWXKG01LM 蓝牙按钮 → WebSocket 桥
   bleak 监听 MiBeacon v5 广播 → AES-CCM(beaconkey) 解密 → 识别单击/双击/长按
   → 通过 ws://127.0.0.1:8765 推给页面或其它程序：{"type":"button","event":"single","ts":...}

用法: python btn_bridge.py        （Ctrl+C 退出）
环境变量:
  MI_BEACONKEY_FILE   bindkey 文件路径（默认: 脚本同目录或上级目录的 mi_beaconkey.txt）
  MI_BUTTON_MAC       按钮 MAC（默认 18:c2:3c:e4:31:49）
  MI_BRIDGE_PORT      WebSocket 端口（默认 8765）
测试: 任意 WebSocket 客户端发送文本 "test" → 桥会向外广播一次 single
"""
import asyncio, json, os, sys, io, time
from bleak import BleakScanner
from Crypto.Cipher import AES
import websockets

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", write_through=True)

HERE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.environ.get("MI_BEACONKEY_FILE") or os.path.join(HERE, "mi_beaconkey.txt")
if not os.path.exists(KEY_FILE):
    KEY_FILE = os.path.join(HERE, "..", "mi_beaconkey.txt")
KEY = bytes.fromhex(open(KEY_FILE).read().strip())

MAC = os.environ.get("MI_BUTTON_MAC", "18:c2:3c:e4:31:49").lower()
WS_PORT = int(os.environ.get("MI_BRIDGE_PORT", "8765"))
UUID_FE95 = "0000fe95-0000-1000-8000-00805f9b34fb"
EVENTS = {0x4e0c: "single", 0x4e0d: "double", 0x4e0e: "long"}
PROPS = {0x4c14: "mode", 0x4803: "battery", 0x4a01: "low_battery", 0x4e1c: "reset"}

clients = set()
loop = None
last_fire = {"event": None, "t": 0.0}

# Windows 的 BLE 栈会把同一帧广播重复投递（同一 raw / 同一 counter，间隔约 1s）。
# 按「原始帧」去重，TTL 5s，避免一次按键触发两遍。
from collections import OrderedDict
seen_raw = OrderedDict()      # raw_hex -> 首次收到的时间
RAW_TTL = 5.0


def is_duplicate_frame(raw_hex: str, now: float) -> bool:
    while seen_raw and now - next(iter(seen_raw.values())) > RAW_TTL:
        seen_raw.popitem(last=False)
    if raw_hex in seen_raw:
        return True
    seen_raw[raw_hex] = now
    return False


def decrypt(payload: bytes):
    if len(payload) < 6:
        return None
    fc = payload[0] | (payload[1] << 8)
    enc = (fc >> 3) & 1
    obj = (fc >> 6) & 1
    cap = (fc >> 5) & 1
    macinc = (fc >> 4) & 1
    if not obj:
        return None
    data = bytes([len(payload) + 2, 0x16, 0x95, 0xFE]) + payload
    i = 9
    if macinc:
        i += 6
    if cap:
        i += 1
        if data[i - 1] & 0x20:
            i += 1
    if enc:
        nonce = data[9:15] + data[6:9] + data[-7:-4]
        ct, mic = data[i:-7], data[-4:]
        try:
            c = AES.new(KEY, AES.MODE_CCM, nonce=nonce, mac_len=4)
            c.update(b"\x11")
            pt = c.decrypt_and_verify(ct, mic)
        except Exception:
            return None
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


async def broadcast(msg: dict):
    dead = []
    text = json.dumps(msg, ensure_ascii=False)
    for ws in clients:
        try:
            await ws.send(text)
        except Exception:
            dead.append(ws)
    for ws in dead:
        clients.discard(ws)


def on_adv(dev, adv):
    if dev.address.lower() != MAC:
        return
    # Windows BLE 栈在设备“离网”时会补发一条通知（OutOfRangeTimeout≈60s，rssi=-127），
    # 内容是把最后一帧广告重放一遍 —— 必须丢掉，否则会在没人按的时候多触发一次。
    if adv.rssi <= -120:
        return
    sd = (adv.service_data or {}).get(UUID_FE95)
    if not sd:
        return
    raw_hex = bytes(sd).hex()
    if is_duplicate_frame(raw_hex, time.time()):
        return
    try:
        objs = decrypt(bytes(sd))
    except Exception:
        return
    if not objs:
        return
    for tc, val in objs:
        now = time.time()
        if tc in PROPS:
            prop = PROPS[tc]
            if prop in ("mode", "battery", "low_battery") and not val:
                continue
            value = val[0] if val else None
            if prop in ("low_battery", "reset"):
                continue                      # 事件型属性，值恒为 0，单独用不到就跳过
            print("[%s] 属性: %s = %s  (rssi=%d)" % (time.strftime("%H:%M:%S"), prop, value, adv.rssi))
            if loop:
                asyncio.run_coroutine_threadsafe(broadcast({"type": prop, "value": value, "ts": now}), loop)
            continue
        ev = EVENTS.get(tc)
        if not ev:
            continue
        if last_fire["event"] == ev and now - last_fire["t"] < 0.4:   # 设备会重复广播 5~7 帧
            continue
        last_fire.update(event=ev, t=now)
        print("[%s] 按钮事件: %s  (rssi=%d, raw=%s)" % (
            time.strftime("%H:%M:%S"), ev, adv.rssi, bytes(sd).hex()))
        if loop:
            asyncio.run_coroutine_threadsafe(broadcast({"type": "button", "event": ev, "ts": now}), loop)


async def ws_handler(ws):
    clients.add(ws)
    peer = getattr(ws, "remote_address", None)
    print("客户端已连接:", peer, " 当前:", len(clients))
    try:
        async for msg in ws:
            if isinstance(msg, str) and msg.strip() == "test":
                print("WS test -> broadcast single")
                await broadcast({"type": "button", "event": "single", "ts": time.time()})
    except Exception:
        pass
    finally:
        clients.discard(ws)


async def main():
    global loop
    loop = asyncio.get_running_loop()
    async with websockets.serve(ws_handler, "127.0.0.1", WS_PORT):
        print("WebSocket: ws://127.0.0.1:%d  | BLE 监听 %s ..." % (WS_PORT, MAC))
        sc = BleakScanner(detection_callback=on_adv)
        await sc.start()
        print("扫描已启动，按 Ctrl+C 退出")
        try:
            await asyncio.Future()
        finally:
            await sc.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("bye")
