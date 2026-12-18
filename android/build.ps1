# 手工打包按钮测试台 APK（无 Gradle）：javac -> d8 -> aapt2 link -> 塞 dex -> zipalign -> apksigner
#
# 依赖：
#   - JDK 17（JAVA_HOME 或 PATH 里有 javac；或 ../apk/jdk 下有）
#   - Android SDK：build-tools（含 aapt2/d8/zipalign/apksigner）+ 任一 platform 的 android.jar
#     （ANDROID_HOME / ANDROID_SDK_ROOT，默认 %LOCALAPPDATA%\Android\Sdk）
#
# 用法： powershell -ExecutionPolicy Bypass -File build.ps1   → 输出 btn-test.apk
$ErrorActionPreference = "Continue"
$here = $PSScriptRoot

# ---- JDK ----
$jdk = $env:JAVA_HOME
if (-not $jdk -or -not (Test-Path (Join-Path $jdk "bin\javac.exe"))) {
    $found = Get-ChildItem -Path (Join-Path $here "..\apk\jdk") -Recurse -Filter javac.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { $jdk = $found.Directory.Parent.FullName }
}
if (-not $jdk -or -not (Test-Path (Join-Path $jdk "bin\javac.exe"))) {
    $jc = Get-Command javac.exe -ErrorAction SilentlyContinue
    if ($jc) { $jdk = Split-Path (Split-Path $jc.Source -Parent) -Parent }
}
if (-not $jdk) { throw "找不到 JDK 17（请设置 JAVA_HOME）" }

$keytool = Join-Path $jdk "bin\keytool.exe"

# ---- Android SDK ----
$sdk = $env:ANDROID_HOME
if (-not $sdk) { $sdk = $env:ANDROID_SDK_ROOT }
if (-not $sdk) { $sdk = "$env:LOCALAPPDATA\Android\Sdk" }
$bt = (Get-ChildItem (Join-Path $sdk "build-tools") -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1).FullName
$platform = (Get-ChildItem (Join-Path $sdk "platforms") -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1).FullName
if (-not $bt -or -not $platform) { throw "找不到 Android SDK（ANDROID_HOME=$sdk）" }
$androidJar = Join-Path $platform "android.jar"
$d8 = Join-Path $bt "d8.bat"
$aapt2 = Join-Path $bt "aapt2.exe"
$zipalign = Join-Path $bt "zipalign.exe"
$apksigner = Join-Path $bt "apksigner.bat"

$env:JAVA_HOME = $jdk
$env:PATH = (Join-Path $jdk "bin") + ";" + $env:PATH
Write-Host "JDK : $jdk"
Write-Host "BT  : $bt"
Write-Host "JAR : $androidJar"

$build = Join-Path $here "build"
$cls = Join-Path $build "classes"
$dex = Join-Path $build "dex"
Remove-Item -Recurse -Force $build -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $cls, $dex | Out-Null

# 1) 编译 Java
$srcs = Get-ChildItem (Join-Path $here "src") -Recurse -Filter *.java | ForEach-Object { $_.FullName }
& (Join-Path $jdk "bin\javac.exe") -encoding UTF-8 -source 8 -target 8 -bootclasspath $androidJar -d $cls $srcs 2>&1 | Out-String | Write-Host
if ($LASTEXITCODE -ne 0) { throw "javac failed" }

# 2) d8 -> classes.dex
$classFiles = Get-ChildItem $cls -Recurse -Filter *.class | ForEach-Object { $_.FullName }
& $d8 --lib $androidJar --min-api 26 --output $dex $classFiles 2>&1 | Out-String | Write-Host
if ($LASTEXITCODE -ne 0) { throw "d8 failed" }

# 3) aapt2 link（manifest + assets）
$base = Join-Path $build "base.apk"
& $aapt2 link -o $base -I $androidJar --manifest (Join-Path $here "AndroidManifest.xml") `
    -A (Join-Path $here "assets") --min-sdk-version 26 --target-sdk-version 34 2>&1 | Out-String | Write-Host
if ($LASTEXITCODE -ne 0) { throw "aapt2 link failed" }

# 4) 把 classes.dex 塞进 apk
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($base, "Update")
[System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, (Join-Path $dex "classes.dex"), "classes.dex") | Out-Null
$zip.Dispose()

# 5) zipalign + 签名（keystore 生成在项目目录，保证覆盖安装时签名一致）
$aligned = Join-Path $build "aligned.apk"
& $zipalign -f 4 $base $aligned | Out-Null

$ks = Join-Path $here "debug.keystore"
if (-not (Test-Path $ks)) {
    & $keytool -genkeypair -keystore $ks -storepass android -keypass android -alias btntest -keyalg RSA `
        -keysize 2048 -validity 10000 -dname "CN=BtnTest" 2>&1 | Out-Null
}
$signed = Join-Path $here "btn-test.apk"
if (Test-Path $signed) { Remove-Item $signed -Force }
& $apksigner sign --ks $ks --ks-pass pass:android --key-pass pass:android --out $signed $aligned 2>&1 | Out-String | Write-Host
if ($LASTEXITCODE -ne 0) { throw "apksigner failed" }
Write-Host ("OK -> {0} ({1} KB)" -f $signed, [math]::Round((Get-Item $signed).Length / 1KB))
