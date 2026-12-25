# GardenPilot 五款游戏流程优化书

2026 年 12 月 25 日　　评审稿　　代码基线 89de3c6，含本地未提交改动

先解决两个影响无人值守运行的问题。第一，单个任务失败后，系统必须知道哪些步骤已完成、当前能否继续。第二，周日清活力不应占住客户端，让后面的游戏一直等。

## 建议先落地的三项改动

| 顺序 | 改动 | 验收时看什么 |
| --- | --- | --- |
| 一　逐项记录 | 每个步骤保留结果和依据。刷本失败先回到安全界面，再执行独立的领奖、邮件或家园任务。 | 刷本失败、邮件已领能同时显示。再次执行不会重复扣资源。 |
| 二　统一周常 | 五款游戏统一在周一 05:00 换周。指定日开始，未完成项从次日起随每日补跑，直到完成或本周结束。 | 周一漏做，周二能补。已完成的周常不因同组其他任务失败而重跑。 |
| 三　周日收尾 | 异环先执行运通全城，再查活力。若仍有余额且后面还有游戏，把排球比赛放到客户端队尾。 | 余额为零时不开赛。有余量时，后续游戏先跑，新周活力不用于补旧账。 |

## 最值得保留的能力

保留现有的客户端与云游戏并行、同款游戏复用会话、全自动登录和赛前导航。优先复用成熟的引擎能力。共用计划、结果、重试和页面进度，各游戏继续负责识别画面、判断消耗和战斗操作。

## 阅读范围

下文先还原本机计划，再逐款分析五个游戏，最后给出共用实现、实施顺序、验收用例和离线回放结果。文末附任务与源码索引。

依据为 Claude 项目记忆、仓库开发约定、当前源码和历史日志。已离线核对 31 个注册入口（30 个普通任务和 1 个引擎入口）及一周的计划展开，未启动游戏。文中的改动和参数均为建议，尚未应用。

## 01　早上六点，五款游戏怎样运行

本机启用的 06:00 计划分两行。客户端按卡片顺序串行，云游戏同时启动。切换客户端必须等上一款退出。两行结束后汇总一次通知。独立计划仍共用运行锁。

| 运行顺序 | 当前配置实际展开的日常 | 随每日检查的周常 |
| --- | --- | --- |
| 客户端 1　鸣潮 | 培养目标 → 日常奖励 → 邮件 → 先约电台 → 按条件补活跃度。版本赠礼当前关闭。 | 周一检查乐园 |
| 客户端 2　异环 | 巡礼 → 界域 → 一咖舍 → 每日领取 → 羁遇赠礼 → 运通全城。 | 周一排球之星，周日清活力 |
| 客户端 3　蓝色星原 | 委托每日 → 家园每日 → 每日收菜 → 一键家园订单。 | 暂无 |
| 客户端 4　白银之城 | 历练 → 城市地产 → 邮件 → 城中漫游或足迹 → 侦探行令。 | 周一咖啡工坊 |
| 云游戏　二重螺旋 | 避险 3 轮 → 今日行程 → 吟游诗集 → 协会。 | 周一检查迷津 |

### 从唤醒到入队

Windows 唤醒任务只负责拉起后台程序。程序启动约 2 秒后检查计划，此后每 30 秒检查一次。本机允许迟到 10 分钟。一次性计划接管当天对应游戏，主计划先剔除它。若选择不排队且到点正忙，需明确记为“本次跳过”。

### 为什么不能只看成功率

12 月 18 至 24 日共 61 条运行记录，其中 21 条标为成功、20 条失败、20 条停止，包含手动调试与旧版本。12 月 24 日 06:13 鸣潮引擎报错却记为成功，06:24 白银之城因未找到窗口未进入任务报告。统计遗漏启动失败，也可能包含误报。

表中顺序来自本机配置与代码。周常位置以各引擎实际流程为准。历史记录仅用于定位问题，不能代表当前版本的成功率。

源码定位　[garden_app.py L1466](../garden_app.py#L1466)、[garden_pilot/orchestration/sequence.py L426](../garden_pilot/orchestration/sequence.py#L426)、[garden_pilot/orchestration/lanes.py L820](../garden_pilot/orchestration/lanes.py#L820)、[garden_pilot/orchestration/plan.py L29](../garden_pilot/orchestration/plan.py#L29)

## 02　鸣潮　合并乐园判断，保留战斗能力

当前有两个任务入口。每日任务由专用引擎运行，独立周常由 GardenRunner 运行。两者已共享乐园坐标和积分解析，但选祝福、结算和重开的判断仍维护两份。

### 当前流程及调整

| 阶段 | 当前行为 | 建议 |
| --- | --- | --- |
| 进入游戏 | 无窗口时优先走库洛启动器，识别“进入游戏”。维持 1920×1080，处理登录、月卡和特殊场景。 | 独立乐园也接入同一启动和大世界确认流程，保留命令行入口。 |
| 体力副本 | 读取活跃度与已用波片。活跃度未达 100 且已用不足 180 时，按配置刷培养、无音区、凝素或模拟。 | 先确认读数可靠。翻页仍读不到，保留“未知”，重读后再决定是否刷，不把缺失当成零。 |
| 日常奖励 | 开启版本赠礼时，活动与邮件会提前到刷本前。刷本后领日常、电台，按设置检查乐园、合成声骸、刷 4C 或用箱子补分。 | 把可选赠礼和邮件移到体力之后，邮件只领一次。补分后才复领日常，电台打不开单独记录。 |

### 乐园用一套判断

共享逻辑只输出下一步动作，两种执行器各自负责截图和点击。依次处理周进度、入场、选祝福、局内选择、结算。保留优先跳过和金色优先的选取规则。两边都以画面变化或积分变化判断有无进展。

独立入口在结算识别失败时也可能返回“已完成”。建议退出后复查周进度，确认达到 6000/6000 再记周常成功。孤立的 6000 只作复核线索。累计 4200/6000 时记录进度，次日续做。

Claude 记录的 4.0 队伍识别与致命错误传递已有对应代码。仍需真机验证三人队伍切换。培养、乐园内部捕获异常后即使回到大世界，也要上报失败的那一项。

源码定位　[garden_pilot/ww/bridge.py L370](../garden_pilot/ww/bridge.py#L370)、[garden_pilot/ww/engine/src/task/DailyTask.py L97](../garden_pilot/ww/engine/src/task/DailyTask.py#L97)、[garden_pilot/ww/runner.py L501](../garden_pilot/ww/runner.py#L501)、[garden_pilot/ww/engine/src/task/GardenTask.py L41](../garden_pilot/ww/engine/src/task/GardenTask.py#L41)、[garden_pilot/ww/garden_logic.py L69](../garden_pilot/ww/garden_logic.py#L69)

## 03　异环　分清体力、活力与每周奖励

异环有 15 个注册任务。当前配置从周一开始巡礼，接着刷界域。巡礼和界域消耗体力，运通全城和周日排球使用都市活力。两种资源要分别读数、分别判断余量。

### 一次登录，按依赖顺序执行

| 任务 | 当前流程 | 统一后的判断 |
| --- | --- | --- |
| 登录与异象 | 启动器处理更新、登录和月卡。确认大世界后，巡礼按剩余次数与体力安排，再跑界域或追猎，两者互斥。 | 巡礼是有开始日的体力目标。已领完则略过，体力不足留到后续每日复查。 |
| 固定日常 | 一咖舍收累计收益。每日领取依次处理邮件、活跃度、环期奖励，最后返回大世界。 | 保留固定步骤。逐项记录无可领、已领取或未确认，避免子步骤失败被外层忽略。 |
| 可选附加 | 按配置执行赠礼、影院、商店、运通全城。赠礼按已启用档案匹配头像和礼物格，派遣按订单上限执行。 | 无档案与档案未匹配分开。派遣失败单报，不能据此推断活力余额。 |
| 两种排球 | 周赛走都市闲趣、周常联赛、选人和自动追球。清活力走新秀赛事。 | 共享赛前导航和追球。周赛看冠军或激励金满额。测试模式和计时结束不写周常成功。 |

### 独立任务保持独立

钓鱼保留钓点准备、抛竿、收鱼和出售。轨外之境保留路线、站序、预设队伍核对和领奖。渔获大作战依赖可交互的活动 NPC，现有实现只刷等级。缺少可靠路线时不自动加入无人值守计划。角色中心继续负责角色策略管理。

当前领取引擎会汇总子项布尔值，但调用方未直接使用这个返回值。建议把每项结果传出，沿用现有巡礼领奖和运通派单的明确完成信号。

源码定位　[garden_pilot/nte/tasks/routine.py L41](../garden_pilot/nte/tasks/routine.py#L41)、[garden_pilot/nte/settings.py L311](../garden_pilot/nte/settings.py#L311)、[garden_pilot/nte/combat_runner.py L814](../garden_pilot/nte/combat_runner.py#L814)、[garden_pilot/nte/combat_vendor/nte_combat/tasks/daily/DailyClaimTask.py L38](../garden_pilot/nte/combat_vendor/nte_combat/tasks/daily/DailyClaimTask.py#L38)、[garden_pilot/nte/tasks/gift.py L78](../garden_pilot/nte/tasks/gift.py#L78)

## 04　周日清活力　让其他游戏先跑完

建议每天先让运通全城消耗活力，周日只处理剩余量。当前引擎连续 5 批活力没下降会要求重启，外层连续重拉后等待 60 秒又会继续。若一直输，甚至可能迟迟进不了批次结束后的核验。

### 周日的执行顺序

| 触发条件 | 处理办法 |
| --- | --- |
| 运通结束或失败 | 确认已回到大世界，打开地图读第一个活力计数器。读到 0/700 直接完成。读不清就保存“待核验”，取消开局读图失败后按 700 满额开打的兜底。 |
| 仍有活力 | 后面有其他客户端时，保存本周待办，关闭异环，先跑蓝色星原和白银之城。队尾只重开异环做清活力。若异环已是最后一款，就地开赛。 |
| 队尾重新进入 | 先读新余额。例子中剩余 85 点，预计要赢 3 场。胜利按 40 点估算，失败不扣。只认实测余额为零或结算出现“都市活力不足”。 |
| 连续无进展 | 建议每 3 胜或连续 3 负就离场复读余额。两批余额未降或 10 分钟无法核验，先回大世界，最多重启一次。仍无进展就退出。两行收尾后释放运行锁。 |
| 稍后重试 | 建议依次等 15、30、60 分钟，之后每 60 分钟在空闲时复查。等待时不占锁。余额下降则清零退避次数。手动停止取消本轮自动重试。 |

### 刷新前的保护

建议周一 04:45 后不再开新局，结算和重连前都复核时间。05:00 作废旧周待办，记录未清余额，不消耗新周活力。若程序休眠错过剩余窗口，旧任务到期，不另设夜间唤醒。

12 月 14 日的旧日志中，3 次启动共出现 61 次“未能进入球员选择”。12 月 20 日运通失败，随后清活力读到 0/700。上表的批次和等待时间是首轮试验值，代价是可能多启动一次异环。

源码定位　[garden_pilot/nte/tasks/volleyball.py L128](../garden_pilot/nte/tasks/volleyball.py#L128)、[garden_pilot/nte/combat_runner.py L658](../garden_pilot/nte/combat_runner.py#L658)、[garden_pilot/nte/combat_vendor/nte_combat/tasks/VolleyballEnergyTask.py L547](../garden_pilot/nte/combat_vendor/nte_combat/tasks/VolleyballEnergyTask.py#L547)

## 05　二重螺旋　把云端进度带回主程序

每日和迷津都由独立子进程控制 Edge 云游戏，内容区固定为 1600×900。主程序通过状态文件、预览帧和停止信号协作。保留这条独立运行路径，避免在主程序里寻找游戏进程。

### 每日入口和独立迷津

| 环节 | 当前行为 | 建议的交接条件 |
| --- | --- | --- |
| 夜航手册 | 登录并确认大世界，进入 LV80，按选择跑避险或扼守。入口与战斗组合最多尝试 5 次，单次战斗有 240 秒保护。 | 保留模式核对。三轮以不同结算为准。重连先查本日进度，防止把同一结算重复计数。 |
| 三处领奖 | 打满 3 轮后领今日行程、吟游诗集、协会奖励。每段最多尝试 3 次，部分错误在循环外才检查。 | 共用一次“进入、核验、领取、返回”流程。每次都检查异常和引擎错误，回到可识别菜单后才继续下一项。 |
| 迷津 | 勾选后周一随每日检查。单独运行先入大世界。按配置轮次战斗、结算、领时之纺线和本周行迹奖励。 | 达到设置轮次只表示这次跑完。复核迷津页周进度及奖励，未满留待次日，已满不再进本。 |

### 修正两处收尾风险

迷津周检当前会扫描整帧中的大分数。建议先锁定迷津页标题与进度区域，再核对分母和本周进度。未识别时保留最后有效读数，避免把其他满额计数当作迷津完成。

子进程的周检异常可能只写日志，关闭判据和上报结果也可能不同。建议把每个阶段的结论随最终状态一并传回，主程序确认接收后再收尾。仅在成功且要求退出时关闭本次云游戏。失败或停止保留窗口。

同一次运行复用云会话。今日行程已领而协会失败时，重试先查协会。进程退出码、最后阶段和领奖证据互相矛盾时，结论为待核验。

源码定位　[garden_pilot/dna/engine_main.py L270](../garden_pilot/dna/engine_main.py#L270)、[garden_pilot/dna/engine_main.py L397](../garden_pilot/dna/engine_main.py#L397)、[garden_pilot/dna/engine_runner.py L335](../garden_pilot/dna/engine_runner.py#L335)、[garden_pilot/dna/engine/mijin.py L267](../garden_pilot/dna/engine/mijin.py#L267)、[garden_pilot/dna/ui/run.py L302](../garden_pilot/dna/ui/run.py#L302)

## 06　蓝色星原　让委托和家园各有结果

当前计划把委托放在第一位，家园每日、每日收菜和一键家园订单各有独立任务。保留这个顺序。优化重点是让手动与计划入口行为一致，并把任务失败从引擎准确传到报告。

### 从启动到交付订单

| 环节 | 当前行为 | 建议 |
| --- | --- | --- |
| 启动与就绪 | 直接启动游戏本体。已有窗口也检查更新和“开始旅程”。逐帧截图，长时间认不出主界面时用备用截图复查。 | 复用通用启动器的等待、停止、更新超时和日志。保留本游戏的标题页与主界面识别。 |
| 委托每日 | 基础材料、首领、武备或活动委托。普通委托按体力与单次成本循环。活动结算若体力迟迟未扣会中止。 | 战斗前后保存体力、关卡和收取证据。拒领奖或余额不明时不再点一次。回到安全页后可继续家园。 |
| 家园与收菜 | 家园收产出，按配置买种、添种和处理闪亮奇珍。每日收菜分别处理邮件、商店、活跃度和月卡。 | 买种只使用已勾选品种，不删除已读邮件。将实际领取与今天无可领分开记录。 |
| 家园订单 | 扫描可交付订单，按设置处理制作、元素石炉转换和提交，随后复查订单板。 | 打断后先比对订单和余量。未确认是否提交时冻结同一订单，其他无依赖任务可继续。 |

### 只跑家园时，不应提示委托失败

取消委托后，页面会省略主任务。计划仍展开每日入口，运行时可能报“未选择委托类型”。建议在生成清单时区分主动关闭和配置损坏。前者只列家园，后者明确提示需要修复哪项配置。

保留现有家园设置与自动制作，不新增家园终端。引擎目前还会搜索两句失败日志，建议优先读任务状态，日志只作诊断。

源码定位　[garden_pilot/ap/launcher.py L267](../garden_pilot/ap/launcher.py#L267)、[garden_pilot/ap/runtime.py L68](../garden_pilot/ap/runtime.py#L68)、[garden_pilot/ap/ui/daily.py L456](../garden_pilot/ap/ui/daily.py#L456)、[garden_pilot/ap/vendor/ap_engine/tasks/onetime/commission_daily_task.py L552](../garden_pilot/ap/vendor/ap_engine/tasks/onetime/commission_daily_task.py#L552)、[garden_pilot/ap/vendor/ap_engine/home/orders/board.py L48](../garden_pilot/ap/vendor/ap_engine/home/orders/board.py#L48)

## 07　白银之城　分开识别不足、读错和未选

官方启动器拉起客户端，待窗口稳定后通过标题页进入。先跑历练，再按勾选执行地产、邮件、漫游或足迹、侦探行令。周一追加咖啡工坊。

### 历练的关键判断

| 现场状态 | 建议动作 | 如何记录 |
| --- | --- | --- |
| 主动选择不刷 | 仅运行已选附加项。选了分类却缺有效副本时提示。 | 不刷记“未启用”，缺副本记“配置不完整”。 |
| 精力读数可信 | 按实时余额选择倍率。达到 60 用双倍，30 至 59 用单倍，低于 30 停止。保留场数与预算保护。 | 每场记录入场前、结算后的精力及到账凭据。 |
| 两处读数冲突 | 复用宽区域识别和入场复读。当前容许列表与入场相差 2 点，仍异常时不入场。 | 区分余额不足与识别失败。后者待核验，不能当成“无可领”。 |
| 领奖结果不明 | 沿用引擎操作记录，核对精力变化、奖励和返回状态。只在确认安全后执行独立步骤。 | 禁止直接重领。保留本次记录供下轮核对。 |

### 领奖和咖啡工坊

地产核验普通收益，邮件核验“领取全部”，漫游核对足迹档位，行令核对行录。共用返回逻辑，复读画面后再补按 Esc。

咖啡工坊复用地图导航、柜台对正、选料、布粉和打发。每笔核对扣除 20 点行程与到账，确认不足 20 才结束。只保留主程序报告。

12 月 24 日 20:45 的日志把“入场前未确认精力”归为“无可领”。工作区已有读数修正，仍需用实机确认修复效果。

源码定位　[garden_pilot/sp/launcher.py L58](../garden_pilot/sp/launcher.py#L58)、[garden_pilot/sp/runtime.py L137](../garden_pilot/sp/runtime.py#L137)、[garden_pilot/sp/vendor/sp_engine/daily_flow/modules/daily_training.py L107](../garden_pilot/sp/vendor/sp_engine/daily_flow/modules/daily_training.py#L107)、[garden_pilot/sp/vendor/sp_engine/daily_flow/modules/training_run.py L355](../garden_pilot/sp/vendor/sp_engine/daily_flow/modules/training_run.py#L355)、[garden_pilot/sp/vendor/sp_engine/daily_flow/modules/coffee_reward.py L96](../garden_pilot/sp/vendor/sp_engine/daily_flow/modules/coffee_reward.py#L96)

## 08　同类功能怎样共用一套实现

现有模块注册表已经能描述游戏、执行器和任务。建议在这些接口上逐步合并重复逻辑。共享层只依赖模块声明，不按五个游戏名分支。新增游戏沿用同一套流程。

| 共用能力 | 优先复用和改造 | 留给游戏模块 |
| --- | --- | --- |
| 任务清单 | 扩展 build_plan_groups。页面、快捷键、托盘、定时、立即运行和命令行从同一份配置生成有序步骤。 | 目标选择、固定步骤、附加顺序和已启用的周常。 |
| 启动和退出 | 以 StepExecutor 统一等待、取消、超时和窗口交接。已有窗口也必须报告已就绪、更新中或被阻塞。 | 鸣潮与白银走各自启动器，异环处理更新，蓝色星原直启，云端单独管理。 |
| 引擎托管 | 蓝色星原和白银已共用 vendor_engine。先合并异环内部三条执行路径的停止、异常、日志与清理，再对接同一宿主。 | 异环模型预热、素材树和自动激活。鸣潮保留专用引擎，云端保留子进程。 |
| 菜单点击 | 异环与蓝色星原复用“光标落位、稳定、按下、释放、验证”。先沿用 35 毫秒稳定时间。白银菜单复用动作顺序。 | 白银保留窗口绑定、菜单时序和前台战斗。鸣潮保留有效的消息点击。云端走浏览器输入。 |
| 领奖与资源 | 借用白银的操作记录。统一执行“读前值、提交一次、复读、确认或待核验”。等待超时后先查结果。 | 各自保留体力成本、读数区域、阈值、奖励特征和确认按钮。 |
| 页面和通知 | 复用 ui_flow 组件，再统一五份步骤推进逻辑。页面、悬浮窗、报告和通知消费相同结果。 | 各自提供任务名、说明、页面选项与必要的子步骤。 |

点击方式遵循 Claude 里的实测结论。纯窗口消息在蓝色星原活动列表失效，当前异环和蓝色星原均恢复光标落位。不要把不同游戏的输入全部切成一种模式。

源码定位　[garden_pilot/modules/base.py L146](../garden_pilot/modules/base.py#L146)、[garden_pilot/orchestration/steps.py L1](../garden_pilot/orchestration/steps.py#L1)、[garden_pilot/vendor_engine.py L228](../garden_pilot/vendor_engine.py#L228)、[garden_pilot/nte/combat_runner.py L394](../garden_pilot/nte/combat_runner.py#L394)、[garden_pilot/ui_flow.py L1](../garden_pilot/ui_flow.py#L1)

## 09　失败后如何继续，报告如何写

建议把“本步是否成功”和“下一步能否操作”分别判断。任务报错后先停止本步输入，松开按键，再确认窗口和画面。只要仍有未核实的消耗，就禁止重放同一操作。

### 统一的处理规则

| 观察到的结果 | 接下来做什么 | 报告和补跑 |
| --- | --- | --- |
| 目标已满足 | 记录读数或完成标志，进入下一项。已领完与刚领取都可满足目标。 | 区分“本次领取”和“此前已完成”，两者均可去重。 |
| 主动关闭或无事可做 | 关闭的项目不入队。可靠读数证明余额不足时，按该目标的规则结束。 | 未启用不算已领。日常体力不足不能证明另一个周常已完成。 |
| 失败，已安全返回 | 模块确认已回大世界或允许的菜单，且无待核对弹窗。继续邮件、家园等独立项。 | 失败项单列，成功项保留。整组显示“部分完成”。 |
| 待核验或未返回 | 优先查账或恢复场景。无法确认窗口和页面时停止这款游戏的输入，释放会话后再切换。 | 未执行的步骤标为“受阻”。前一客户端未退出时暂停该行，云游戏独立继续。 |
| 用户停止 | 撤销定时重试，通知两行停止，不再执行返回菜单等操作。 | 单独保存停止和防重启信息，不伪造成功标记。 |

### 一条通知就能看懂的例子

白银之城部分完成。历练入场读数不一致，未消耗精力。已回到主菜单，地产、邮件和漫游完成。侦探行令今日无可领。咖啡工坊剩余 10 点行程，本周已完成。下次只复核历练。

示例为建议文案。每条结果至少携带游戏、步骤、所属周期、尝试次数、结果、依据、是否安全返回和下次动作。发送汇总时保留每项事实，不从日志句子猜测。

源码定位　[garden_pilot/orchestration/executor.py L73](../garden_pilot/orchestration/executor.py#L73)、[garden_pilot/orchestration/summary.py L130](../garden_pilot/orchestration/summary.py#L130)、[garden_app.py L999](../garden_app.py#L999)、[garden_pilot/run_reports.py L562](../garden_pilot/run_reports.py#L562)、[garden_pilot/notifications.py L1](../garden_pilot/notifications.py#L1)

## 10　周一 05:00 换周，漏做从次日补

本地时间减去 5 小时后取日期，再取该日期所在周的周一作为周标识。周一 04:59 仍属于上周日，05:00 开启新周。结果按动作所属周期保存。

### 哪些任务随每日补跑

| 任务 | 首次安排与后续检查 | 可写完成标记的依据 |
| --- | --- | --- |
| 鸣潮乐园 | 开启检查后从周一开始，未满次日再查。 | 周进度已满。仅退出结算页不能证明完成。 |
| 异环排球之星 | 勾选后从周一开始，每日复查未完成项。 | 冠军结算或激励金达到上限。测试局不参与。 |
| 二重螺旋迷津 | 勾选后从周一开始，保留云端内部执行。 | 本周进度已满且应领奖励已核实。单次轮数不替代周进度。 |
| 白银之城咖啡工坊 | 周一开始。未确认的扣款先对账，再安排下次。 | 确认剩余行程少于 20，且没有待核验的领取。 |
| 异环排球清活力 | 只在逻辑周日处理。未清完可在换周前空闲时续做。 | 可靠零余额或明确活力不足。下周从新余额开始，旧待办失效。 |

### 让所有入口读取同一份记录

从指定日起，每天补已启用且本周未完成的任务。首日未开机也能补。按游戏、任务、周期和目标去重，手动完成同样生效。

计划标记继续防重复启动。每项周常结束就保存结果、证据、下次时间和停止原因。重启只恢复有效待办，旧标记证据不足时先查进度。

注册表有 8 个周常标记，其中钓鱼、轨外之境、渔获大作战没有固定执行日，保留手动入口。异象巡礼沿用可配置开始日与剩余次数，避免再派发一份。

源码定位　[garden_pilot/weekly.py L52](../garden_pilot/weekly.py#L52)、[garden_pilot/weekly.py L84](../garden_pilot/weekly.py#L84)、[garden_pilot/weekly.py L160](../garden_pilot/weekly.py#L160)、[garden_pilot/modules/sp.py L146](../garden_pilot/modules/sp.py#L146)、[garden_pilot/nte/settings.py L168](../garden_pilot/nte/settings.py#L168)

## 11　实施顺序与回退办法

先建立可验证的结果，再接入自动补跑。否则原来被误判的任务可能反复执行。每个阶段独立启用，先比较新旧清单和结果，再让新逻辑实际操作游戏。

| 阶段 | 工作内容 | 放行条件 |
| --- | --- | --- |
| 第一阶段 | 在 Worker、鸣潮桥接和云端状态中传递逐项结果。报告先兼容旧记录。补上未启动、未执行和待核验三类信息。 | 重放运通失败但活力为零的案例。失败与完成同时保留，用户停止不算通过。 |
| 第二阶段 | 把周常到期判断集中到 weekly.py，统一计划预览和执行清单。首次仅记录新逻辑将补跑的任务，不下发动作。 | 周一至周日、周一 05:00 边界、重启和多入口去重均符合预期，再启用实际补跑。 |
| 第三阶段 | 先在异环实施队尾清活力。把等待中的任务持久化，复用现有定时检查和运行锁，给予新到点计划优先权。 | 模拟卡在选人、连败和更新。后续游戏能启动，旧周任务无法在刷新后再开赛。 |
| 第四阶段 | 提取共用的流程进度、启动线程、引擎退出和菜单点击。先让蓝色星原与白银共用页面逻辑，再迁移异环。 | 每次只替换一项能力。原有登录、导航、结算和停止测试通过，实机再验证输入。 |

### 回退时保留已经确认的结果

按功能分别关闭自动补跑、队尾续做和输入适配。回到旧入口前仍要读取已完成项，保留待核验记录和换周保护。禁止为恢复运行删除整天的记录或重放所有付费、购买和提交动作。

### 首轮跟踪的三个指标

按计划记录最后一款客户端的启动时间、每次恢复前后实际资源变化、已确认完成后又被下发的次数。第三项应为零。前两项按同一配置的运行记录比较，再调整重试阈值。

源码定位　[garden_pilot/orchestration/sequence.py L275](../garden_pilot/orchestration/sequence.py#L275)、[garden_pilot/orchestration/lanes.py L870](../garden_pilot/orchestration/lanes.py#L870)、[garden_pilot/runlock.py L1](../garden_pilot/runlock.py#L1)、[selftest.py L2057](../selftest.py#L2057)、[selftest.py L2451](../selftest.py#L2451)

## 12　验收清单与离线核对结果

本次只进行了源码审阅、历史日志核对和离线试算。下表右列是改造后的验收标准。上线前先用假时钟、模拟任务和历史画面验证，再用各游戏实际运行确认。

| 场景 | 已查到的现状 | 改造后应看到 |
| --- | --- | --- |
| 周一漏跑 | 模拟周二且本周无完成标记，乐园、周赛、迷津和工坊的现有到期判断均为否。 | 四项按开关进入周二清单。已完成三项时只补一项，整周最多一次确认完成。 |
| 同组部分失败 | 模拟邮件失败而工坊已完成，组结果为失败时，现有周常标记写入数是零。 | 工坊单独写成功。邮件失败仍能看到，次日不再进工坊。 |
| 跨周与停止 | 模拟周一 04:59，日报仍是周日，周标识已经换新。停止当前也可写计划防重标记。 | 04:59 仍归旧周，05:00 开新周。停止后两行和等待重试均停，不会自行重启。 |
| 只选附加任务 | 未选委托或历练时，当前计划仍包含主入口，两款游戏对空目标的处理不同。 | 同一配置在页面和计划中只列已选附加项。空清单不启动游戏，不显示已领。 |
| 周日故障 | 旧日志有重复进入选人失败，也有派遣失败而余额为零的实例。 | 分别验证零余额、读数缺失、持续连败、余额下降与跨周。停滞让出运行锁，余额下降允许续做。 |

### 实机验收的最短路径

鸣潮检查冷启动、三人队伍与乐园退出。异环检查自动选人、可滚动菜单和断线重连。二重螺旋在第二轮断开并复核领奖。蓝色星原在订单提交后中断。白银之城分别测试 29、30、59、60 点精力及扣款待核验。最后执行一次双行计划和一次双行停止。

技术附录见下文。未修改程序、游戏配置、计划、历史记录或 Claude 记忆。

源码定位　[selftest.py L637](../selftest.py#L637)、[selftest.py L2057](../selftest.py#L2057)、[selftest.py L2451](../selftest.py#L2451)、[docs/nte-volleyball-energy.md L30](nte-volleyball-energy.md#L30)

## 13　怎样少跑实机，也能发现流程问题

先回放失败现场，再只上机确认缺失的那一步。下面两例直接使用本机历史运行报告中的截图。回放只读文件，不发送按键，也未调用真实游戏窗口。

### 本次离线复现

| 历史画面 | 复现结果 | 下一次验证 |
| --- | --- | --- |
| 鸣潮启动页 | 12 月 24 日 06:01:38，画面仍在“分析资源补丁”。独立乐园未匹配到队伍，却把指南判为可见，最终放行。 | 先排除启动、加载和遮挡，再用指南页的多个特征复核。此帧必须拒绝操作。 |
| 鸣潮三人队伍 | 06:04:11，三个数字模板得分为 0.994、0.988、0.989。每日判断接受三格，独立乐园只接受一格或两格，靠指南判断放行。 | 复用一份队伍判断。保留“已在队伍，当前角色未知”状态，实机只补验切人和进本。 |
| 白银之城主菜单 | 20:43:28 和 20:45:00 的两张历史帧均被现有识别器判为主菜单。模拟首按无效后补按、持续无效后停止的测试已通过。 | 用一段实机转场确认按键生效与新帧到达的时序。单帧无法区分按键丢失和响应较慢。 |

### 把一次实机失败变成可重复的测试

报告当前按约 15 秒采样，短暂弹窗容易漏掉。建议在内存保留最近几秒的关键区域。只在失败、重试升级或扣款待核验时保存动作前、动作后和超时三组画面，以及时间、窗口尺寸和预期状态。遮挡账号标识，沿用日志清理策略。

下一轮先用假时钟跑调度，再回放截图与模拟输入。实机只验证窗口焦点、点击响应、延迟、实际消耗和最终到账。发布前再跑一次完整计划，确认各段能接起来。

另已通过异环排球规则、二重螺旋模块与资源、蓝色星原识别接口、白银之城精力与菜单重试等专项离线测试。未运行全量自检或实机流程。

源码定位　[garden_pilot/ww/runner.py L301](../garden_pilot/ww/runner.py#L301)、[garden_pilot/ww/runner.py L342](../garden_pilot/ww/runner.py#L342)、[garden_pilot/ww/engine/src/task/BaseWWTask.py L1079](../garden_pilot/ww/engine/src/task/BaseWWTask.py#L1079)、[garden_pilot/sp/selftest.py L372](../garden_pilot/sp/selftest.py#L372)、[garden_pilot/run_reports.py L33](../garden_pilot/run_reports.py#L33)

## 技术附录 A　31 个入口的实现位置

下表按模块的 task_specs() 逐项核对。注册表的 task_specs() 只列 30 个普通任务，还需合并 engine_specs() 中的鸣潮每日。五款游戏共 31 个入口，含一键入口与可独立执行的子任务。同名目标不应因为有两个入口而执行两次。

### 鸣潮　2 个入口

| 注册标识 | 名称 | 类型 | 建议核验内容 | 实现 |
| --- | --- | --- | --- | --- |
| [`daily`](../garden_pilot/modules/ww.py#L13) | 鸣潮每日 | 每日引擎 | 库洛启动、队伍、波片、领奖与可选项逐项回传。乐园结果另记。 | [DailyTask.py L97](../garden_pilot/ww/engine/src/task/DailyTask.py#L97) |
| [`garden`](../garden_pilot/modules/ww.py#L23) | 鸣潮-周常乐园 | 周一，另可单跑 | 复核进度后决定重开，OCR 失效退出只记待核验。 | [runner.py L501](../garden_pilot/ww/runner.py#L501) |

### 异环　15 个入口

| 注册标识 | 名称 | 类型 | 建议核验内容 | 实现 |
| --- | --- | --- | --- | --- |
| [`nte_routine`](../garden_pilot/modules/nte.py#L31) | 异环每日 | 每日入口 | 巡礼优先，界域与追猎互斥。固定咖舍和领取不因旧配置缺项而丢失。 | [routine.py L41](../garden_pilot/nte/tasks/routine.py#L41) |
| [`nte_fishing`](../garden_pilot/modules/nte.py#L42) | 异环-钓鱼 | 独立周常 | 钓点准备、钓取、出售与剩余活力分别记录，识别失败不算满额。 | [FishingTask.py L237](../garden_pilot/nte/combat_vendor/nte_combat/tasks/FishingTask.py#L237) |
| [`nte_volleyball`](../garden_pilot/modules/nte.py#L54) | 异环-排球之星 | 周一，可选 | 冠军结算或激励金达上限。测试场和到时退出不记周常完成。 | [VolleyballTask.py L281](../garden_pilot/nte/combat_vendor/nte_combat/tasks/VolleyballTask.py#L281) |
| [`nte_volleyball_energy`](../garden_pilot/modules/nte.py#L67) | 异环-排球清活力 | 周日，可选 | 同城派遣后读地图首个活力值，新秀赛事仅清本周余量。 | [VolleyballEnergyTask.py L922](../garden_pilot/nte/combat_vendor/nte_combat/tasks/VolleyballEnergyTask.py#L922) |
| [`nte_trackless`](../garden_pilot/modules/nte.py#L83) | 异环-轨外之境 | 独立周常 | 路线、站序、上下行编队和领奖都要复核，不自动挂到每日。 | [TracklessRealmTask.py L628](../garden_pilot/nte/combat_vendor/nte_combat/tasks/TracklessRealmTask.py#L628) |
| [`nte_fish_frenzy`](../garden_pilot/modules/nte.py#L95) | 异环-渔获大作战 | 独立活动 | 有 NPC 交互前提，只刷等级。未满足时明确说明阻塞原因。 | [fish_frenzy.py L20](../garden_pilot/nte/tasks/fish_frenzy.py#L20) |
| [`nte_daily`](../garden_pilot/modules/nte.py#L107) | 每日领取 | 固定领取 | 按邮件、F1 活跃度、F2 环期逐项保留结果，退出后确认大世界。 | [DailyClaimTask.py L48](../garden_pilot/nte/combat_vendor/nte_combat/tasks/daily/DailyClaimTask.py#L48) |
| [`nte_coffee`](../garden_pilot/modules/nte.py#L118) | 一咖舍 | 固定领取 | 一咖舍只领累计收益，闭店后确认离开 F5 面板。 | [coffee.py L15](../garden_pilot/nte/tasks/coffee.py#L15) |
| [`nte_store`](../garden_pilot/modules/nte.py#L129) | 商店购买 | 可选附加 | 只在配置店铺与商品范围内操作，已买和未知分开。 | [StoreTask.py L33](../garden_pilot/nte/combat_vendor/nte_combat/tasks/daily/StoreTask.py#L33) |
| [`nte_cinema`](../garden_pilot/modules/nte.py#L140) | 影院约会 | 可选附加 | 约会目标和返回状态均传出，保留无可执行次数的原因。 | [CinemaDateTask.py L47](../garden_pilot/nte/combat_vendor/nte_combat/tasks/daily/CinemaDateTask.py#L47) |
| [`nte_gift`](../garden_pilot/modules/nte.py#L151) | 羁遇赠礼 | 附加或独立 | 按启用档案与礼物格去重，已送、未找到角色、无配置分开。 | [gift.py L78](../garden_pilot/nte/tasks/gift.py#L78) |
| [`nte_city_delivery`](../garden_pilot/modules/nte.py#L162) | 运通全城 | 可选附加 | 同城派送检查订单、司机和派出结果，派遣失败不代表活力为空。 | [combat_runner.py L791](../garden_pilot/nte/combat_runner.py#L791) |
| [`nte_anomaly_domain`](../garden_pilot/modules/nte.py#L173) | 异象界域 | 体力目标 | 按类别、材料与领取次数挑战，按实读体力判断余量。 | [AnomalyTask.py L208](../garden_pilot/nte/combat_vendor/nte_combat/tasks/AnomalyTask.py#L208) |
| [`nte_pilgrimage`](../garden_pilot/modules/nte.py#L184) | 异象巡礼 | 体力目标 | 从所选开始日起，取本周剩余次数与可用体力整除 60 的较小值。 | [AnomalyPilgrimage.py L156](../garden_pilot/nte/combat_vendor/nte_combat/tasks/AnomalyPilgrimage.py#L156) |
| [`nte_hunter`](../garden_pilot/modules/nte.py#L195) | 异象追猎 | 体力目标 | 按世界首领目标进入、战斗、领奖并退出，与界域互斥。 | [AnomalyHunter.py L117](../garden_pilot/nte/combat_vendor/nte_combat/tasks/AnomalyHunter.py#L117) |

### 二重螺旋　2 个入口

| 注册标识 | 名称 | 类型 | 建议核验内容 | 实现 |
| --- | --- | --- | --- | --- |
| [`dna_daily`](../garden_pilot/modules/dna.py#L14) | 二重螺旋每日 | 云端每日 | 入口模式、三轮不同结算、今日行程以及诗集和协会分开存证。 | [engine_main.py L270](../garden_pilot/dna/engine_main.py#L270) |
| [`dna_mijin`](../garden_pilot/modules/dna.py#L28) | 二重螺旋-迷津 | 周一，可选 | 周检与独立入口复用战斗，区分轮次用完和周进度已满。 | [mijin.py L267](../garden_pilot/dna/engine/mijin.py#L267) |

### 蓝色星原　5 个入口

| 注册标识 | 名称 | 类型 | 建议核验内容 | 实现 |
| --- | --- | --- | --- | --- |
| [`ap_daily`](../garden_pilot/modules/ap.py#L24) | 蓝色星原每日 | 每日入口 | 当前只委托核心任务。与单独委托共用目标标识，避免重复。 | [runtime.py L22](../garden_pilot/ap/runtime.py#L22) |
| [`ap_home_daily`](../garden_pilot/modules/ap.py#L37) | 家园每日 | 附加或家园页 | 收产出、按配置买种添种、检查闪亮奇珍，不自动孵蛋。 | [home_daily_task.py L93](../garden_pilot/ap/vendor/ap_engine/tasks/onetime/home_daily_task.py#L93) |
| [`ap_commission_daily`](../garden_pilot/modules/ap.py#L50) | 委托每日 | 委托主任务 | 普通委托读体力与成本，活动委托核对结算前后的体力。 | [commission_daily_task.py L552](../garden_pilot/ap/vendor/ap_engine/tasks/onetime/commission_daily_task.py#L552) |
| [`ap_claim_daily`](../garden_pilot/modules/ap.py#L61) | 每日收菜 | 可选附加 | 邮件、商店、活跃度、月卡各自核验，保留不删邮件。 | [claim_daily_task.py L353](../garden_pilot/ap/vendor/ap_engine/tasks/onetime/claim_daily_task.py#L353) |
| [`ap_home_order`](../garden_pilot/modules/ap.py#L72) | 一键家园订单 | 附加或家园页 | 提交、制作、炉转换分别记账，未知订单先复查订单板。 | [home_order_task.py L46](../garden_pilot/ap/vendor/ap_engine/tasks/onetime/home_order_task.py#L46) |

### 白银之城　7 个入口

| 注册标识 | 名称 | 类型 | 建议核验内容 | 实现 |
| --- | --- | --- | --- | --- |
| [`sp_daily`](../garden_pilot/modules/sp.py#L27) | 白银之城每日 | 每日入口 | 沿用旧配置迁移，主入口只启用历练，关闭额外报告。 | [runtime.py L61](../garden_pilot/sp/runtime.py#L61) |
| [`sp_estate`](../garden_pilot/modules/sp.py#L41) | 城市地产 | 可选附加 | 地产普通收益需要核验，补按返回后只等新帧。 | [estate.py L175](../garden_pilot/sp/vendor/sp_engine/daily_flow/modules/estate.py#L175) |
| [`sp_mail`](../garden_pilot/modules/sp.py#L52) | 邮件 | 可选附加 | 领取全部只点一次，检查到账与是否已回到可操作界面。 | [mail.py L1](../garden_pilot/sp/vendor/sp_engine/daily_flow/modules/mail.py#L1) |
| [`sp_training`](../garden_pilot/modules/sp.py#L63) | 历练 | 历练主任务 | 列表、入场和结算余额交叉检查。未确认扣款时只读核对。 | [daily_training.py L61](../garden_pilot/sp/vendor/sp_engine/daily_flow/modules/daily_training.py#L61) |
| [`sp_roam`](../garden_pilot/modules/sp.py#L77) | 城中漫游/足迹 | 可选附加 | 漫游任务行与足迹礼盒分开记录，翻页前确认本页进度。 | [roam.py L1](../garden_pilot/sp/vendor/sp_engine/daily_flow/modules/roam.py#L1) |
| [`sp_detective`](../garden_pilot/modules/sp.py#L88) | 侦探行令 | 可选附加 | 纪事进入行录，完成一键收取后核对返回状态。 | [detective.py L1](../garden_pilot/sp/vendor/sp_engine/daily_flow/modules/detective.py#L1) |
| [`sp_coffee`](../garden_pilot/modules/sp.py#L99) | 白银之城-咖啡工坊 | 周一，另可单跑 | 领取每笔耗 20 空闲行程，核对消耗与获得，不足一笔则结束。 | [coffee_reward.py L96](../garden_pilot/sp/vendor/sp_engine/daily_flow/modules/coffee_reward.py#L96) |


## 技术附录 B　调度改造中容易遗漏的分支

### 同一套规则只展开一次

1. 按当前计划的启用项、一次性接管和实际开始时间筛选游戏。把配置、逻辑日、周标识、启用项和顺序做成一次运行快照。同一计划排队时若卡片变化，启动前重新生成。运行中修改留到下一轮。
2. 对每款游戏调用同一个清单生成函数。保留每日入口作为展示分组，实际动作按主任务、固定奖励、勾选附加以及符合条件的周常排列。附加项沿用设置页展示顺序，不推测历史点击先后。手动只点某个独立任务时不扩展其他日常。
3. 保留原有任务标识供旧计划读入。把 ap_daily 中的委托与 ap_commission_daily、sp_daily 中的历练与 sp_training 映射到各自相同的实际动作。离线将每对同时传给编排器时，当前会保留两个入口。此为兼容输入测试，不代表现有界面必然产生重复卡片。
4. 每日中内嵌的乐园、迷津由原引擎执行，并向外报告子结果。外层收到进度后不再额外开一个任务。异环一咖舍和每日领取保留固定顺序。禁止把自动补跑扩展到全部带 weekly 标志的项目。
5. [定时和立即执行](../garden_app.py#L3838)可进入双行路径。[命令行自动模式](../garden_pilot/orchestration/sequence.py#L400)直接进入单序列。保留启动方式，统一到期和去重逻辑，同时测试停止、退出、一次性接管与异常收尾。现有计划超时字段有界面和持久化逻辑，本次未见其驱动内部运行截止判断，不能指望它解决排球长期占用。

### 失败和恢复的最小记录

| 记录 | 建议内容 | 约束 |
| --- | --- | --- |
| 周期与身份 | 游戏、任务、目标、逻辑日或逻辑周、运行编号、来源 | 计划编号只用于追踪，不参与跨计划周常去重。游戏切换账号后不得沿用不同角色的资源进度。 |
| 动作前 | 期望页面、经确认的目标、资源前值、动作编号、停止状态 | 买种、派遣、赠礼、消耗精力、提交订单前先可靠保存“待确认”。失败时不执行扣减动作。 |
| 动作后 | 新帧编号、完成依据、资源后值、返回页面、异常类型 | 没有新帧不能确认成功。重启看到未结操作时，优先对账，禁止盲目重复点击。 |
| 调度决定 | 继续、跳过依赖项、等候、结束，另存下次准许时间、最晚时间 | 每次重进都复核开关、周期、用户停止与窗口归属。取消或换周后不得继续旧操作。 |
| 展示结果 | 本次完成、此前已完成、无可做、失败、待核验、受阻、已停止 | 计划整体保留现有成功、失败、停止供兼容。有失败或未确认项不写整组成功，界面可以显示部分完成。 |

建议让任务上报结构化结果，再由 [汇总函数](../garden_pilot/orchestration/summary.py#L130)生成报告和通知。旧版仅有整组结论的历史记录保持原样。使用单一写入者串行保存两行结果，先写临时文件再原子替换，避免最后退出的一行覆盖另一行。云端使用运行编号与递增序号校验状态，最终结果写出后禁止较早的进度帧覆盖。

### 工程中可直接复用的实现

- **安全返回**　以[异环大世界二次确认](../garden_pilot/nte/base.py#L467)和[白银之城返回测试](../garden_pilot/sp/selftest.py#L372)为参考。模块只承诺可执行下一步的页面集合。窗口丢失、黑帧、支付弹窗、仍在战斗或识别结果矛盾时停止输入。仅在允许的转场中有限次补按返回。
- **输入防拖拽**　对比[异环](../garden_pilot/nte/combat_vendor/nte_combat/interaction/NTEInteraction.py#L135)、[蓝色星原](../garden_pilot/ap/vendor/ap_engine/interaction/game_interaction.py#L190)和[白银之城](../garden_pilot/sp/vendor/sp_engine/estate_live.py#L347)。把坐标换算、移动稳定、按下释放和实际响应检查抽成一个动作。不同游戏用参数决定是否移动光标、是否需要前台。停止和异常路径都释放按键，避免强制全局焦点切换。
- **任务执行**　优先提取[已有无头引擎宿主](../garden_pilot/vendor_engine.py#L228)的窗口就绪、停止、超时、异常和清理。先在异环保留独立的模型、资源与交互钩子，逐条替换通用任务、体力、日常领取中的重复代码。多次任务仍可重建引擎实例，共用游戏窗口不代表能安全共用引擎内部状态。
- **页面状态**　将[鸣潮](../garden_pilot/ww/daily_page.py#L626)、[异环](../garden_pilot/nte/ui/daily.py#L765)、[二重螺旋](../garden_pilot/dna/ui/run.py#L360)、[蓝色星原](../garden_pilot/ap/ui/daily.py#L504)、[白银之城](../garden_pilot/sp/ui/daily.py#L546)五处步骤推进整合。事件按步骤编号更新。收到迟到的上一轮事件就丢弃，不能把后面尚未开始的项目都标成完成。
- **周日长任务**　保持[新秀赛事的现有导航和比赛](../garden_pilot/nte/combat_vendor/nte_combat/tasks/VolleyballEnergyTask.py#L826)，在结算、返回和重启三处分段。批次计数必须跨客户端重启保存。只把确认余额下降视为目标进展，反复识别同一画面、重拉成功和写日志都不重置超时。

### 具体的一周

| 时间 | 场景 | 建议行为 |
| --- | --- | --- |
| 周一 06:00 | 鸣潮乐园失败，二重螺旋迷津已满，咖啡工坊成功但邮件失败 | 保留迷津与工坊成功。乐园待补。邮件单独报失败。 |
| 周二 06:00 | 其余周常都完成 | 每日照跑，周常只检查乐园。乐园仍失败则周三继续。 |
| 周日 06:00 | 运通结束，剩 85 活力 | 确认余额后先交接给后续客户端。队尾重新读取，若仍为 85，预计赢 3 场。读到 0 即结束。 |
| 周日 06:00 | 运通页面失败，无法确认已回大世界 | 不直接按 M。恢复失败就释放会话，把清活力留给队尾独立重入。 |
| 周日稍晚 | 选人页面反复失败，或连续多场输球 | 导航失败按未到达目标页计时，比赛失败按批次复核。存在正常进展时继续。停滞时只保留一份可恢复待办。 |
| 周一 04:45 至 04:59 | 旧周还有活力 | 建议停止开新局，只对已触发结算做只读核对。若游戏自动结算可能跨界，应按实测最长耗时提前停止开赛。 |
| 周一 05:00 | 旧周仍有待办、恢复回调或迟到的结算 | 撤销旧任务，旧结果只能归旧周。新周正常派遣，清活力等到新周周日。 |
| 任意时刻 | 用户关闭该功能、手动停止，或另一计划抢先运行 | 关闭功能时取消待办。手动停止不自动重启本次重试。其他计划占用时继续排队，空闲再复查时限。 |

等待期间不阻塞新计划，也不把运行中任务强制关掉。队尾工作就绪时若有已到点的独立计划，先结束并汇总主计划，再单独取锁执行延后项。若当晚没有可用时间，记录“本周未清完”。不承诺跨刷新还能补掉旧额度。

## 技术附录 C　离线验证记录与复现

### 已执行的专项检查

| 项目 | 方法与样本 | 实测结论 | 仍需实机 |
| --- | --- | --- | --- |
| 编排 | 读取本机启用计划，用 2026 年 12 月 21 至 27 日每天 06:00 模拟。周标记读写使用替身。 | 周一展开排球之星与咖啡工坊，周二至周六不带这两项，周日加清活力。周一的内嵌乐园与迷津单独检查星期，不在普通任务列表。把周常完成查询模拟为真，展开流程仍按星期选择。 | 睡眠唤醒后在真实桌面是否就绪，双行退出能否正确衔接。 |
| 鸣潮 | 两份 12 月 24 日报告的 49 与 8 张 1920×1080 顺序帧，排除重复 final 图片。用项目匹配器回放。 | 首份有 14 帧同时命中三个数字。对照两段队伍判定逻辑，独立入口未接受三格。人工核对启动页和大世界各一帧，确认启动页误放行。 | 真实新帧到达、F2 反应、角色切换是否成功。不能用离线结果推断整轮一定失败。 |
| 异环 | [排球规则测试](../garden_pilot/nte/selftest.py#L1262) | 通过。覆盖目标场次、文本解析、模拟选中圈与导航调用关系。 | 新秀与周赛入口变化、球场选人、追球及实际扣减。 |
| 二重螺旋 | [模块与素材测试](../garden_pilot/dna/selftest.py#L18) | 通过。覆盖内容区、会话归属、任务登记、关键资源与执行入口。 | 云端重连、实际三轮结算与奖励。 |
| 蓝色星原 | [识别接口兼容测试](../garden_pilot/ap/selftest.py#L416) | 通过。以模板构造画面，复核查找区域参数与共享识别接口。 | 鼠标落位是否误拖动、委托和订单实际提交。 |
| 白银之城 | [精力读数](../garden_pilot/sp/selftest.py#L712)和[菜单返回](../garden_pilot/sp/selftest.py#L372) | 两项通过。额外用 read_pc 对报告中第 5、11 张故障帧复核，两张均返回 reward_menu。 | 需核实 Esc 发送到正确窗口、返回时延、真实精力和工坊到账。 |

### 可直接重放的鸣潮样例

下面的 PowerShell 命令在仓库根目录执行。它使用项目现有虚拟环境，把历史单帧提供给独立乐园判断函数，输入设备留空。原始样本保存在本机日志目录，日志清理后需要重新采样。不要把含有玩家标识的原图放进版本库。

```powershell
@'
from pathlib import Path
from types import SimpleNamespace
import cv2
import numpy as np
from garden_pilot.modules import REGISTRY
from garden_pilot.ww.runner import GardenRunner

templates = REGISTRY.get("wuthering").load_templates(Path("assets/templates"), (1920, 1080))
sample = Path("logs/reports/20261224-060005-7975d3-run/frames")
for file, expected in [("frame_003_060138.jpg", False), ("frame_013_060411.jpg", True)]:
    path = sample / file
    if not path.is_file():
        print(file, "缺少留样，未验证")
        continue
    frame = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert frame is not None and frame.shape[:2] == (1080, 1920)
    capture = SimpleNamespace(grab=lambda: frame, last_black_frame=False)
    runner = GardenRunner(templates, capture, None)
    actual = runner.detect_world()
    print(file, "期望", expected, "实测", actual, "队伍", runner.in_team(),
          "指南", runner.book_visible(), "通过" if actual == expected else "需修复")
'@ | & ..\.venv\Scripts\python.exe -B -
```

当前第一帧的预期为 False，实际为 True。第二帧预期和实际均为 True，但队伍判断为 False，指南判断为 True。修复时两帧都要验，不能只提高单个匹配阈值。应加入独立的指南锚点、启动和加载负样本、连续新帧确认。额外保留一个真实指南页正样本，以免误伤已打开指南时的接管。

### 故障复盘与规则出处

- 12 月 14 日，旧版自动日志在 08:01、10:16、10:31 记录三次开始清活力，合计 61 行“未能进入球员选择”。该记录用于验证重试风险，不推断现版本的单次耗时。
- 12 月 20 日，自动日志 08:18:17 记录运通全城失败，08:19:43 记录清活力已清空。历史总表把这组任务记成失败。完成和失败有各自的证据。
- 12 月 24 日，鸣潮 06:13:20 的引擎报错与运行时成功记录相冲突。当前桥接已检查致命异常。蓝色星原 06:24:01 的区域参数异常已有针对性离线测试。白银之城 06:24:04 无窗口的旧问题已有启动路径。这三项都需区分旧日志与当前代码。
- Claude 本机记忆主要参考 daily-stamina-first-rule.md、full-automation-principle.md、ww-module-notes.md、nte-module-notes.md、dna-module-notes.md、ap-sp-modules.md、schedule-plans-and-runtime.md 与 capture-input-ocr.md。与旧记忆不一致处按现有源码描述。新规则以本次确认的安全返回、次日补跑、周日收尾和周一 05:00 换周为准。
- [仓库开发约定](../AGENTS.md)、[鸣潮](ww-module.md)、[异环](nte-module.md)、[排球清活力](nte-volleyball-energy.md)、[二重螺旋](dna-module.md)、[蓝色星原](ap-module.md)和[白银之城](sp-module.md)可供追溯。原排球文档要求持续恢复。这里提出的队尾续做、每批场次、暂停时长和刷新前保护时间均为待实测方案。
