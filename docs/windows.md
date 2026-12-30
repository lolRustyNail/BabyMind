# Windows 原生版构建与验证

## 从源码生成安装器

在 Windows x64 上准备 Python 3.12 x64（含 pip）、系统 .NET Framework 4.x 编译器和 WebView2 Evergreen Runtime。编译器路径为 %SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe。使用普通用户可写的解压目录，在项目根目录运行：

~~~powershell
.\BuildWindows.cmd
~~~

首次运行需要联网。SetupHost.cmd 先安装电脑端基础依赖。build_host_release.py --native 编译两个启动入口、WebView2 窗口与安装向导。构建器验证上游组件摘要、清单和演示接口后才生成安装器。只运行 build_host_release.py 而不加 --native 或 --webview2-package 时，生成的是浏览器后备版。

| 输出位置 outputs/release/ | 用途 |
|---|---|
| BabyMind-PC-0.12.3.zip | 解压运行 BabyMind.exe 或 BabyMindDemo.exe |
| BabyMind-Setup-0.12.3.exe | 按当前用户安装，保留旧版本以供回退 |
| 同名 .sha256 | 使用 Get-FileHash -Algorithm SHA256 核对 |
| BabyMind-PC-0.12.3.release.json | 本地构建验证日志，含工作路径，不宜直接上传 |

### 离线构建

预装 requirements.txt，准备以下文件。摘要固定在 build_host_release.py 中。两个下载均来自官方源。可放入 outputs/release/_cache 后运行下面的命令。

- [CPython 3.12.7 x64 嵌入式包](https://www.python.org/ftp/python/3.12.7/python-3.12.7-embed-amd64.zip)
- [WebView2 SDK 1.0.3650.58](https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.3650.58/microsoft.web.webview2.1.0.3650.58.nupkg)

~~~powershell
$py = ".\.venv\Scripts\python.exe"
& $py -X utf8 build_host_release.py --native
~~~

也可用 --runtime-zip 和 --webview2-package 分别指定已下载文件。若校验失败，请重新获取匹配的包，不要改写摘要。编译产物未进行 Authenticode 签名，未提供生产签名密钥。分发时请附同版本源码、构建脚本、许可证和第三方声明。运行时参考[上位机使用说明](上位机使用说明.md)。

## 本地验收

先构建，再在干净的工作目录运行。这里使用模拟数据和本机回环网络。原生窗口测试会打开专属测试窗口，不采集真实麦克风声音。重复运行请换一个新的 --work-dir。

~~~powershell
$py = ".\.venv\Scripts\python.exe"
$pkg = "outputs/release/BabyMind-PC-0.12.3.zip"
Expand-Archive $pkg outputs/qa-app
$exe = "outputs/qa-app/BabyMind-PC-0.12.3/native-window/BabyMindWindow.exe"
& $py -X utf8 -m validation.native_window --host $exe --work-dir outputs/qa-window
& $py -X utf8 -m validation.native_focus --host $exe --work-dir outputs/qa-focus
~~~

如已有可用的旧版 ZIP 和同名 .sha256，可在临时目录验证安装、升级、回退、损坏文件及不安全归档拒绝。旧版不是源码包的一部分。

~~~powershell
& $py -X utf8 -m validation.setup_test --previous 0.12.2 --previous-zip "旧版目录/BabyMind-PC-0.12.2.zip"
~~~

编译源码包括 windows/Launcher.cs、NativeHost.cs、NativeHost.manifest 和 Setup.cs。安装器测试入口为 validation/SetupTest.cs。可选的 validation/native_chrome_layout.cjs 需 Node.js、Playwright 和 Chrome，从标准输入接收本机演示 URL，勿将 URL 写入共享日志。

## 功能范围

Windows 基础发行包内含 Python 与 Pillow。MiniCPM-V 可按项目说明另配到 app/models/vision。VoxCPM2 的 CUDA 依赖需要源码环境，详见[语音配置](voice.md)。CAM 另按[设备部署指南](deployment.md)安装。
