# 家长声音复刻与本机语音验证

已录制的故事 WAV（最长 3 分钟）可以直接试听，无需安装语音模型。以下设置用于源码版的「家长声音克隆」和「声音设计」。仅使用自己的声音或明确获授权的录音，首次上手可完全使用合成参考音。

## Windows x64 与 NVIDIA 显卡

已测试组合为 Python 3.12、RTX 4070 Ti、PyTorch 与 torchaudio 2.11.0+cu128、VoxCPM 2.0.3。以下示例使用独立 .voice 环境，不改变便携版或普通演示环境。预留模型约 5 GB 及依赖所需的额外空间。确认驱动支持 CUDA 12.8。基础上位机不需要这些组件。

~~~powershell
py -3.12 -m venv .voice
$py = ".\.voice\Scripts\python.exe"
& $py -m pip install torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu128
& $py -m pip install -r requirements-voice.txt
& $py -m pip check
& $py -c "from huggingface_hub import snapshot_download; snapshot_download('openbmb/VoxCPM2', revision='7936080b41163874f38610f46f438e2c0757f9fd', local_dir='models/VoxCPM2')"
~~~

仅从[官方仓库](https://huggingface.co/openbmb/VoxCPM2)取得模型。不要使用陌生来源的权重。上面命令只需在准备环境时执行。以下命令在同一 PowerShell 会话运行，每次重新打开终端需重新设置变量。

~~~powershell
$py = ".\.voice\Scripts\python.exe"
$env:BABYMIND_VOX_MODEL = (Resolve-Path models/VoxCPM2).Path
$env:BABYMIND_VOX_STREAM = "1"
$env:HF_HUB_OFFLINE = "1"
& $py -X utf8 -m validation.voice_local
& $py -X utf8 -m host_app --window
~~~

最后一行连接已配对的相机。如只想体验界面，改为 -m host_app --demo --window。默认 Host.cmd 使用 .venv，不会自动切换到 .voice。仅当当前账户已经配置了模型和依赖时，才使用其他入口。

## 语音验证

- validation.voice_local 先设计一种虚构声音，使用第一段合成音作为第二段的参考，以不同文字测试免转写声音复刻。脚本不用家庭录音，也不连接相机。
- 两次输出均需通过相机端 parse_wav 检查，格式为单声道、16 kHz、16 位 PCM。脚本验证非空、时长和临时录音清理，不对音色相似度或朗读内容打分。
- 正式使用时选择「家长声音克隆」，建议录制 5–15 秒清晰、安静的 WAV。参考音允许 1–60 秒，最多 10 MB。故事文字和语气可修改。先在电脑试听，再按需发给相机。参考录音保存在电脑当前用户配置目录，可在界面删除。发送给相机的是合成结果。
- 本机合成与故事正文的生成方式分开选择。选择云端生成正文时，按授权发送文字。请勿在公开反馈中上传参考音。

## 运行说明

分批加载路径针对 VoxCPM 2.0.3、BF16 权重及支持 BF16 的 CUDA 显卡。通过 safetensors 的 pread 后端逐张量读取，降低 Windows 提交内存峰值。它依赖已固定的库内部接口，更新版本时须重新验证。若不满足上述硬件条件，可取消 BABYMIND_VOX_STREAM 使用上游加载器；该路径在低可用虚拟内存环境可能失败。缺少本地权重时请先确认目录内有 config.json、model.safetensors、audiovae.pth 和分词器文件。

程序通过 reference_wav_path 指定不附带转写的参考音，使用模型报告的真实输出采样率重采样。详见 [OpenBMB 示例](https://github.com/OpenBMB/VoxCPM)。设备实际播放、麦克风和音色相似度需另外验收。
