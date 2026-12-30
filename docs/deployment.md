# 从空白应用环境部署 BabyMind

适用于已运行 MaixPy 系统、可管理的松果 CAM（MaixCAM2 / AX630C）与 Windows 电脑。无需原开发目录、历史数据库、预配令牌或训练环境。这里安装的是应用，系统固件、驱动和网络接入请先按开发板提供方的说明准备。

## 1. 电脑端

1. 安装 Windows x64 Python 3.12（包含 pip、venv 和启动器），确认有微软雅黑、浏览器和 Windows OpenSSH 客户端。把整个源码包解压到可写目录。以下 PowerShell 命令均在仓库根目录运行。
2. 执行下面的命令，安装脚本只在当前目录创建 .venv，并从 requirements.txt 安装 Pillow。离线环境可先在同架构电脑用 py -3.12 -m pip download -r requirements.txt -d wheels 准备依赖，复制 wheels 后设置 $env:PIP_NO_INDEX="1" 和 $env:PIP_FIND_LINKS="$PWD\wheels"。
3. 看到 0.12.3 后先验证合成演示。演示和连接相机都不要求 MiniCPM 权重。体验结束关闭演示窗口。

~~~powershell
.\SetupHost.cmd
.\HostDemo.cmd
~~~

## 2. 板端前提与连接

- 设备和电脑连接同一可信局域网，避免访客网络隔离。同步两端时间，建议路由器为设备保留地址。仅在内网使用，不要向公网开放 SSH 或 TCP 8843。
- 首次安装需要设备开放授权的 root SSH 管理和密钥登录。按设备管理界面提供的方式启用 SSH，将电脑的 OpenSSH **公钥**登记到设备。缺少密钥时可用 ssh-keygen -t ed25519 创建新密钥，已有密钥不要覆盖。有口令的密钥需先加载到 ssh-agent。
- 设备需有 Python 3.9+、MaixPy 的 nn.YOLO11、触屏、音频和相机模块、Pillow 9.1+、SQLite、SSL、OpenSSL 命令行和系统中文字体 /maixapp/share/font/SourceHanSansCN-Regular.otf。应用目录 /maixapp/apps 和 /root 需可写且各有超过 150 MiB 可用。缺失系统组件时先恢复兼容的板厂运行环境。
- 退出占用摄像头和 NPU 的应用。默认模型需要 AI ISP 开启、虚拟 NPU 模式。使用其他模式时见下方板载模型方案。

将示例地址换成设备 Wi-Fi 页面显示的 IPv4。第一次 SSH 连接时通过可信的设备控制台或管理员核对主机指纹后再接受。第二条 SSH 命令必须无需输入密码成功。

~~~powershell
$cam = "192.168.1.23"
ssh "root@$cam" "hostname"
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "root@$cam" "python3 -V"
$py = ".\.venv\Scripts\python.exe"
& $py setup_cam.py check $cam
~~~

check 检查系统和安装冲突，不创建应用。已出现 babymind 注册项、应用目录或 /root/babymind-b-1218 时会拒绝覆盖。已有设备请先备份并使用对应版本的升级流程，不要清空数据重试。

## 3. 首次安装，二选一

**默认使用自训模型**。这一步自动打包、对照源码检查应用清单、校验权重、通过 SSH 发送应用和两个模型文件，在设备上实际加载模型后才注册。

~~~powershell
& $py setup_cam.py install $cam
~~~

**使用板载模型**时，改用下面两条命令。要求 /root/models/yolo11n_pose.mud 及对应权重存在，输入为 640×480。此选项不会传输自训权重。安装完成后不再执行另一种安装。

~~~powershell
& $py setup_cam.py check $cam --stock
& $py setup_cam.py install $cam --stock
~~~

安装器在板端生成随机令牌、独立 TLS 私钥和含初始局域网 IP 的自签证书（825 天）。请在证书到期前安排维护并重新配对。密钥留在设备，安装器不修改开机自启、不自动重启。正常安装后的路径如下。

| 路径 | 作用 |
|---|---|
| /maixapp/apps/babymind | 应用与触屏资源 |
| /root/babymind-b-1218/640 | 默认方案的 b.mud、b.axmodel |
| /root/babymind-b-1218/monitor | 凭据、运行状态、照护记录与录像。板载方案有 use-stock 标记 |
| /root/babymind-b-1218/app.info.before | 安装前的应用注册表备份 |

## 4. 启动与验收

1. 返回设备桌面，打开「宝宝看护」。若图标未刷新，先安全退出其他任务并手动重启。等待画面稳定后执行下面的命令。
2. verify 在板内读取令牌，经 TLS 校验证书并访问 /health。应打印 CAM 版本和大于零的 FPS。这里仅验证板端服务，跨设备连接还需完成扫码。
3. 触屏设置打开一次性配对码，在电脑连接引导中扫码或选取二维码图片。90 秒过期可重新生成。配对由 Windows 当前账户保护，勿分享二维码；如使用了图片，配对后及时清理。
4. 在电脑上确认实时画面随设备变化。添加一条测试照护记录并刷新确认。需要录像时在触屏单独授权，用获准拍摄的非敏感测试场景检查事件和回放。哭声提示和听音需要独立授权。最后关闭测试权限，必要时再从触屏开启自启。

~~~powershell
& $py setup_cam.py verify $cam
.\Host.cmd
~~~

## 5. 排查和恢复

| 现象 | 处理方式 |
|---|---|
| ssh 失败 | 核对 IP、密钥、Windows ssh-agent 与设备 SSH 权限。指纹变化时先确认设备身份，不要关闭主机校验 |
| 模型加载失败 | 检查 AI ISP、虚拟 NPU 和剩余内存。确认安装未完成后可以改用 --stock |
| 无法连接或 FPS 为零 | 等待 10 秒后重试，确认设备的 wlan0 地址、网络隔离、时间、摄像头占用与 8843 端口 |
| 安装被中断 | 先检查实际目录和 app.info。若已注册，先尝试启动和 verify。若仅有残留，退出应用，备份后将新增目录移到私有备份位置再重试 |
| 需要撤销首次安装 | 关闭自启、退出应用，先备份设备数据。只移出 babymind 应用目录和专属数据目录，并从 app.info 移除对应区段。若有其他应用变化，切勿整份覆盖注册表 |

常规错误会在写入注册表前回滚。突然断电和外部同时修改不在保证范围内。打包产生的 outputs/camera/babymind.zip 仅含应用，单独拷贝无法代替首次安装。源码版不提供签名升级服务。

## 6. 本地复查

下面的部署测试使用临时目录、OpenSSL 和本机 HTTPS，不连接开发板。Windows 可安装 Git for Windows 或把 openssl 加入 PATH。测试覆盖两个模型分支、坐标映射、凭据、拒绝覆盖、损坏文件、注册失败回滚和健康检查；MaixPy 模型加载由测试替身代替，仍需真机验收。

~~~powershell
& $py pineacam_app/babymind/package_cam.py
& $py -X utf8 -m unittest test_deploy test_host_app
~~~
