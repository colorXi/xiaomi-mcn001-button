# xiaomi-mcn001-button

**小米无线开关（蓝牙版） XMWXKG01LM / `lumi.remote.mcn001` —— MiBeacon v5 本地解码**

不依赖小米网关实时联动：按钮绑到米家（网关只在绑定时用一次）之后，用电脑自己的蓝牙
（`bleak`）被动监听它的广播，拿 **bindkey** 做 AES-CCM 解密，就能在本地读出：

| 能力 | 对象 ID | 状态 |
|---|---|---|
| 单击 | `0x4e0c` | ✅ 实测解出 |
| 双击 | `0x4e0d` | ✅ 实测解出 |
| 长按 | `0x4e0e` | ✅ 实测解出 |
| 模式（多功能 / 极速单击） | `0x4c14` | ✅ 解码支持（`0`=多功能模式，`1`=极速单击模式；设备在被读取属性时才上报） |
| 电量 | `0x4803` | ✅ 实测解出（`100%`） |
| 低电量事件 | `0x4a01` | 已映射 |
| 设备被重置 | `0x4e1c` | 已映射 |

> 设备：BLE 名 `lumi.remote.mcn001`，MAC `18:C2:3C:E4:31:49`（示例），productId `9095`，dev id `0x2387`，BLE 5.0 MiBeacon v5。

![button-test 测试台](docs/button-test.png)

*测试台 `button-test.html`：实时显示单击 / 双击 / 长按计数、模式、电量与事件日志，支持本地模拟。*

---

## 1. 目录

```
decoder/
  btn_full_decode.py        离线/实时完整解码器（单击/双击/长按/模式/电量）
  btn_bridge.py             BLE 监听 → 解密 → WebSocket(127.0.0.1:8765)，给网页触发用
  verify_official_vector.py 用 ble_monitor 官方测试向量校验解密实现
tools/
  mi_beaconkey_fetch.py     小米云扫码登录 → 调 blt_get_beaconkey 取 bindkey（独立实现）
logs/
  btn03_raw_capture.log     原始广播抓包（绑定前心跳 + 绑定后加密事件帧）
  btn_live_decode.log       实时解码输出样本（双击/长按/单击）
button-test.html            按钮测试页：WS 接收 + 本地模拟，显示 单击/双击/长按/模式/电量/日志
btn-test.apk                安卓 APK：按钮测试台（内嵌 button-test.html + 本机 BLE 扫描解密）
android/                    APK 源码：AndroidManifest.xml / src（MainActivity、Ccm）/ assets / build.ps1
docs/button-test.png        测试台截图
docs/btn-test-apk.png       安卓按钮测试台截图
mi_beaconkey.example.txt    bindkey 占位文件（真实值不要提交）
```

## 2. 环境

```bash
pip install bleak pycryptodome requests
```

Windows 10+ 自带 BLE 栈即可（实测 Intel 无线蓝牙适配器）。

## 3. 一次性准备：拿 bindkey

设备必须先**在米家 App 里绑定**（这颗按钮的 capability Connectable=0，电脑不能 GATT 直连绑定；
需要一个小米蓝牙网关：小爱音箱 / 多模网关 / 带蓝牙网关的插座）。绑定后按钮的广播会从：

```
fc=0x5830  reg=0  obj=0  (12 字节，只是心跳/请求绑定 sol=1)
```

变成：

```
fc=0x5958  ver=5  enc=1  obj=1  reg=1  (22 字节，AES-CCM 加密的事件帧)
```

bindkey 存在小米云，用 `tools/mi_beaconkey_fetch.py` 取（扫码登录，不需要输密码）：

```bash
python tools/mi_beaconkey_fetch.py qr   --did blt.3.1r6rnt9ct0k01 --out qr_login.png
# 用米家 App 扫 qr_login.png（或打开脚本打印的 loginUrl）
python tools/mi_beaconkey_fetch.py poll --did blt.3.1r6rnt9ct0k01
# → BLE KEY: 265f...ea8  -> 写入 mi_beaconkey.txt
```

原理：`POST https://api.io.mi.com/app/v2/device/blt_get_beaconkey`，请求需 RC4 加密 + 签名
（ssecurity/serviceToken 来自扫码登录后 `longPolling` 和 `sts` 换到的 cookie）。

把拿到的 32 位 hex 写进 `mi_beaconkey.txt`（同 `mi_beaconkey.example.txt` 格式）。
也可以用环境变量 `MI_BEACONKEY_FILE` 指定路径。

## 4. 用法

```bash
# 离线解已有抓包
python decoder/btn_full_decode.py logs/btn03_raw_capture.log

# 实时监听（被动扫描，不发包）
python decoder/btn_full_decode.py

# 给网页/程序推事件（WebSocket ws://127.0.0.1:8765 → {"type":"button","event":"single"}）
python decoder/btn_bridge.py
```

`btn_bridge.py` 的 WebSocket 消息：

```json
{"type":"button","event":"single","ts":1797485648.35}   // event: single / double / long
{"type":"mode","value":0,"ts":...}                       // 0=多功能模式 1=极速单击模式
{"type":"battery","value":100,"ts":...}                  // 0~100
```

- 同一事件设备会重复广播 5~7 帧，桥接里做了 0.4s 去重。
- 任意 WebSocket 客户端发送文本 `test` → 桥会广播一次 `single`（无硬件时测页面用）。
- 配套测试页 `button-test.html`：接收上述消息，显示单击/双击/长按计数、模式、电量、事件日志。

### 4.1 安卓 APK：按钮测试台

**`btn-test.apk`**（281 KB，包名 `cn.colorxi.btntest`，桌面名「按钮测试台」）

不用电脑、不用网关：手机自己扫 BLE 广播 → AES-CCM 解密 → 直接喂给页面。

- 全屏 WebView 加载内嵌的 `button-test.html`（去掉了 WebSocket 桥，改由原生调用
  `window.__btMsg({type:'button'|'mode'|'battery', ...})`）
- 本机 `BluetoothLeScanner` 被动扫描（`SCAN_MODE_LOW_LATENCY`，过滤按钮 MAC）→ 0xFE95 Service Data
  → AES-CCM 解密（纯 Java 手写 `Ccm.java`，与 `decoder/btn_full_decode.py` 同算法）
- 单击 `0x4e0c` / 双击 `0x4e0d` / 长按 `0x4e0e`、模式 `0x4c14`、电量 `0x4803` 都会显示到页面上
- 首次启动需授予「附近的设备 / 蓝牙」权限（Android 12+：`BLUETOOTH_SCAN` + `BLUETOOTH_CONNECT`，旧版为定位权限）
- 防重复：同一 raw 帧 5s 去重 + 同事件 0.4s 防抖；屏幕常亮 + 沉浸式全屏；每 10 分钟自动重启一次扫描
- bindkey 为编译进 APK 的常量（设备级）：换设备/重新绑定后需改 `MainActivity.KEY` 重新打包
- **源码在 `android/`**（`AndroidManifest.xml` + `src/.../MainActivity.java`、`Ccm.java` + `assets/` + `build.ps1`，无 Gradle），详见 [android/README.md](android/README.md)

![btn-test apk](docs/btn-test-apk.png)

*安卓端实测：蓝牙已连接 · 监听中，单击计数 +1。*

## 5. 协议笔记（XMWXKG01LM · MiBeacon v5）

### 5.1 广播结构（Service Data UUID `0xFE95`）

```
[frame control 2B LE][device id 2B LE = 0x2387][counter 1B][MAC 6B(广播序)][capability? 1B][objects...]
```

`frame control` 位：

| 位 | 含义 |
|---|---|
| bit 3 | encrypted |
| bit 4 | MAC included |
| bit 5 | capability included（capability 的 bit5=1 时后面再多 1 字节 IO） |
| bit 6 | object included（0 = 心跳/绑定请求，1 = 有事件/属性） |
| bit 8 | registered（0=未绑定，1=已绑定） |
| bit 9 | solicited（未绑定时按键会发 sol=1 的“请求绑定”帧） |
| bits 10-11 | auth mode（2 = Standard） |
| bits 12-15 | version（5） |

### 5.2 解密（MiBeacon v4/v5）

```python
nonce = data[9:15] + data[6:9] + data[-7:-4]     # 广播序 MAC + (devid+counter) + 密文尾 3 字节
ct, mic = data[i:-7], data[-4:]                  # i = 9 + 6(mac) + [1(+1)(capability)]
aad = b"\x11"
AESCCM(key=bindkey16B, nonce, mac_len=4).decrypt_and_verify(ct, mic)
```

明文由若干 object 串联：`[typecode u16 LE][length u8][value...]`。

> 踩坑：`nonce` 的前 6 字节要用**广播里的字节序**（即 `data[9:15]` 原样），不要反转。
> 用 ble_monitor 的官方测试向量 `test_XMWXKG01LM_single_click` 校准之后才对上（见 `decoder/verify_official_vector.py`）。

### 5.3 对象表（本设备）

| typecode | 含义 | 值 |
|---|---|---|
| `0x4e0c` | 单击 Click | 空 |
| `0x4e0d` | 双击 Double Click | 空 |
| `0x4e0e` | 长按 Long Press | 空 |
| `0x4c14` | 模式 Mode | `0`=多功能模式（单击/双击/长按），`1`=极速单击模式 |
| `0x4803` | 电量 Battery | 0–100 |
| `0x4a01` | 低电量事件 | — |
| `0x4e1c` | 设备被重置 | — |

极速单击模式（米家 App → 设备设置 → 操作模式）：响应快约 350ms，**只发单击**。
`0x4c14` 是属性不是事件，设备只在被读取属性（App 打开设备页/设置页）时上报，切换时不会主动广播。

### 5.4 故障排查（Windows BLE 栈的两个坑）

| 现象 | 原因 | 处理 |
|---|---|---|
| 一次按键触发两次 | Windows 把**同一帧**广播重复投递（raw 完全相同，间隔约 1s） | bridge 按 raw（含 counter）去重，TTL 5s；另保留 0.4s 事件窗口合并不同 counter 的连发帧 |
| 没按按钮却触发单击 | 设备“离网”通知：约 60s 后 Windows 会补一条 `rssi=-127` 的回调，**内容是重放最后一帧广告**（OutOfRangeTimeout） | bridge / decoder 丢弃 `rssi <= -120` 的广播 |

## 6. 实测记录

```
[13:52:16] double 0x4e0d  双击     ← 6 帧
[13:52:23] long   0x4e0e  长按     ← 7 帧
[13:53:10] double 0x4e0d  双击
[13:53:19] long   0x4e0e  长按
[13:53:46] single 0x4e0c  单击     ← 切到极速单击模式后的单击
[13:17:33] battery 0x4803 电量 = 100%
[13:14:52] mode   0x4c14 模式 = 0 → 多功能模式
```

## 7. 参考

- [custom-components/ble_monitor](https://github.com/custom-components/ble_monitor) `ble_parser/xiaomi.py`、`test/test_xiaomi_parser.py`
- [Xiaomi-cloud-tokens-extractor](https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor)（`blt_get_beaconkey` 流程参考）
- MIoT spec：`lumi.remote.mcn001`（`https://home.miot-spec.com/spec/lumi.remote.mcn001`）
- MiBeacon 协议文档：MIOT 蓝牙广播协议 Mi Beacon
