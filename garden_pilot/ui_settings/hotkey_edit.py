"""设置 · 快捷键录制输入框。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLineEdit


def _qt_modifier_names(modifiers) -> list[str]:
    parts = []
    if modifiers & Qt.ControlModifier:
        parts.append("Ctrl")
    if modifiers & Qt.AltModifier:
        parts.append("Alt")
    if modifiers & Qt.ShiftModifier:
        parts.append("Shift")
    if modifiers & Qt.MetaModifier:
        parts.append("Win")
    return parts


_QT_KEY_NAMES = {
    Qt.Key_Space: "Space",
    Qt.Key_Tab: "Tab",
    Qt.Key_Escape: "Esc",
    Qt.Key_Insert: "Insert",
    Qt.Key_Delete: "Delete",
    Qt.Key_Home: "Home",
    Qt.Key_End: "End",
    Qt.Key_PageUp: "PageUp",
    Qt.Key_PageDown: "PageDown",
    Qt.Key_Up: "Up",
    Qt.Key_Down: "Down",
    Qt.Key_Left: "Left",
    Qt.Key_Right: "Right",
    Qt.Key_Pause: "Pause",
    Qt.Key_Print: "Print",
    Qt.Key_ScrollLock: "ScrollLock",
    Qt.Key_NumLock: "NumLock",
    Qt.Key_CapsLock: "CapsLock",
    Qt.Key_Backspace: "Backspace",
    Qt.Key_Return: "Enter",
    Qt.Key_Enter: "Enter",
}


def _qt_key_name(key: int) -> str | None:
    if Qt.Key_F1 <= key <= Qt.Key_F24:
        return f"F{key - Qt.Key_F1 + 1}"
    if Qt.Key_A <= key <= Qt.Key_Z:
        return chr(key)
    if Qt.Key_0 <= key <= Qt.Key_9:
        return chr(key)
    return _QT_KEY_NAMES.get(key)


class HotkeyEdit(QLineEdit):
    """Read-only field that records a key combination while focused."""

    recording_started = Signal()
    recording_finished = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumWidth(190)
        self.setPlaceholderText("点击后按下组合键")
        self._hotkey = ""

    def set_hotkey(self, text: str) -> None:
        self._hotkey = text or ""
        self.setText(self._hotkey)

    def hotkey(self) -> str:
        return self._hotkey

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().focusInEvent(event)
        self.recording_started.emit()
        self.selectAll()

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().focusOutEvent(event)
        self.setText(self._hotkey)
        self.recording_finished.emit()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        key = event.key()
        modifiers = event.modifiers()
        if key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta):
            parts = _qt_modifier_names(modifiers)
            if parts:
                self.setText("+".join(parts) + "+…")
            return
        token = _qt_key_name(key)
        if token is None:
            return
        parts = [*_qt_modifier_names(modifiers), token]
        self._hotkey = "+".join(parts)
        self.setText(self._hotkey)
        self.selectAll()
        event.accept()
