package cn.colorxi.btntest;

import android.Manifest;
import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanRecord;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelUuid;
import android.os.SystemClock;
import android.util.Log;
import android.view.View;
import android.view.WindowManager;
import android.webkit.ConsoleMessage;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 按钮测试台（安卓版）：
 *   全屏 WebView 加载 assets/button-test.html，
 *   本机 BLE 被动扫描监听 XMWXKG01LM 的 MiBeacon v5 广播（0xFE95），AES-CCM 解密后
 *   把 单击/双击/长按/模式(0x4c14)/电量(0x4803) 直接喂给页面的 window.__btMsg({...})。
 */
public class MainActivity extends Activity {

    static final String TAG = "BtnTest";
    static final String TARGET_MAC = "18:C2:3C:E4:31:49";
    static final byte[] KEY = hexToBytes("265f091d20a9b27921cbcdbdac177ea8");
    static final ParcelUuid UUID_FE95 = ParcelUuid.fromString("0000fe95-0000-1000-8000-00805f9b34fb");
    static final int REQ_PERM = 1001;
    static final int REQ_BT_ON = 1002;
    static final long RAW_TTL_MS = 5000;      // 同一 raw 帧 5s 内去重
    static final long DEBOUNCE_MS = 400;      // 同事件 0.4s 内只触发一次

    private WebView webView;
    private BluetoothLeScanner scanner;
    private boolean scanning = false;
    private boolean pageLoaded = false;
    private final Handler handler = new Handler(Looper.getMainLooper());

    private final LinkedHashMap<String, Long> seenRaw = new LinkedHashMap<>();
    private String lastEvent = null;
    private long lastEventAt = 0;

    private final Runnable restartScan = new Runnable() {
        @Override
        public void run() {
            stopScan();
            startScan();
            handler.postDelayed(this, 10 * 60 * 1000L);
        }
    };

    private final ScanCallback scanCallback = new ScanCallback() {
        @Override
        public void onScanResult(int callbackType, ScanResult result) {
            try {
                if (result == null || result.getDevice() == null) return;
                if (!TARGET_MAC.equalsIgnoreCase(result.getDevice().getAddress())) return;
                ScanRecord rec = result.getScanRecord();
                if (rec == null) return;
                byte[] sd = rec.getServiceData(UUID_FE95);
                if (sd == null || sd.length < 6) return;

                String raw = toHex(sd);
                long now = SystemClock.elapsedRealtime();
                if (isDuplicateFrame(raw, now)) return;

                List<int[]> objs = parseObjects(sd);
                if (objs == null) return;
                for (int[] o : objs) {
                    int tc = o[0], v = o[1];
                    if (tc == 0x4e0c || tc == 0x4e0d || tc == 0x4e0e) {
                        String ev = tc == 0x4e0c ? "single" : tc == 0x4e0d ? "double" : "long";
                        if (ev.equals(lastEvent) && now - lastEventAt < DEBOUNCE_MS) continue;
                        lastEvent = ev;
                        lastEventAt = now;
                        Log.i(TAG, "button event: " + ev + " rssi=" + result.getRssi() + " raw=" + raw);
                        js("window.__btMsg && window.__btMsg({type:'button',event:'" + ev + "'})");
                    } else if (tc == 0x4c14 && v >= 0) {
                        Log.i(TAG, "mode = " + v);
                        js("window.__btMsg && window.__btMsg({type:'mode',value:" + v + "})");
                    } else if (tc == 0x4803 && v >= 0) {
                        Log.i(TAG, "battery = " + v);
                        js("window.__btMsg && window.__btMsg({type:'battery',value:" + v + "})");
                    }
                }
            } catch (Throwable t) {
                Log.w(TAG, "onScanResult error", t);
            }
        }

        @Override
        public void onScanFailed(int errorCode) {
            Log.w(TAG, "scan failed: " + errorCode);
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        WebView.setWebContentsDebuggingEnabled(true);   // 便于 adb + CDP 调试

        webView = new WebView(this);
        webView.setBackgroundColor(0xFF0B0D12);
        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setMediaPlaybackRequiresUserGesture(false);
        ws.setAllowFileAccess(true);
        ws.setAllowFileAccessFromFileURLs(true);
        ws.setAllowUniversalAccessFromFileURLs(true);
        ws.setCacheMode(WebSettings.LOAD_NO_CACHE);
        ws.setUseWideViewPort(true);
        ws.setLoadWithOverviewMode(true);
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                Log.i(TAG, "onPageStarted " + url);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                Log.i(TAG, "onPageFinished " + url + " scanning=" + scanning);
                pageLoaded = true;
                if (scanning) view.evaluateJavascript("window.__btSetConn && window.__btSetConn(true)", null);
                view.evaluateJavascript(
                        "JSON.stringify({iw:innerWidth,sw:document.documentElement.scrollWidth," +
                        "sh:document.documentElement.scrollHeight,dpr:devicePixelRatio," +
                        "vv:visualViewport.scale,sx:scrollX,bw:document.body.getBoundingClientRect().width," +
                        "tw:document.querySelector('table').getBoundingClientRect().width," +
                        "h1w:document.querySelector('h1').getBoundingClientRect().width})",
                        new android.webkit.ValueCallback<String>() {
                            @Override
                            public void onReceiveValue(String v) {
                                Log.i(TAG, "metrics: " + v);
                            }
                        });
            }
        });
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage m) {
                Log.i(TAG, "JS: " + m.message());
                return true;
            }
        });
        setContentView(webView);
        webView.loadUrl("file:///android_asset/button-test.html");
        hideSystemBars();

        requestPermsOrStart();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) webView.onResume();
        hideSystemBars();
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (webView != null) webView.onPause();
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        stopScan();
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) hideSystemBars();
    }

    private void hideSystemBars() {
        View decor = getWindow().getDecorView();
        decor.setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    // ---------------- 权限 / 蓝牙 ----------------

    private boolean hasPerms() {
        if (Build.VERSION.SDK_INT >= 31) {
            return checkSelfPermission(Manifest.permission.BLUETOOTH_SCAN) == PackageManager.PERMISSION_GRANTED
                    && checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED;
        }
        return checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED;
    }

    private void requestPermsOrStart() {
        if (!hasPerms()) {
            String[] ps;
            if (Build.VERSION.SDK_INT >= 31) {
                ps = new String[]{Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT};
            } else {
                ps = new String[]{Manifest.permission.ACCESS_FINE_LOCATION};
            }
            requestPermissions(ps, REQ_PERM);
            return;
        }
        ensureBluetoothAndScan();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_PERM) {
            if (hasPerms()) ensureBluetoothAndScan();
            else toast("需要蓝牙/附近设备权限才能监听按钮");
        }
    }

    private void ensureBluetoothAndScan() {
        BluetoothManager bm = (BluetoothManager) getSystemService(Context.BLUETOOTH_SERVICE);
        BluetoothAdapter adapter = bm == null ? null : bm.getAdapter();
        if (adapter == null) {
            toast("这台设备没有蓝牙适配器");
            return;
        }
        if (!adapter.isEnabled()) {
            try {
                startActivityForResult(new Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE), REQ_BT_ON);
            } catch (Exception e) {
                toast("请先打开蓝牙");
            }
            return;
        }
        startScan();
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_BT_ON) ensureBluetoothAndScan();
    }

    private void startScan() {
        if (scanning) return;
        try {
            BluetoothManager bm = (BluetoothManager) getSystemService(Context.BLUETOOTH_SERVICE);
            BluetoothAdapter adapter = bm == null ? null : bm.getAdapter();
            if (adapter == null || !adapter.isEnabled()) return;
            scanner = adapter.getBluetoothLeScanner();
            if (scanner == null) {
                toast("蓝牙扫描不可用");
                return;
            }
            ScanSettings settings = new ScanSettings.Builder()
                    .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
                    .build();
            scanner.startScan(null, settings, scanCallback);
            scanning = true;
            Log.i(TAG, "BLE scan started");
            toast("蓝牙扫描已启动 · 按按钮测试");
            js("window.__btSetConn && window.__btSetConn(true)");
            handler.removeCallbacks(restartScan);
            handler.postDelayed(restartScan, 10 * 60 * 1000L);
        } catch (Throwable t) {
            Log.w(TAG, "startScan error", t);
        }
    }

    private void stopScan() {
        try {
            if (scanning && scanner != null) scanner.stopScan(scanCallback);
        } catch (Throwable ignored) {
        }
        scanning = false;
    }

    private void toast(final String s) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    Toast.makeText(MainActivity.this, s, Toast.LENGTH_SHORT).show();
                } catch (Throwable ignored) {
                }
            }
        });
    }

    private void js(final String code) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (webView == null) return;
                webView.evaluateJavascript(code, null);
            }
        });
    }

    // ---------------- MiBeacon 解析 / 解密 ----------------

    private boolean isDuplicateFrame(String raw, long now) {
        while (!seenRaw.isEmpty()) {
            Iterator<Map.Entry<String, Long>> it = seenRaw.entrySet().iterator();
            Map.Entry<String, Long> e = it.next();
            if (now - e.getValue() > RAW_TTL_MS) it.remove();
            else break;
        }
        if (seenRaw.containsKey(raw)) return true;
        seenRaw.put(raw, now);
        return false;
    }

    /** 返回明文 payload 里的 object 列表：[typecode, 第一个 value 字节(无则 -1)]；心跳/解不开返回 null */
    private static List<int[]> parseObjects(byte[] p) {
        if (p.length < 6) return null;
        int fc = (p[0] & 0xff) | ((p[1] & 0xff) << 8);
        boolean enc = ((fc >> 3) & 1) == 1;
        boolean obj = ((fc >> 6) & 1) == 1;
        boolean cap = ((fc >> 5) & 1) == 1;
        boolean macinc = ((fc >> 4) & 1) == 1;
        if (!obj) return null;

        byte[] data = new byte[p.length + 4];
        data[0] = (byte) (p.length + 2);
        data[1] = 0x16;
        data[2] = (byte) 0x95;
        data[3] = (byte) 0xFE;
        System.arraycopy(p, 0, data, 4, p.length);

        int i = 9;
        if (macinc) i += 6;
        if (cap) {
            i += 1;
            if ((data[i - 1] & 0x20) != 0) i += 1;
        }

        byte[] pt;
        try {
            if (enc) {
                byte[] nonce = new byte[12];
                System.arraycopy(data, 9, nonce, 0, 6);
                System.arraycopy(data, 6, nonce, 6, 3);
                System.arraycopy(data, data.length - 7, nonce, 9, 3);
                int ctLen = data.length - 7 - i;
                if (ctLen <= 0) return null;
                byte[] ct = new byte[ctLen];
                System.arraycopy(data, i, ct, 0, ctLen);
                byte[] mic = new byte[4];
                System.arraycopy(data, data.length - 4, mic, 0, 4);
                pt = Ccm.decrypt(KEY, nonce, new byte[]{0x11}, ct, mic);
            } else {
                pt = new byte[data.length - i];
                System.arraycopy(data, i, pt, 0, pt.length);
            }
        } catch (Exception e) {
            return null;
        }

        List<int[]> out = new ArrayList<>();
        int s = 0;
        while (s + 3 <= pt.length) {
            int tc = (pt[s] & 0xff) | ((pt[s + 1] & 0xff) << 8);
            int ln = pt[s + 2] & 0xff;
            int v = ln > 0 && s + 3 < pt.length ? (pt[s + 3] & 0xff) : -1;
            out.add(new int[]{tc, v});
            s += 3 + ln;
        }
        return out;
    }

    private static byte[] hexToBytes(String hex) {
        int n = hex.length() / 2;
        byte[] b = new byte[n];
        for (int i = 0; i < n; i++) b[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        return b;
    }

    private static String toHex(byte[] b) {
        StringBuilder sb = new StringBuilder(b.length * 2);
        for (byte x : b) sb.append(String.format("%02x", x & 0xff));
        return sb.toString();
    }
}
