# 许可与来源说明

本页是 GardenPilot 的统一许可入口：说明主许可证与第三方组件的适用范围、许可原文的位置，以及发布和再分发时需要保留的署名与注意事项。GardenPilot 没有把第三方条款合并或替换成单一许可证，各组件仍按各自的原文授权；本页与原文不一致时以原文为准，本页不构成法律意见。

## 适用范围

| 范围 | 位置 | 许可 | 原文与说明 |
| --- | --- | --- | --- |
| GardenPilot 自有代码与文档 | `garden_app.py`、`garden_pilot/`（下列单独授权的组件、共享运行时中的上游代码、素材和译文除外）、`selftest.py`、`tools/`、`docs/` | AGPL-3.0 | [LICENSE](../LICENSE) |
| 蓝色星原引擎中上游有权授权的代码（下列独立组件除外） | `garden_pilot/ap/engine/` | AGPL-3.0（上游 ok-ap v0.11.7，部分家园模块采用 v0.12.3） | [LICENSE](../garden_pilot/ap/licenses/LICENSE)、[NOTICE.md](../garden_pilot/ap/licenses/NOTICE.md) |
| 蓝色星原家园规划器 | `garden_pilot/ap/engine/home/optimization/` | Apache-2.0 | [LICENSE](../garden_pilot/ap/licenses/home-optimization/LICENSE) |
| 白银之城引擎中上游有权授权的代码（下列独立组件除外） | `garden_pilot/sp/engine/` | AGPL-3.0（上游 ok-sp） | [LICENSE](../garden_pilot/sp/licenses/LICENSE)、[NOTICE.md](../garden_pilot/sp/licenses/NOTICE.md) |
| 脚本框架与共享运行时中沿用上游框架的部分 | `garden_pilot/runtime/`、`garden_pilot/sp/engine/` | ok-script 许可：Apache-2.0 + Commons Clause v1.0 + 附加条款 | [ok-script.txt](../garden_pilot/sp/licenses/ok-script.txt)、[Apache-2.0.txt](../garden_pilot/sp/licenses/Apache-2.0.txt) |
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

## 组合分发的许可兼容性

[AGPL 第 10 条](../LICENSE)限制对其授予的权利另加限制。框架许可中的 Commons Clause 和附加条款包含出售、营销等限制。框架条款只说明框架的使用条件，不能据此推断整个程序可闭源发布，也不能将其限制套用到全部 AGPL 代码。

**组合分发授权待核实。** 发布前应按实际引入的版本、代码来源和集成方式核实哪些部分独立分发、哪些构成同一受许可约束的作品，并留存相应授权依据。若同一作品无法同时满足各项条件，应先取得相应权利人的兼容授权或替换涉及的实现，再分发该组合。署名、附带许可原文和公开源码各有作用，单凭这些手续无法解决许可冲突。

## 脚本框架许可（ok-script）

[`ok-script.txt`](../garden_pilot/sp/licenses/ok-script.txt) 的原文为 Apache License 2.0，另加 Commons Clause License Condition v1.0 与附加条款；与 Apache 2.0 冲突之处以 Commons Clause 与附加条款为准。要点如下，具体以原文为准：

- **署名**：使用、包含或衍生自该框架的项目，必须在项目网站、GitHub 仓库或软件本体至少一处提到 ok-script，并链接到 <https://ok-script.com/> 或 <https://github.com/ok-oldking/ok-script>，保持合理可见；修改版和再分发版本同样要保留。
- **出售限制（Commons Clause）**：不得「出售」该软件本身（出售、出租、出借、授权或以其他对价转让）。原文列出了在更大应用中分发的例外，应按其条件逐项核实，并同时遵守其他附加条款。
- **附加条款**：可以在闭源和商业项目中使用，也可以对包含它的自有应用、服务或支持收费，但不得售卖该软件本身或基于它为主的竞品；可以 fork、改进并保持开源免费，但不得改名或只做少量修改后作为竞品售卖或营销；不得用于黑客、未授权访问、恶意软件、欺诈等非法活动；使用其 Qt UI 或基于 PyQt-Fluent-Widgets 的组件时，另行遵守上游 <https://github.com/zhiyiYo/PyQt-Fluent-Widgets> 的许可。
- 除上述条款外适用 Apache-2.0 的版权、声明、专利、保证与责任条款；软件按「AS IS」提供。

## 其他第三方组件

- 白银之城引擎附带的第三方代码、模型与独立启动器适用各自许可，原文集中在 `garden_pilot/sp/licenses/`：`silverpalace-auto-MIT.txt`、`SilverPalaceGachaStats-MIT.txt`、`PyAppify-MIT.txt`、`GPL-3.0.txt`、`LGPL-3.0.txt`、`Qt-NOTICE.txt`、`Apache-2.0.txt`，来源与修改说明见 [`THIRD_PARTY.md`](../garden_pilot/sp/licenses/THIRD_PARTY.md)。
- Python 依赖的版本与许可标识见 [`DEPENDENCIES.md`](../garden_pilot/sp/licenses/DEPENDENCIES.md)；打包环境中原样保留的各个 `*.dist-info/licenses/`、`runtime/LICENSE.txt` 等上游声明随安装包分发。
- 保留要求：MIT 许可需保留版权声明与许可原文；Apache-2.0 需保留声明并标明修改过的文件；Qt、PySide6 与 Shiboken6 按 LGPLv3/GPLv3 作为可替换的动态库使用，允许替换库和为调试修改进行逆向工程。

## 当前署名与核对结果

- **框架署名**：[`garden_pilot/sp/licenses/THIRD_PARTY.md`](../garden_pilot/sp/licenses/THIRD_PARTY.md#框架与参考) 的「框架与参考」一节列出了框架名称、版权方与上游 GitHub 链接，并指向同目录的 `ok-script.txt` 原文；[README](../README.md#许可与来源) 的「许可与来源」和「关于」页的「查看许可说明」都指向本页与该说明。发布前按附加条款第 4 条复核实际可见性及链接。
- **原文齐全**：根目录 `LICENSE`、`assets/THIRD_PARTY_LICENSE.txt`、`garden_pilot/ap/licenses/` 与 `garden_pilot/sp/licenses/` 下的许可原文、版权声明和第三方说明保持原样，未改写条款。
- **简中与可选译文**：两款游戏默认只加载并随包分发简体中文译文；蓝色星原的其他语言译文仅在显式设置 `GARDENPILOT_AP_LANGUAGE` 时从项目仓库按固定 Git 对象读取到内存，不在本地保留文件。译文内容同样属于原有许可范围。

## 发布前核对清单

1. 不要删除或改写 `LICENSE`、`assets/THIRD_PARTY_LICENSE.txt`、`garden_pilot/ap/licenses/`、`garden_pilot/sp/licenses/` 中的许可原文、版权声明与第三方说明。
2. 保留框架署名与上游链接：README 的「许可与来源」、`garden_pilot/sp/licenses/THIRD_PARTY.md#框架与参考`、关于页的许可说明入口，以及本页随包副本。
3. 不得单独出售该框架或以其为主的竞品，也不得改名或微调后作为竞品售卖或营销；商业使用与对自有应用收费时遵守上述附加条款。
4. 核实组合分发的许可兼容性。安装包应能取得与 Release 标签一致的对应源码，支持远程交互的修改版另按第 13 条提供源码入口。
5. 按 [打包清单](../GardenPilot.spec) 核对安装包的 `_internal/` 目录。保留 `LICENSE`、`docs/licenses.md`、`README.md`、`GardenPilot.spec`、`assets/THIRD_PARTY_LICENSE.txt`、两款游戏的 `licenses/` 和 `i18n/zh_CN/`，并检查本页的相对链接在离线环境下均有目标文件。
6. 新增第三方代码、模型、素材或依赖时，同时更新 `THIRD_PARTY.md`、`DEPENDENCIES.md` 与本页，并保留其许可原文。
7. 不要通过合并目录或改名改变任何第三方条款的适用范围；对条款有疑问时以原文为准，必要时咨询专业人士。
