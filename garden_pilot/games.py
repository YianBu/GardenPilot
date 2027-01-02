"""Game module registry.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GameProfile:
    """Everything the launcher needs to find and drive one game client."""

    key: str
    name: str
    subtitle: str
    exe_names: tuple[str, ...]
    title_hints: tuple[str, ...]
    window_classes: tuple[str, ...] = ("UnrealWindow",)
    screen: tuple[int, int] = (1920, 1080)
    foreground_default: bool = False
    template_prefix: str = ""
    # 关闭游戏会话时一并结束的启动器进程：先按进程名 + 可执行文件路径关键字匹配，
    # 避免误杀同名的其它程序（例如通用的 launcher.exe）。
    launcher_exe_names: tuple[str, ...] = ()
    launcher_path_markers: tuple[str, ...] = ()
    # 侧栏圆点、收获印章等使用的信号色；留空时使用主题交互色。
    signal_color: str = ""
    library_summary: tuple[str, str] = ("", "")  # 日常、周常的短说明

    def matches(self, exe: str, title: str, class_name: str) -> int:
        """Score a top-level window; higher is a better candidate."""
        score = 0
        exe = (exe or "").lower()
        if exe in self.exe_names:
            score += 100
        lowered = (title or "").lower()
        if lowered and any(hint in lowered for hint in self.title_hints):
            score += 50
        if class_name and class_name in self.window_classes:
            score += 30
        return score


WW = GameProfile(
    key="wuthering",
    name="鸣潮",
    library_summary=("培养目标、凝素领域、铸境研炼、模拟领域等", "乐园"),
    subtitle="日常任务自动完成登录、月卡、体力副本与日常领奖；周常任务为周常乐园。",
    exe_names=("client-win64-shipping.exe",),
    title_hints=("鸣潮", "wuthering waves", "鳴潮"),
    foreground_default=False,
    template_prefix="",
    launcher_exe_names=("launcher.exe", "launcher_main.exe", "launcher_updater.exe"),
    launcher_path_markers=("wuthering waves",),
    signal_color="#1D4ED8",
)


NTE = GameProfile(
    key="nte",
    name="异环",
    library_summary=("异象巡礼、异象界域、异象追猎、羁遇赠礼等", "排球之星、排球清活力"),
    subtitle="日常任务按所选目标与附加任务执行；周常任务包括排球、钓鱼与渔获大作战。",
    exe_names=("htgame.exe",),
    title_hints=("异环", "neverness", "nte"),
    foreground_default=False,
    template_prefix="nte_",
    launcher_exe_names=(
        "ntelauncher.exe",
        "ntegame.exe",
        "nteglobalgame.exe",
        "ntetwgame.exe",
        "ntebrowser.exe",
    ),
    launcher_path_markers=("neverness to everness", "ntelauncher"),
    signal_color="#17B0BE",
)


DNA = GameProfile(
    key="dna",
    name="二重螺旋",
    library_summary=("夜航手册", "迷津"),
    subtitle="日常任务自动启动云游戏并完成夜航手册与每日领奖；周常任务为迷津。",
    exe_names=("em-win64-shipping.exe",),
    title_hints=("二重螺旋", "duet night abyss"),
    window_classes=("UnrealWindow",),
    screen=(1600, 900),
    foreground_default=False,
    template_prefix="dna_",
    signal_color="#D99A2B",
)


AP = GameProfile(
    key="ap",
    name="蓝色星原",
    library_summary=("往厄残影、委托每日、家园、危机讨伐等", "往厄残影、危机讨伐"),
    subtitle="每日任务可从每周开始日起优先执行往厄残影，并按勾选执行委托、家园、收菜、制作出售与危机讨伐；周常任务页配置往厄残影与危机讨伐。",
    exe_names=("azurpromilia.exe", "azurpromiliajp.exe"),
    title_hints=("蓝色星原", "azur promilia", "azurpromilia"),
    window_classes=("UnityWndClass",),
    screen=(1920, 1080),
    foreground_default=False,
    template_prefix="ap_",
    launcher_exe_names=("launcher.exe",),
    launcher_path_markers=("azurpromilia", "蓝色星原"),
    signal_color="#4A7BC8",
)


SP = GameProfile(
    key="sp",
    name="白银之城",
    library_summary=("日常筹备、潜质探索、行装整顿、手法积累等", "咖啡工坊、旅馆"),
    subtitle="日常任务按配置执行重案回顾、历练与附加任务；周常任务包括咖啡工坊与旅馆。",
    exe_names=("silverpalaceclient-win64-shipping.exe",),
    title_hints=("白银之城", "silver palace", "silverpalace"),
    window_classes=("UnrealWindow",),
    screen=(1920, 1080),
    foreground_default=False,
    template_prefix="sp_",
    launcher_exe_names=(
        "launcher.exe",
        "silverpalacelaunchercn.exe",
        "silverpalacemonitorcn.exe",
        "epicwebhelper.exe",
        "update.exe",
    ),
    launcher_path_markers=("silverpalace", "silver palace", "白银之城"),
    signal_color="#DE6658",
)


# Add a profile here and a matching module in garden_pilot/modules/ when
# integrating another game.
GAMES: tuple[GameProfile, ...] = (WW, NTE, DNA, AP, SP)


def get_game(key: str) -> GameProfile:
    for game in GAMES:
        if game.key == key:
            return game
    raise KeyError(f"unknown game: {key}")


def default_game() -> GameProfile:
    return GAMES[0]


def game_names() -> str:
    return "、".join(game.name for game in GAMES)
