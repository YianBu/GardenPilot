"""Send window messages only while the selected game is in front."""
from .genshin import GenshinInteraction


class ForegroundPostMessageInteraction(GenshinInteraction):
    check_clickable = True

    def clickable(self):
        return super().should_capture() and (not self.check_clickable or self.hwnd_window.is_foreground())

    def _valid_target(self, target, *, ready=True):
        valid = super()._valid_target(target, ready=ready)
        return valid and (not ready or not self.check_clickable or self.hwnd_window.is_foreground())

    def should_capture(self):
        return self.clickable()

    def on_run(self):
        self.hwnd_window.bring_to_front()
