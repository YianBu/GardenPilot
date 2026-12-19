# 鸣潮引擎目录说明

`garden_pilot/ww/engine/` 只保留鸣潮任务与配置相关的引擎内容：

- `config.py`：鸣潮引擎的默认配置与任务列表；
- `src/`：鸣潮任务、角色循环、战斗、场景与识别实现；
- `assets/`：模板、声骸模型与 `coco_annotations.json`；
- `configs/`：运行时生成和读取的任务配置；
- `i18n/`、`icons/`：翻译与任务图标。

通用脚本运行时 `gpcore/` 与更新适配层 `pyappify/` 已拆分到 `garden_pilot/runtime/`，由鸣潮、异环和二重螺旋引擎共用；启动入口通过 `garden_pilot/ww/bridge.py` 统一设置路径与无界面配置。
