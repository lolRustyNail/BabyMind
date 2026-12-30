# BabyMind · 松果看护

**少翻录像，多陪一会儿。**

松果 CAM 在本地记录宝宝的活动，电脑端用 MiniCPM-V 帮你找回记得的那一幕。

[🌐 在线网页版](https://lolrustynail.github.io/BabyMind/) · [▶ 观看 90 秒宣传片](docs/BabyMind-90s.mp4) · [快速体验](#快速体验) · [Windows 原生构建](docs/windows.md) · [睡前故事](#用家长的声音讲睡前故事) · [双端部署](docs/deployment.md) · [功能一览](#功能一览) · [本地推理](#本地推理) · [源码导航](#源码导航)

[![点击观看 BabyMind 宣传片，从四段相似录像中找回宝宝伸手拿黄色圆环的瞬间](docs/promo-cover.jpg)](docs/BabyMind-90s.mp4)

**只记得一个黄色圆环，能找到宝宝伸手的那一刻吗？** 点击封面观看 90 秒演示。本片为纯音乐版，也可以在 [在线网页版](https://lolrustynail.github.io/BabyMind/#film)（或本地打开 [README.html](README.html)）中按章节播放。

*片中使用 Blender 仿真和早期界面，测试结果来自合成场景。Tab5 回放与手机协作是规划演示，当前交付范围为松果 CAM 和 Windows 上位机。*

> [!TIP]
> 推荐查看完整图文排版与在线视频演示：[BabyMind 在线网页版](https://lolrustynail.github.io/BabyMind/)；如已下载源码，也可以在浏览器中直接打开同目录的 [README.html](README.html)。

## 快速体验

**Windows 原生版**　运行 [BuildWindows.cmd](BuildWindows.cmd) 即可从源码构建带 WebView2 窗口的 x64 便携包和安装向导。启动器、窗口宿主、应用清单与安装器源码均在 [windows](windows/) 目录。见[环境、离线构建和回退测试](docs/windows.md)。

**手边没有开发板也能试用。** 在 Windows 上安装 Python 3.12，解压完整项目，在项目根目录依次双击以下两个文件。

1. [SetupHost.cmd](SetupHost.cmd) 创建独立环境并安装 Pillow，首次运行需要联网。
2. [HostDemo.cmd](HostDemo.cmd) 打开演示版。先看「看护台」里的动作，再去「事件中心」选一段录像，最后看「成长日记」如何汇总一天的记录。

演示使用合成数据，无需模型或密钥。默认的演示问答不会运行真实模型。想验证模型输出，请看[本地推理](#本地推理)。

**已有松果 CAM？** 按[首次安装指南](docs/deployment.md)检查设备、安装应用并扫码配对，然后运行 [Host.cmd](Host.cmd)。

## 用家长的声音讲睡前故事

今晚讲《小熊找月亮》，明晚换成孩子想听的小火车。家长可以自己写故事，也可以选用内置故事，或让已配置的文字模型按主题生成初稿。

![睡前故事界面，左侧编辑正文，右侧选择家长声音克隆，下方调节松果 CAM 音量](docs/pc-story.png)

1. **准备故事**　在电脑端打开「睡前故事」，选好正文，读一遍并修改不合适的内容。
2. **选择声音**　切换到「家长声音克隆」，点击「上传 WAV 录音」。建议在安静的环境中录制 5–15 秒自然说话声，只使用本人或已获明确授权的声音。
3. **先听再播**　配置本机 VoxCPM2 后，点击「合成并试听」。确认内容和音量，再点「发送到相机播放」。播放时可随时点「停止」。

参考录音只保存在这台电脑上，可在页面删除。发送给松果 CAM 的是故事音频。也可以选择「声音设计」描述想要的音色，或直接播放一段 3 分钟以内的 WAV 故事录音。

> **演示说明**　截图来自基础演示环境。另在[语音环境](docs/voice.md)使用真实 VoxCPM2 生成虚构参考音并复刻朗读，输出通过相机 WAV 格式校验。未用家庭录音，未评估音色相似度，未在实机播放。录好的故事无需模型即可试听。

## 功能一览

![松果 CAM 触屏演示，依次展示日间看护、活动记录和夜间模式](docs/cam-demo.gif)

*松果 CAM 0.3.12 · Windows 上位机 0.12.3 · 机身为 Blender 渲染，界面由当前应用绘制。[查看静态图](docs/cam.png)*

### 看护台 · 先看动作，需要时再看实景

![看护台里的宝宝依次抬手、双手靠近脸、屈膝，再自然舒展](docs/pc-motion.webp)

*上位机的 3D 模型由模拟姿态点驱动，右侧数据仅作界面示例。[查看静态图](docs/pc-nursery.png)*

松果 CAM 在设备上跟踪姿态，记录扭头、挥手、踢腿等活动。电脑端用姿态点绘制 3D 动作，也能切换到实时画面。看不清或跟踪中断时，请直接核对实景。

- **设备触屏**　取景、调整看护范围、查看今日动态，夜间可切换深色界面。
- **声音与提醒**　分别开启听音、哭声提示和事件录像。电脑端可按住说话、播放安抚声，或查看本次会话的提醒。

### 事件中心 · 找到想回看的几秒钟

![事件中心，左侧是录像片段，右侧可按时间回看关键帧](docs/pc-events.png)

开启事件录像后，可按时间选择片段，沿时间轴逐帧查看。配置本地模型后，还可以输入画面里的物品，例如“黄色圆环”，查找相关片段。选中录像后，让 MiniCPM-V 描述画面，再对照原片确认。

### 成长日记 · 把一天的记录放在一起

![成长日记，按天查看照护摘要、活动统计与时间线](docs/pc-diary.png)

- **记录与趋势**　补录喂养、睡眠、排便、体温、生长和用药，按天对照变化。
- **日报与问答**　查看当日活动与录像摘要，向相机上的事件记录提问。
- **导出**　保存 Markdown 日记、照护与事件 CSV、录像抽帧 ZIP 或看护摘要 PDF。生成 PDF 需要电脑上有兼容的浏览器。

*以上截图来自当前上位机，使用模拟记录与 Blender 仿真片段。*

## 模型与隐私

- **松果 CAM**　随包提供[自训姿态模型](docs/pose-model.md)和[哭声分类参数](docs/cry-model.md)。也可选用兼容的板载姿态模型。哭声提示需要在触屏上单独开启。
- **电脑本机**　MiniCPM-V 负责画面检索和关键帧解读，需要另行安装。睡前故事可先用离线文字模板，合成语音需要额外的 VoxCPM2 环境。
- **可选云端**　在「AI 与隐私」配置 MAP 密钥并授权后，可手动发起云端解读。原片保存在相机上，云端会收到选中的画面和提示词，画面里可能包含人脸和家庭物品。

> 活动、声音和模型描述仅供回看，不能判断呼吸、健康或安全状况，也不能替代成人看护。请勿在公开反馈中上传家庭影像、配对码或密钥。

## 设备安装

先读[从零部署与故障恢复](docs/deployment.md)。准备 Windows Python 3.12、已核对主机指纹的 SSH 密钥登录和 MaixPy 系统。下列命令仅用于未安装 BabyMind 的板子，地址需替换为设备的实际 Wi-Fi 地址。先运行 SetupHost.cmd，再逐条执行，每一步成功后再继续。

```powershell
$cam = "192.168.1.23"
$py = ".\.venv\Scripts\python.exe"
& $py setup_cam.py check $cam
& $py setup_cam.py install $cam
# 在设备桌面打开「宝宝看护」，等待摄像头启动
& $py setup_cam.py verify $cam
.\Host.cmd
```

安装工具自动构建应用，默认部署[自训姿态模型](docs/pose-model.md)，在设备生成独立证书和令牌。默认模型要求 AX630C 虚拟 NPU。若使用原厂 640×480 模型，给 check 和 install 都添加 --stock。启动成功后在触屏设置打开一次性配对码，使用上位机扫码。录像、听音和哭声提示分别授权。

## 本地推理

从 [OpenBMB 模型仓库](https://huggingface.co/openbmb/MiniCPM-V-4.7-1B-gguf) 和 [llama.cpp 发布页](https://github.com/ggml-org/llama.cpp/releases) 获取下列文件。开发环境使用 Windows x64 build 13435（0c93da0d7）。使用支持 MiniCPM-V 4.7、视觉投影及 vision.py 启动参数的 Windows llama.cpp 构建，保留配套 DLL。权重和运行时不随源码分发。

```text
models/vision/MiniCPM-V-4_7-1B-Q8_0.gguf
models/vision/mmproj-model-f16.gguf
models/vision/runtime/llama-server.exe
```

```powershell
.\.venv\Scripts\python.exe -X utf8 pineacam_app/monitor/test_vision.py
```

脚本生成 76 帧合成画面，红圆从左向右移动，蓝矩形保持在下方。检查输出的六个相对时间（毫秒）为 -4000、-1400、0、1200、4000、8400，再对照六句模型描述。实测首帧描述红圆靠左，末帧靠右，中间帧位置描述有偏差。脚本只断言采样时间，文字需人工核对。此实验验证本地推理链路，不能代表真实看护准确率。

实现见 pineacam_app/monitor/vision.py 的 sheet、model_session、infer 及 host_app/ai/local.py。提示词限定可见事实，代码对部分不恰当输出回退到人工核对。模型服务仅监听本机。若启动失败，核对运行时参数兼容性、权重路径及可用内存。

## 运行与测试

若独立窗口无法打开，在项目根目录运行以下命令，复制终端输出的本机地址到浏览器。不要分享带会话令牌的地址。

```powershell
.\.venv\Scripts\python.exe -m host_app --demo --no-open
```

按 Ctrl+C 停止服务。完整测试需要 Windows、Git for Windows 自带的 OpenSSL 或独立 OpenSSL，以及以下依赖。先生成 CAM 包，再运行自动化测试。

当前版本在 Windows 上通过 285 项测试，另完成原生窗口、对讲失焦、临时安装、升级及回退验证。设备部署测试使用模拟环境。详见[设备部署](docs/deployment.md)、[Windows 验证](docs/windows.md)和[可选语音验证](docs/voice.md)。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -X utf8 pineacam_app/babymind/package_cam.py
.\.venv\Scripts\python.exe -X utf8 -m unittest discover
```

## 范围与归属

**自有代码采用 [GNU AGPL-3.0-only](LICENSE)**，涵盖松果 CAM、上位机、Windows 原生程序和构建脚本中的原创代码。预训练与自训模型、界面素材、品牌和第三方组件分别列于[授权说明](THIRD_PARTY.md)，请在公开分发前核对对应授权。

本仓库包含 Windows 安装器源码，不附带已编译的安装器、家庭数据、设备凭据、签名私钥、训练数据或训练工具。MiniCPM、VoxCPM2 和运行时按需另配。更新模块仅包含验签公钥。

- host_app/ui/jsQR.js 保留 jsQR 1.4.0 的 Apache 2.0 声明。
- pineacam_app/monitor/qrcodegen.py 保留 Project Nayuki 的 MIT 声明。
- 哭声模型含训练参数，ESC-10 数据来源、署名和局限见 [模型说明](docs/cry-model.md)。未附训练音频。
- panel.png 与 rocking.png 为 BabyMonitor 日常主题衍生资源。动图机身来自项目的 MaixCAM2 参考装配渲染，屏幕展示白天看护、活动记录与夜间模式。

## 源码导航

电脑端从 [host_app/__main__.py](host_app/__main__.py) 启动，松果 CAM 从 [pineacam_app/babymind/main.py](pineacam_app/babymind/main.py) 启动。查看 MiniCPM-V 如何抽帧和解读录像，请从 [vision.py](pineacam_app/monitor/vision.py) 开始。

```text
BabyMind/
├── assets/                             # 设备端资源
│   └── pose/                           # 自训姿态模型
│       ├── b.axmodel
│       └── b.mud
├── docs/                               # 界面预览与模型说明
│   ├── BabyMind-90s.mp4                # 90 秒宣传片
│   ├── cam-demo.gif                    # 设备界面动画
│   ├── cam.png
│   ├── cry-model.md
│   ├── deployment.md                   # 首次安装、验收与恢复
│   ├── pc-diary.png
│   ├── pc-events.png
│   ├── pc-motion.webp                  # 看护台 3D 动作演示
│   ├── pc-nursery.png
│   ├── pc-story.png                    # 家长声音克隆与睡前故事
│   ├── pose-model.md
│   ├── promo-cover.jpg                 # 宣传片封面
│   ├── voice.md                        # 本机语音配置
│   ├── windows.md                      # 原生版构建和验证
│   ├── 上位机使用说明.md
│   └── 上位机验证记录.md
├── host_app/                           # 电脑上位机
│   ├── ai/                             # 模型服务、权限与用量管理
│   │   ├── __init__.py
│   │   ├── gate.py
│   │   ├── key_store.py
│   │   ├── limits.py
│   │   ├── local.py
│   │   ├── map.py
│   │   ├── mock.py
│   │   ├── service.py
│   │   ├── settings.py
│   │   ├── transport.py
│   │   ├── types.py
│   │   └── usage.py
│   ├── ui/                             # 上位机网页界面
│   │   ├── ai.css
│   │   ├── ai.js
│   │   ├── app.js
│   │   ├── avatar.js
│   │   ├── baby_rig.js
│   │   ├── capture.js
│   │   ├── care.js
│   │   ├── devices.css
│   │   ├── devices.js
│   │   ├── diary.js
│   │   ├── events.js
│   │   ├── export.js
│   │   ├── index.html
│   │   ├── intercom.css
│   │   ├── intercom.js
│   │   ├── jsQR.js
│   │   ├── nursery.js
│   │   ├── pose_continuity.js
│   │   ├── qa.js
│   │   ├── report.js
│   │   ├── setup.js
│   │   ├── story.js
│   │   ├── style.css
│   │   ├── system.js
│   │   ├── trends.js
│   │   └── workspace.css
│   ├── __init__.py
│   ├── __main__.py                     # 电脑端启动入口
│   ├── alerts.py
│   ├── companion.py
│   ├── demo.py
│   ├── desktop.py
│   ├── device.py
│   ├── diary.py
│   ├── events.py
│   ├── export.py
│   ├── intercom.py
│   ├── pairing.py
│   ├── preferences.py
│   ├── report.py
│   ├── server.py
│   ├── service.py
│   ├── story.py
│   ├── update_key.py
│   ├── updates.py
│   ├── voice_loader.py                 # VoxCPM2 分批加载
│   └── win_tray.py
├── pineacam_app/                       # 松果 CAM 应用与两端共用模块
│   ├── babymind/                       # 触屏应用、打包与部署
│   │   ├── app.yaml
│   │   ├── appearance.py
│   │   ├── deploy.py
│   │   ├── main.py                     # CAM 触屏入口
│   │   ├── package_cam.py              # 生成 CAM 应用包
│   │   ├── panel.png
│   │   └── rocking.png
│   └── monitor/                        # 设备看护服务、电脑端推理与测试
│       ├── board_link.py
│       ├── carelog.py
│       ├── clips.py
│       ├── cry.py
│       ├── cry_weights.py
│       ├── daily.py
│       ├── feed.py
│       ├── index.html
│       ├── monitor.py                  # 看护服务入口
│       ├── motion.py
│       ├── observations.py
│       ├── pairing.py
│       ├── qrcodegen.py
│       ├── questions.py
│       ├── retrieval.py
│       ├── sound.py
│       ├── speaker.py
│       ├── test_clips.py
│       ├── test_motion.py
│       ├── test_observations.py
│       ├── test_questions.py
│       ├── test_vision.py              # 合成画面推理示例
│       ├── tracking.py
│       ├── vision.py                   # 电脑端 MiniCPM-V 推理
│       └── watch.py
├── tests/                              # 双端回归测试
│   ├── __init__.py
│   ├── test_alerts.py
│   ├── test_board_link.py
│   ├── test_camera_panel.py
│   ├── test_carelog.py
│   ├── test_daily_setup.py
│   ├── test_host_ai.py
│   ├── test_host_desktop.py
│   ├── test_host_release.py
│   ├── test_intercom.py
│   ├── test_pc012.py
│   ├── test_sound.py
│   ├── test_story.py
│   ├── test_watch.py
│   └── test_watch_transport.py
├── validation/                         # 安装、原生窗口与真实语音验证
│   ├── native_chrome_layout.cjs
│   ├── native_focus.py
│   ├── native_window.py
│   ├── setup_test.py
│   ├── SetupTest.cs
│   └── voice_local.py
├── windows/                            # Windows 原生版源码
│   ├── Launcher.cs
│   ├── NativeHost.cs
│   ├── NativeHost.manifest
│   └── Setup.cs
├── .gitattributes
├── .gitignore
├── build_host_release.py               # 打包、校验与构建安装器
├── BuildWindows.cmd                    # 构建 Windows 原生发行包
├── Host.cmd                            # 连接真机
├── HostDemo.cmd                        # 无硬件演示
├── LICENSE                             # AGPL-3.0-only
├── README.html                         # 本地网页预览
├── README.md
├── requirements-test.txt
├── requirements-voice.txt
├── requirements.txt
├── setup_cam.py                        # 设备预检、安装与服务验证
├── SetupHost.cmd                       # 安装 Windows 上位机依赖
├── test_deploy.py                      # 部署流程测试
├── test_host_app.py                    # 上位机测试
└── THIRD_PARTY.md                      # 模型、素材及第三方授权边界
```
