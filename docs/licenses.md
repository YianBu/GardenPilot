# 许可与来源说明

本页是 GardenPilot 的统一许可入口：说明主许可证与第三方组件的适用范围、许可原文的位置，以及发布和再分发时需要保留的署名与注意事项。GardenPilot 没有把第三方条款合并或替换成单一许可证，各组件仍按各自的原文授权；本页与原文不一致时以原文为准，本页不构成法律意见。

README 的许可入口随安装包提供。[README](../README.md#许可与来源)

## 适用范围

| 范围 | 位置 | 许可 | 原文与说明 |
| --- | --- | --- | --- |
| GardenPilot 自有代码与文档 | `garden_app.py`、`garden_pilot/`（下列单独授权的组件、素材和译文除外）、`selftest.py`、`tools/`、`docs/` | AGPL-3.0 | [LICENSE](../LICENSE) |
| 蓝色星原引擎中上游有权授权的代码（下列独立组件除外） | `garden_pilot/ap/engine/` | AGPL-3.0（上游 ok-ap v0.11.7，部分家园模块采用 v0.12.3） | [LICENSE](../garden_pilot/ap/licenses/LICENSE)、[NOTICE.md](../garden_pilot/ap/licenses/NOTICE.md) |
| 蓝色星原家园规划器 | `garden_pilot/ap/engine/home/optimization/` | Apache-2.0 | [LICENSE](../garden_pilot/ap/licenses/home-optimization/LICENSE) |
| 白银之城引擎中上游有权授权的代码（下列独立组件除外） | `garden_pilot/sp/engine/` | AGPL-3.0（上游 ok-sp） | [LICENSE](../garden_pilot/sp/licenses/LICENSE)、[NOTICE.md](../garden_pilot/sp/licenses/NOTICE.md) |
| 共享运行时及内置引擎服务 | `garden_pilot/runtime/gpcore/`、`garden_pilot/runtime/engine/`、`garden_pilot/ocr.py` | AGPL-3.0（GardenPilot 自主实现） | [发行包许可](../garden_pilot/runtime/licenses/LICENSE.txt)、[来源与修改声明](../garden_pilot/runtime/licenses/NOTICE.md)、[文件清单](../garden_pilot/runtime/licenses/sources.json) |
| 启动器 Python 组件 | `garden_pilot/runtime/pyappify/` | MIT | [PyAppify-MIT.txt](../garden_pilot/sp/licenses/PyAppify-MIT.txt) |
| 白银之城引擎附带的其他第三方代码、模型与依赖 | `garden_pilot/sp/licenses/` | MIT、GPLv3、LGPLv3、Apache-2.0 等 | [THIRD_PARTY.md](../garden_pilot/sp/licenses/THIRD_PARTY.md)、[DEPENDENCIES.md](../garden_pilot/sp/licenses/DEPENDENCIES.md) |
| 第三方声明与异环素材说明 | `assets/THIRD_PARTY_LICENSE.txt` | AGPL-3.0 全文及异环模板、流程参考说明 | [THIRD_PARTY_LICENSE.txt](../assets/THIRD_PARTY_LICENSE.txt) |
| 其余随程序保留的引擎兼容区与识别素材 | `garden_pilot/ww/engine/`、`garden_pilot/nte/`、`assets/templates/` | 沿用上游原有声明，未改变权利归属 | 见 `assets/THIRD_PARTY_LICENSE.txt` 及各目录原有文件 |
| 引擎译文 | `garden_pilot/ap/i18n/`、`garden_pilot/sp/i18n/` 与可选语言包 | 依各自来源和授权范围核对，云端分发不改变权利归属 | [蓝色星原来源](../garden_pilot/ap/licenses/NOTICE.md)、[白银之城来源](../garden_pilot/sp/licenses/NOTICE.md) |
| 游戏名称、画面、模板、角色图像与模型 | `assets/templates/`、`garden_pilot/ap/assets/`、`garden_pilot/sp/assets/` 等 | 归各自权利人；项目代码许可不改变第三方素材的权利范围 | [THIRD_PARTY.md](../garden_pilot/sp/licenses/THIRD_PARTY.md) |

2026-12-30 的目录调整只是把蓝色星原与白银之城的引擎、识别素材、简中翻译和许可原文从 `vendor/` 移到各游戏模块下的 `engine/`、`assets/`、`i18n/`、`licenses/`，没有修改任何文件的版权归属或许可条款。

## 主许可证：AGPL-3.0

- 全文见根目录 [`LICENSE`](../LICENSE)；`garden_pilot/ap/licenses/LICENSE` 与 `garden_pilot/sp/licenses/LICENSE` 是同一份全文副本。
- 分发受此许可覆盖的程序时保留版权、许可与修改声明。发布二进制包时按第 6 条提供该版本的对应源码及构建所需脚本。
- 第 13 条涉及通过网络与修改版程序远程交互的用户。若修改版支持这种交互，应向这些用户显著提供免费获取该版本对应源码的途径。仅下载静态译文与远程运行程序应分开判断。

## 共享运行时的许可兼容性

[AGPL 第 10 条](../LICENSE)限制对其授予的权利另加限制。共享运行时、设备输入适配与主题补丁均由 GardenPilot 自主实现和维护，适用本项目 AGPL-3.0，不再依赖第三方自动化框架的运行时代码或发行包，因此不存在与框架附加条款的组合分发兼容问题。逐文件校验值见[运行时来源清单](../garden_pilot/runtime/licenses/sources.json)。

## 原框架许可记录

较新框架版本的历史许可原文仍保存在白银之城第三方资料中，包含 [Apache 2.0](../garden_pilot/sp/licenses/Apache-2.0.txt)、Commons Clause 和附加条款。核对旧版本和旧安装包时以相应版本的来源和原文为准。[历史许可](../garden_pilot/sp/licenses/ok-script.txt) · [框架与参考](../garden_pilot/sp/licenses/THIRD_PARTY.md#框架与参考) · [上游仓库](https://github.com/ok-oldking/ok-script)

## 其他第三方组件

- 白银之城引擎附带的第三方代码、模型与独立启动器适用各自许可，原文集中在 `garden_pilot/sp/licenses/`：`silverpalace-auto-MIT.txt`、`SilverPalaceGachaStats-MIT.txt`、`PyAppify-MIT.txt`、`GPL-3.0.txt`、`LGPL-3.0.txt`、`Qt-NOTICE.txt`、`Apache-2.0.txt`，来源与修改说明见 [`THIRD_PARTY.md`](../garden_pilot/sp/licenses/THIRD_PARTY.md)。
- Python 依赖的版本与许可标识见 [`DEPENDENCIES.md`](../garden_pilot/sp/licenses/DEPENDENCIES.md)；打包环境中原样保留的各个 `*.dist-info/licenses/`、`runtime/LICENSE.txt` 等上游声明随安装包分发。
- 保留要求：MIT 许可需保留版权声明与许可原文；Apache-2.0 需保留声明并标明修改过的文件；Qt、PySide6 与 Shiboken6 按 LGPLv3/GPLv3 作为可替换的动态库使用，允许替换库和为调试修改进行逆向工程。

## 当前署名与核对结果

- **运行时署名**见[运行时来源与修改声明](../garden_pilot/runtime/licenses/NOTICE.md)。[历史框架记录](../garden_pilot/sp/licenses/THIRD_PARTY.md#框架与参考)留供复核。
- **原文齐全**：根目录 `LICENSE`、`assets/THIRD_PARTY_LICENSE.txt`、`garden_pilot/ap/licenses/` 与 `garden_pilot/sp/licenses/` 下的许可原文、版权声明和第三方说明保持原样，未改写条款。
- **简中与可选译文**：两款游戏默认只加载并随包分发简体中文译文；蓝色星原的其他语言译文仅在显式设置 `GARDENPILOT_AP_LANGUAGE` 时从项目仓库按固定 Git 对象读取到内存，不在本地保留文件。译文内容同样属于原有许可范围。

## 发布前核对清单

1. 不要删除或改写 `LICENSE`、`assets/THIRD_PARTY_LICENSE.txt`、`garden_pilot/ap/licenses/`、`garden_pilot/sp/licenses/` 中的许可原文、版权声明与第三方说明。
2. 将 `garden_pilot/runtime/licenses/` 下的许可证和来源清单随包保留。
3. 审核新增或升级的共享运行时源码，按实际文件更新来源清单与校验值。
4. 核实组合分发的许可兼容性。安装包应能取得与 Release 标签一致的对应源码，支持远程交互的修改版另按第 13 条提供源码入口。
5. 按 [打包清单](../GardenPilot.spec) 核对安装包的 `_internal/` 目录。保留 `LICENSE`、`docs/licenses.md`、`README.md`、`GardenPilot.spec`、`assets/THIRD_PARTY_LICENSE.txt`、两款游戏的 `licenses/` 和 `i18n/zh_CN/`，并检查本页的相对链接在离线环境下均有目标文件。
6. 新增第三方代码、模型、素材或依赖时，同时更新 `THIRD_PARTY.md`、`DEPENDENCIES.md` 与本页，并保留其许可原文。
7. 不要通过合并目录或改名改变任何第三方条款的适用范围；对条款有疑问时以原文为准，必要时咨询专业人士。
