# BabyMind 授权与组件清单

## 自有代码

BabyMind 贡献者的原创程序代码按 GNU Affero General Public License version 3 only（SPDX 标识 AGPL-3.0-only）提供，全文见 LICENSE。程序不附带担保。第三方代码保留自身声明。发布二进制时应同时提供对应版本的完整源码和构建脚本。部署修改版网络服务时请核对 AGPL 第 13 条。此说明不改变第三方条款。

## 随源码分发

| 文件 | 来源与边界 |
|---|---|
| host_app/ui/jsQR.js | [jsQR 1.4.0](https://github.com/cozmo/jsQR)，Apache-2.0，许可正文保留在文件开头 |
| pineacam_app/monitor/qrcodegen.py | [Project Nayuki](https://www.nayuki.io/page/qr-code-generator-library)，MIT，保留文件头 |
| assets/pose/b.axmodel、b.mud | 自训 B 版设备模型及 MaixPy 描述文件。基于 [Ultralytics YOLO11](https://docs.ultralytics.com/modes/train/) 与 [SyRIP](https://github.com/ostadabbas/Infant-Pose-Estimation) 衍生标注。默认训练权重涉及 AGPL-3.0。未提供训练数据、转换环境和训练脚本。单列不解除既有许可义务，公开前仍需确认权重及对应源码分发条件 |
| pineacam_app/monitor/cry_weights.py | 本地分类参数，源自 Karol J. Piczak 整理的 ESC-10，原音频作者及 [CC BY 3.0 归属](https://github.com/karolpiczak/ESC-50/blob/master/LICENSE) 见上游。音频未随包提供。参数的授权需单独确认 |
| panel.png、rocking.png、图标、品牌及 docs 下的图片和动画 | BabyMonitor 日常主题衍生资源、界面截图与三维渲染，代码许可不另行授予素材和商标权。公开再分发前需确认相关授权 |

宣传片 BabyMind-90s.mp4 和封面 promo-cover.jpg 来自 BabyMind 项目已有的 90 秒纯音乐宣传片及其封面。纯音乐版视频含配乐、仿真画面和产品界面。自有代码许可不自动覆盖这些媒体内容，转载或重新配音前请核对相关素材授权。

## Windows 二进制包

- CPython 3.12.7 Windows 嵌入式运行时保留 runtime/python/LICENSE.txt。Pillow 13.0.0 保留 dist-info 许可目录。依赖来源及版本详见包内第三方许可说明。
- 原生构建提取 Microsoft WebView2 SDK 1.0.3650.58 的 x64 加载器和 .NET 库，微软许可与 NOTICE 原文随 native-window 分发。WebView2 Runtime、.NET Framework 与系统字体由用户系统提供。
- 官方 WebView2 包与其他第三方库不因共同分发变更授权；发行前需复核打包方式与许可兼容性。Windows 安装器、启动器、原生宿主及构建工具的源码见对应源码包 windows 目录和 build_host_release.py。

## 外部依赖

模型和运行时须另行取得并遵守各自条款。板端依赖 MaixPy、OpenSSL、系统字体与硬件驱动。电脑端可选 [MiniCPM-V](https://huggingface.co/openbmb/MiniCPM-V-4.7-1B-gguf)、[llama.cpp](https://github.com/ggml-org/llama.cpp)、[VoxCPM2](https://huggingface.co/openbmb/VoxCPM2)、PyTorch、NumPy 与 SciPy。由用户配置的 MAP 云端服务受服务条款约束。上述外部模型和开发环境未附在源码或 Windows 包中。
