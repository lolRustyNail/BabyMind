# BabyMind B · 设备端姿态模型

默认发布的是 640×640 INT8 部署版，供 MaixCAM2 / AX630C 的虚拟 NPU 使用。请开启 AI ISP。两个文件应放在同一目录，安装器会在电脑和板端分别核对 SHA-256。

| 文件 | 用途 | SHA-256 |
|---|---|---|
| b.axmodel | 虚拟 NPU 推理参数与计算图 | acf70c21d1f4176a90aaa18af4375860d1e5708ba5f91315ad2a8f9c8438579d |
| b.mud | MaixPy YOLO11 姿态模型描述 | e252ebc98f8940458efa63054a217f8d0b43f65d91b4b9b18506ed516f569d31 |

输入为 RGB 图像，输出按 COCO 17 个关键点处理。训练以 Ultralytics yolo11n-pose.pt 为基础，在 [SyRIP](https://github.com/ostadabbas/Infant-Pose-Estimation) 衍生标注上微调。设备版使用 Pulsar2 6.0 Lite 转换。未提供原始图像、标注、校准集、训练脚本、训练检查点或中间转换文件。

模型可能在遮挡、多人或低照度画面上漏检或将关键点匹配给错误的人。请回看原片，不要把姿态结果当作呼吸、健康或安全判断。备用板载模型为通用人体姿态模型，不能套用自训模型的测试结果。

## 分发前核对

Ultralytics 在[训练许可说明](https://docs.ultralytics.com/modes/train/)中说明默认训练权重适用 AGPL-3.0。应核对项目实际许可、对应源码要求、SyRIP 使用条件及转换工具条款。该说明不额外授予分发授权。哭声模型来源另见 [cry-model.md](cry-model.md)。
