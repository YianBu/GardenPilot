"""Resolve project setting types without importing the UI."""


def resolve_config_type(spec, default=None):
    if isinstance(spec, str):
        return spec
    if isinstance(spec, dict):
        if spec.get("type"):
            return spec["type"]
        if "options" in spec:
            return "drop_down"
    return {bool: "bool", int: "int", float: "float", list: "list"}.get(type(default), "str")
