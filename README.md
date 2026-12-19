# GardenPilot

面向《鸣潮》《异环》Windows PC 客户端和《二重螺旋》云游戏的本地自动化工具，自带中性浅色图形界面，支持每日任务、周常任务、活动关卡与按时间自动执行的计划。

![GardenPilot 界面](docs/screenshot.png)

## 功能

左侧导航分为「计划任务 / 鸣潮 / 异环 / 二重螺旋 / 运行报告 / 日志 / 设置」。

- **计划任务**：按启动时间自动执行每日或每周计划；计划分「客户端行」和「云游戏行」两行，两行同时开始、各自串行，同一游戏的卡片共用一次游戏会话。每日计划可挂「鸣潮每日」「异环每日」「二重螺旋每日」，每周计划可挂「鸣潮-周常乐园」「异环-排球之星」「异环-排球清活力」「异环-钓鱼」「二重螺旋-迷津」。
- **鸣潮**：每日任务自动完成登录、月卡、体力副本、日常奖励、邮件和战令，刷取目标可选培养目标 / 凝素领域 / 铸境研炼 / 模拟领域，附加任务可检查每周乐园、融合声骸与刷取 4C 声骸；周常任务为「鸣潮-周常乐园」。
- **异环**：每日任务自动完成异象巡礼、异象界域或异象追猎、一咖舍、每日领取、商店购买、影院约会和羁遇赠礼等；周常任务包括钓鱼、排球之星和排球清活力。
- **二重螺旋**：云游戏运行，自动启动 Edge 云游戏页面（1600x900 内容区，首次需在页面里登录一次）；每日任务完成夜航手册、今日行程与迷津，迷津默认 5 局。
- **设置**：全局快捷键、后台与开机自启、每日刷新时间、托盘通知、Server酱通知、运行环境自检和配置备份。
- **运行报告 / 日志**：保留最近 7 天运行记录（截图时间线、卡住与停滞判断、错误摘要）；日志页集中筛选和导出日志。

## 直接使用

双击 GardenPilot.exe，以管理员身份启动；在对应游戏页面选好任务后点击「运行任务」。

- 游戏装在非标准目录时，可在 `config/game_paths.json` 中指定路径，例如 `{"wuthering": "F:\\Wuthering Waves", "nte": "F:\\Neverness To Everness"}`；未配置时会自动扫描常见安装目录。
- 异环任务会自动拉起官方启动器并处理登录和月卡弹窗；钓鱼前需要角色站在钓点并已装备鱼竿。
- 各游戏的任务说明与配置细节见 [docs/ww-module.md](docs/ww-module.md)、[docs/nte-module.md](docs/nte-module.md)、[docs/dna-module.md](docs/dna-module.md)。

## 快捷键

- `F9`：空闲时启动当前页面的任务；有任务运行时停止全部。
- `F10`：只停止正在运行的任务。

快捷键可在「设置」页修改，保存在 `config/hotkeys.json`，游戏全屏或窗口未激活时同样有效。

## 从源码运行

需要 Python 3.12：

    python -m pip install -r requirements.txt
    python garden_app.py

也可以运行 `run_source.bat` 或 `run_source_console.bat`。单独运行鸣潮-周常乐园：

    python run_garden.py

后台模式可用 `--background` 或 `--tray` 启动。

## 打包 exe

    python -m pip install pyinstaller
    pyinstaller --noconfirm --clean GardenPilot.spec

打包后把 `dist/GardenPilot/` 整个目录复制到目标机器即可使用。

## 自检

    python selftest.py

离线自检覆盖模板加载、匹配几何、状态机、任务注册表、计划计算与界面自检（加 `--ocr` 时同时检查 OCR），不需要启动游戏。

## 注意

- 截图默认使用 Windows Graphics Capture；游戏以管理员权限运行时本程序也需要管理员权限，否则截图会失败。
- 请勿最小化游戏窗口；模板以 1920x1080 为基准，其他 16:9 分辨率会自动缩放。
- 计划任务在程序完全退出时依赖管理员权限创建的「计划唤醒」Windows 任务；手动运行或停止不会自动退出 GardenPilot。
- 梦魇巢穴任务已移除，不要恢复。
- 第三方许可证原文见 `assets/THIRD_PARTY_LICENSE.txt`（AGPL-3.0），开发约定见 `AGENTS.md`。
