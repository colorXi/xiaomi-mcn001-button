# -*- coding: utf-8 -*-
"""用 ble_monitor 官方测试向量校验解密实现
   向量来源: custom-components/ble_monitor  test/test_xiaomi_parser.py
             test_XMWXKG01LM_single_click
   期望明文: 0c 4e 00  → object 0x4e0c (single click)
"""
from Crypto.Cipher import AES

KEY = bytes.fromhex("c533a5ab361b0a24de4d21d1d9a3d8a1")   # 官方向量里的 aeskey
HCI = bytes.fromhex(
    "043E28020100000d692a3cc2181C020106181695fe58598723ff0d692a3cc218"
    "76d7a70800006024e757C0")

i = HCI.find(bytes.fromhex("1695fe"))
data = HCI[i - 1:i + 24]          # AD structure: 18 16 95fe ...
assert len(data) == 25, len(data)

nonce = data[9:15] + data[6:9] + data[-7:-4]
ct, mic = data[15:-7], data[-4:]
c = AES.new(KEY, AES.MODE_CCM, nonce=nonce, mac_len=4)
c.update(b"\x11")
pt = c.decrypt_and_verify(ct, mic)
print("nonce     :", nonce.hex())
print("plaintext :", pt.hex())
assert pt.hex() == "0c4e00"
print("OK: 0x4e0c single click")
