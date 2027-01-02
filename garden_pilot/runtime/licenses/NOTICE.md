# 共享运行时来源

GardenPilot 的共享运行时（`garden_pilot/runtime/gpcore/`）与内置引擎服务（`garden_pilot/runtime/engine/`、`garden_pilot/ocr.py` 等）由 GardenPilot 项目自主实现和维护，不再依赖或使用第三方自动化框架的运行时代码。共享运行时适用项目主许可证 AGPL-3.0，全文见[许可证原文](LICENSE.txt)；逐文件校验值见[文件来源清单](sources.json)。

2026-12-31 完成了任务调度、配置存取、模板识别、OCR 接入、窗口管理、截屏、后台输入、云浏览器与运行时基础设施的自主实现替换。五款游戏继续使用各自原有的引擎代码、模板、译文与素材，它们的来源和授权分别记录在对应目录的 `licenses/` 中，详见[统一许可说明](../../../docs/licenses.md)。

## 模块说明

任务排队、运行与停止、启动请求、延时回调、任务注册、配置存取和全局选项由 GardenPilot 实现。`runtime/engine/` 提供这些服务，`runtime/gpcore/` 承接内置引擎导入。应用的定时计划由 `garden_pilot/scheduler.py` 和编排层处理。

模板目录、坐标与缩放、区域匹配、遮罩、OCR 调用、结果解析和坐标回算由 GardenPilot 实现。五款游戏继续使用现有 PNG 和 COCO 资源，OCR 推理使用原有 ONNX OCR 模型及 OpenVINO 后端配置。

窗口定位与几何、普通 WGC 会话、GDI 取帧、后台窗口消息、前台输入与云浏览器适配由 GardenPilot 实现。WGC 通过独立的 `windows-capture` 依赖取帧并保留帧时间戳。所有游戏窗口截图统一使用普通 WGC 或备用 GDI 方式，不包含独立的 HDR 截屏实现。

设备管理只选择 Windows 游戏窗口和云浏览器。旧 Android、ADB 和模拟器后端不再随包分发；旧设备选择会切换到当前游戏支持的方式。Windows 子会话继续由 GardenPilot 的独立运行器处理。

运行截图、标注归档、图片回放和本机线程诊断由 GardenPilot 实现。旧诊断脚本、跨平台剪贴板副本和无配置使用的 OCR 模型下载器已移除；截图仍执行项目遮挡和处理器，本机剪贴板使用 Windows 接口，OCR 沿用已部署的模型。

来源清单中的文件均为 `GardenPilot` 自有实现。第三方游戏逻辑、译文、识别素材和其他独立组件各自保留原有授权。
