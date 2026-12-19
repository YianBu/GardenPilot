"""Headless stand-ins for the icon constants used by the ported tasks.

The original tasks only use these values as decoration in the task list UI;
GardenPilot renders its own cards, so every attribute resolves to ``None``.
"""


class _Icon:
    def __getattr__(self, name: str):
        return None


FluentIcon = _Icon()
