# -*- coding: utf-8 -*-
"""独立版：小米云扫码登录 → 调 blt_get_beaconkey 取 BLE bindkey（不依赖第三方 token_extractor）
用法:
  python mi_beaconkey_fetch.py qr    --did blt.3.1r6rnt9ct0k01 [--out qr.png]
  python mi_beaconkey_fetch.py poll  --did blt.3.1r6rnt9ct0k01 [--state state.pkl]
"""
import argparse, base64, hashlib, hmac, json, os, pickle, random, sys, time
import requests
from Crypto.Cipher import ARC4

AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
API = "https://api.io.mi.com/app"   # 大陆服务器（cn）不带前缀

def signed_nonce(nonce: str, ssecurity: str) -> str:
    h = hashlib.sha256(base64.b64decode(ssecurity) + base64.b64decode(nonce)).digest()
    return base64.b64encode(h).decode()

def generate_nonce(millis: int) -> str:
    b = os.urandom(8) + int(millis / 60000).to_bytes(4, "big")
    return base64.b64encode(b).decode()

def rc4(password_b64: str, payload: str) -> str:
    r = ARC4.new(base64.b64decode(password_b64))
    r.encrypt(bytes(1024))
    return base64.b64encode(r.encrypt(payload.encode())).decode()

def decrypt_rc4(password_b64: str, data_b64: str) -> str:
    r = ARC4.new(base64.b64decode(password_b64))
    r.encrypt(bytes(1024))
    return r.decrypt(base64.b64decode(data_b64)).decode()

def enc_signature(url, method, sn, params):
    parts = [method.upper(), url.split("com")[1].replace("/app/", "/")]
    parts += ["%s=%s" % (k, v) for k, v in params.items()]
    parts.append(sn)
    return base64.b64encode(hashlib.sha1("&".join(parts).encode()).digest()).decode()

def call_api(s: requests.Session, user_id, service_token, ssecurity, path, data_json: str):
    url = API + path
    params = {"data": data_json}
    millis = round(time.time() * 1000)
    nonce = generate_nonce(millis)
    sn = signed_nonce(nonce, ssecurity)
    params["rc4_hash__"] = enc_signature(url, "POST", sn, params)
    for k in list(params):
        params[k] = rc4(sn, params[k])
    params["signature"] = enc_signature(url, "POST", sn, params)
    params["ssecurity"] = ssecurity
    params["_nonce"] = nonce
    headers = {"Accept-Encoding": "identity", "User-Agent": AGENT,
               "Content-Type": "application/x-www-form-urlencoded",
               "x-xiaomi-protocal-flag-cli": "PROTOCAL-HTTP2",
               "MIOT-ENCRYPT-ALGORITHM": "ENCRYPT-RC4"}
    cookies = {"userId": str(user_id), "yetAnotherServiceToken": str(service_token),
               "serviceToken": str(service_token), "locale": "zh_CN", "timezone": "GMT+08:00",
               "is_daylight": "0", "dst_offset": "0", "channel": "MI_APP_STORE"}
    r = s.post(url, headers=headers, cookies=cookies, params=params, timeout=20)
    if r.status_code != 200:
        return {"http": r.status_code, "body": r.text[:200]}
    return json.loads(decrypt_rc4(signed_nonce(params["_nonce"], ssecurity), r.text))

def cmd_qr(args):
    s = requests.Session(); s.headers["User-Agent"] = AGENT
    r = s.get("https://account.xiaomi.com/longPolling/loginUrl", params={
        "_qrsize": "480", "qs": "%3Fsid%3Dxiaomiio%26_json%3Dtrue",
        "callback": "https://sts.api.io.mi.com/sts", "_hasLogo": "false",
        "sid": "xiaomiio", "serviceParam": "", "_locale": "zh_CN",
        "_dc": str(int(time.time() * 1000))}, timeout=20)
    j = json.loads(r.text.replace("&&&START&&&", ""))
    img = s.get(j["qr"], timeout=20).content
    open(args.out, "wb").write(img)
    pickle.dump({"cookies": s.cookies, "lp": j["lp"], "timeout": j.get("timeout", 300), "t0": time.time()},
                open(args.state, "wb"))
    print("QR 已保存:", args.out)
    print("备用登录链接:", j["loginUrl"])
    print("用手机米家 App 扫码/打开链接后运行 poll")

def cmd_poll(args):
    st = pickle.load(open(args.state, "rb"))
    s = requests.Session(); s.cookies.update(st["cookies"]); s.headers["User-Agent"] = AGENT
    deadline = st["t0"] + st["timeout"] + 30
    r = None
    while time.time() < deadline:
        try:
            r = s.get(st["lp"], timeout=15)
            if r.status_code == 200:
                break
        except Exception:
            pass
        time.sleep(1)
    j = json.loads(r.text.replace("&&&START&&&", ""))
    ssecurity, uid, loc = j.get("ssecurity"), j.get("userId"), j.get("location")
    if not ssecurity or not loc:
        print("登录失败:", json.dumps(j, ensure_ascii=False)[:300]); return
    r2 = s.get(loc, timeout=20)
    stok = r2.cookies.get("serviceToken") or s.cookies.get("serviceToken")
    print("userId=%s serviceToken=%s" % (uid, bool(stok)))
    res = call_api(s, uid, stok, ssecurity, "/v2/device/blt_get_beaconkey",
                   json.dumps({"did": args.did, "pdid": 1}))
    print("beaconkey resp:", json.dumps(res, ensure_ascii=False)[:300])
    key = (res.get("result") or {}).get("beaconkey") if isinstance(res, dict) else None
    if key:
        open(args.key_out, "w").write(key)
        print("BLE KEY:", key, "->", args.key_out)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["qr", "poll"])
    p.add_argument("--did", default="blt.3.1r6rnt9ct0k01")
    p.add_argument("--out", default="qr_login.png")
    p.add_argument("--state", default="qr_state.pkl")
    p.add_argument("--key-out", default="mi_beaconkey.txt")
    a = p.parse_args()
    (cmd_qr if a.mode == "qr" else cmd_poll)(a)
