"""Game library actions for the installed Windows release."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog

from . import game_packs
from .background_task import BackgroundTask
from .games import get_game


class GamePackWindowMixin:
    def _manage_game_pack(self, key: str, action: str = "manage") -> None:
        if not game_packs.managed():
            return
        if reason := self._update_block_reason():
            QMessageBox.information(self, "游戏包", f"{reason}。请在空闲时管理游戏包。")
            return
        title = get_game(key).name
        status = game_packs.state(key)
        if action == "manage":
            box = QMessageBox(self)
            box.setWindowTitle(f"{title}游戏包")
            box.setText(f"管理{title}游戏包")
            label = "重新下载安装" if status == "installed" else "下载安装"
            actions = {
                box.addButton(label, QMessageBox.AcceptRole): "install",
                box.addButton("从文件安装", QMessageBox.ActionRole): "local",
            }
            if status != "absent":
                actions[box.addButton("卸载", QMessageBox.DestructiveRole)] = "uninstall"
            box.addButton("取消", QMessageBox.RejectRole)
            box.exec()
            action = actions.get(box.clickedButton(), "")

        if action == "install":
            def work(log):
                last = [-1]

                def progress(done, total):
                    percent = min(100, done * 100 // total)
                    if percent // 5 != last[0]:
                        last[0] = percent // 5
                        log(f"正在下载{title}游戏包… {percent}%")

                game_packs.install_release(key, progress)
        elif action == "local":
            file, _ = QFileDialog.getOpenFileName(self, "选择可信来源的游戏包", "", "游戏包 (*.zip)")
            if not file:
                return

            def work(_log):
                game_packs.install(key, Path(file))
        elif action == "uninstall" and status != "absent":
            if QMessageBox.question(
                self, "卸载游戏包", f"卸载{title}的运行文件？游戏设置、计划和运行报告会保留。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            ) != QMessageBox.Yes:
                return

            def work(_log):
                game_packs.uninstall(key)
        else:
            return

        if reason := self._update_block_reason():
            QMessageBox.information(self, "游戏包", f"{reason}。请在空闲时管理游戏包。")
            return
        self._game_pack_busy = True
        progress_dialog = QProgressDialog(f"正在处理{title}游戏包…", "", 0, 0, self)
        progress_dialog.setWindowTitle("游戏包")
        progress_dialog.setWindowModality(Qt.ApplicationModal)
        progress_dialog.setCancelButton(None)
        progress_dialog.show()

        def close_dialog():
            progress_dialog.close()
            progress_dialog.deleteLater()
            self._game_pack_busy = False

        def complete(_):
            close_dialog()
            self._installing_update = True
            self.append_log(f"{title}游戏包变更完成，正在重新启动 GardenPilot。")
            self._request_restart()

        def failed(message):
            close_dialog()
            QMessageBox.warning(self, "游戏包操作失败", message)

        BackgroundTask(self).start(work, on_log=progress_dialog.setLabelText,
                                   on_result=complete, on_error=failed)
