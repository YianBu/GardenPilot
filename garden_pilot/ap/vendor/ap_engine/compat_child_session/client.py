"""Stubbed child-session client; never connects to an agent."""

from __future__ import annotations


class AgentError(RuntimeError):
    pass


class AgentClient:
    def __init__(self, project_dir=None, *_args, **_kwargs) -> None:
        self.project_dir = project_dir

    def call(self, *_args, **_kwargs):
        raise AgentError("GardenPilot 未启用 Windows 子会话")

    def request(self, *_args, **_kwargs):
        raise AgentError("GardenPilot 未启用 Windows 子会话")

    def close(self) -> None:
        return None
