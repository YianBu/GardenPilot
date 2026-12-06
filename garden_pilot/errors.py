"""Shared exceptions for GardenPilot automation tasks."""

from __future__ import annotations


class StopRequested(Exception):
    """Raised when the user stops the current task from the UI."""
