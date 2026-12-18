# 按钮测试台 APK 源码（`android/`）

Android 原生外壳：全屏 WebView 加载 `assets/button-test.html`，本机 BLE 被动扫描
XMWXKG01LM 的 MiBeacon v5 广播（0xFE95），AES-CCM 解密后调用页面 `window.__btMsg(...)`。

```
android/
  AndroidManifest.xml
  src/cn/colorxi/btntest/MainActivity.java   BLE 扫描 + 解密 + 喂给 WebView
  src/cn/colorxi/btntest/Ccm.java            AES-CCM（纯 Java 手写，已用官方向量 + 实抓帧验证）
  assets/button-test.html                    测试台页面（去 WebSocket，暴露 __btMsg / __btSetConn）
  assets/lottery-sfx.js                      音效（data-URI）
  build.ps1                                  手工打包脚本（无 Gradle）
```

## 打包

依赖：JDK 17、Android SDK（build-tools 含 aapt2/d8/zipalign/apksigner + 任一 platform 的 android.jar）。

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
# -> btn-test.apk
```

脚本流程：`javac` → `d8` → `aapt2 link`（含 assets）→ 塞 `classes.dex` → `zipalign` → `apksigner`。
keystore 首次自动生成在 `android/debug.keystore`（不提交，保证覆盖安装签名一致）。

## 改成你自己的设备

`MainActivity.java` 顶部两个常量：

```java
static final String TARGET_MAC = "18:C2:3C:E4:31:49";
static final byte[] KEY = hexToBytes("265f091d20a9b27921cbcdbdac177ea8");
```

bindkey 获取见根目录 README 第 3 节。

## 行为

| 广播对象 | 页面调用 |
|---|---|
| `0x4e0c` 单击 | `__btMsg({type:'button',event:'single'})` |
| `0x4e0d` 双击 | `__btMsg({type:'button',event:'double'})` |
| `0x4e0e` 长按 | `__btMsg({type:'button',event:'long'})` |
| `0x4c14` 模式 | `__btMsg({type:'mode',value:0|1})` |
| `0x4803` 电量 | `__btMsg({type:'battery',value:0~100})` |

- 防重复：同一 raw 帧 5s 去重 + 同事件 0.4s 防抖（设备一次按键连发 5~7 帧）
- 每 10 分钟自动重启扫描；屏幕常亮 + 沉浸式全屏
- 权限：Android 12+ 需 `BLUETOOTH_SCAN` / `BLUETOOTH_CONNECT` 运行时授权（首次启动弹窗，点允许）
- `assets/button-test.html` 与根目录 `button-test.html` 的差异：去掉了 WebSocket 客户端，
  改为暴露 `window.__btMsg = handle` / `window.__btSetConn = setConn`
