"""Shared child-session protocol state under the project directory.

Upstream stores the agent port/token under LOCALAPPDATA. In a real Windows
child session on this machine that profile path can deny writes even for an
elevated process, while the project directory remains writable. Both the host
and the agent wrapper install this same locator so they exchange port/token
without relying on the user profile ACL.
"""

from __future__ import annotations

import os

DIR_NAME = ".child_session_state"
ENV_NAME = "OK_SP_CHILD_STATE_DIR"


def state_dir(project_dir: str) -> str:
    override = (os.environ.get(ENV_NAME) or "").strip()
    if override:
        directory = os.path.abspath(override)
    else:
        directory = os.path.join(os.path.abspath(project_dir), DIR_NAME)
    os.makedirs(directory, exist_ok=True)
    return directory


def configure(project_dir: str) -> str:
    """Point both host and agent protocol helpers at the same writable directory."""
    from gpcore.child_session import protocol
    directory = state_dir(project_dir)
    protocol.state_dir = lambda: directory
    return directory
