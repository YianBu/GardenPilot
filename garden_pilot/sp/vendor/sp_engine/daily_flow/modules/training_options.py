"""一键日常和独立历练共用 OK 原生的分类与副本联动下拉框。"""
from sp_engine.daily_flow.modules.training_catalog import GROUPS
from sp_engine.daily_flow.modules.training_targets import EXERCISE, OFF, TARGET

DEFAULT_GROUP = '日常筹备'
CHOOSE = '请选择副本'


def configure(task, *, daily=False):
    groups = [OFF, *GROUPS] if daily else list(GROUPS)
    task.default_config[TARGET] = OFF if daily else DEFAULT_GROUP
    task.config_type[TARGET] = {
        'type': 'drop_down',
        'options': groups,
        'sub_configs': {group: [group] for group in GROUPS},
    }
    for group, choices in GROUPS.items():
        task.default_config[group] = EXERCISE if not daily and group == DEFAULT_GROUP else CHOOSE
        task.config_type[group] = {'type': 'drop_down', 'options': [CHOOSE, *choices]}
    if hasattr(task, 'config_description'):
        task.config_description[TARGET] = '先选分类，再在下方确认副本。旧版目标需重新选择。'
        task.config_description['重案回顾'] = '该类需编队，暂无完整战斗和结算素材，本版不自动开战。'


def selected(config, *, daily=False):
    """只读取当前组。未配置分类的独立回放沿用原默认，显式错误值不回退。"""
    if TARGET not in config:
        return OFF if daily else EXERCISE
    group = config[TARGET]
    if daily and group == OFF:
        return OFF
    if not isinstance(group, str) or group not in GROUPS:
        return None
    value = config.get(group)
    return value if isinstance(value, str) and value in GROUPS[group] else None
