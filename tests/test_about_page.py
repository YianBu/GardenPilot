"""关于页、版本号递增与检查更新的离线回归。"""

import io
import json
import os
import shutil
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QWidget

import garden_app
from garden_pilot import updates, version
from garden_pilot.modules import REGISTRY
from garden_pilot.ui_about import AFDIAN_URL, GITHUB_URL, LICENSE_GUIDE_PATH, AboutPage


class _Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class VersionRuleTests(unittest.TestCase):
    def test_bump_adds_patch_and_carries_at_ten(self):
        self.assertEqual(version.bump_version("1.0.0"), "1.0.1")
        self.assertEqual(version.bump_version("1.0.8"), "1.0.9")
        self.assertEqual(version.bump_version("1.0.9"), "1.1.0")
        self.assertEqual(version.bump_version("1.9.9"), "2.0.0")
        self.assertEqual(version.version_tag("1.2.3"), "v1.2.3")
        self.assertEqual(version.version_tuple("v1.2.3"), (1, 2, 3))

    def test_invalid_version_rejected(self):
        for text in ("", "1.0", "1.0.0.0", "v1.x.0", "latest"):
            with self.assertRaises(ValueError):
                version.version_tuple(text)

    def test_cli_next_prints_next_version(self):
        out = io.StringIO()
        with patch("sys.stdout", out):
            self.assertEqual(version.main(["next"]), 0)
        self.assertEqual(out.getvalue().strip(), version.bump_version(version.VERSION))


class UpdateCheckTests(unittest.TestCase):
    def test_parse_release_validates_tag_and_url(self):
        parsed = updates.parse_release({
            "tag_name": "v1.2.3",
            "html_url": "https://example.com/other",
            "name": "v1.2.3",
            "body": "修复若干问题",
            "published_at": "2026-12-29T00:00:00Z",
        })
        self.assertEqual(parsed["version"], "1.2.3")
        self.assertEqual(parsed["tag"], "v1.2.3")
        self.assertEqual(parsed["url"], updates.RELEASES_URL)
        with self.assertRaises(updates.UpdateError):
            updates.parse_release({"tag_name": "latest"})
        with self.assertRaises(updates.UpdateError):
            updates.parse_release("not a dict")

    def test_check_for_update_reports_available_and_latest(self):
        def fetcher():
            return updates.parse_release({
                "tag_name": "v1.0.1",
                "html_url": updates.RELEASES_URL + "/tag/v1.0.1",
                "body": "更新",
            })

        result = updates.check_for_update("1.0.0", fetcher=fetcher)
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["tag"], "v1.0.1")
        self.assertEqual(result["current"], "v1.0.0")
        self.assertEqual(result["url"], updates.RELEASES_URL + "/tag/v1.0.1")
        self.assertEqual(updates.check_for_update("1.0.1", fetcher=fetcher)["status"], "latest")

    def test_fetch_errors_become_update_error(self):
        error = urllib.error.HTTPError(updates.LATEST_API, 404, "Not Found", {}, None)
        with patch.object(updates.urllib.request, "urlopen", side_effect=error):
            with self.assertRaisesRegex(updates.UpdateError, "尚未发布"):
                updates.fetch_latest_release()
        with patch.object(updates.urllib.request, "urlopen", side_effect=urllib.error.URLError("offline")):
            with self.assertRaisesRegex(updates.UpdateError, "无法连接"):
                updates.fetch_latest_release()

    def test_fetch_reads_release_json(self):
        payload = {
            "tag_name": "v1.0.1",
            "html_url": updates.RELEASES_URL + "/tag/v1.0.1",
            "body": "说明",
        }
        calls = []

        def opener(request, timeout=0):
            calls.append((request, timeout))
            return _Reply(json.dumps(payload).encode("utf-8"))

        result = updates.fetch_latest_release(opener=opener)
        self.assertEqual(result["tag"], "v1.0.1")
        self.assertEqual(result["notes"], "说明")
        request, timeout = calls[0]
        self.assertEqual(
            request.full_url,
            "https://api.github.com/repos/YianBu/GardenPilot/releases/latest",
        )
        self.assertEqual(request.get_header("User-agent"), updates.USER_AGENT)
        self.assertGreater(timeout, 0)

    def test_update_check_uses_download_connection(self):
        opener = object()
        with (patch.object(updates, "download_opener", return_value=opener),
              patch.object(updates, "fetch_latest_release", return_value={"version": "1.0.1"}) as fetch):
            self.assertEqual(updates.check_for_update("1.0.0")["status"], "available")
        fetch.assert_called_once_with(opener=opener)


class AboutPageTests(unittest.TestCase):
    def test_timeout_then_retry_with_actual_button(self):
        page = AboutPage()
        self.addCleanup(page.deleteLater)
        with patch.object(updates, "check_for_update", side_effect=[TimeoutError("模拟超时"), {"status": "latest"}]) as check:
            for expected in ("模拟超时", "已是最新"):
                page.check_button.click()
                deadline = time.monotonic() + 3
                while page._check_task is not None and time.monotonic() < deadline:
                    QApplication.processEvents()
                    time.sleep(.01)
                self.assertIsNone(page._check_task)
                self.assertTrue(page.check_button.isEnabled())
                self.assertIn(expected, page.update_status.text())
            self.assertEqual(check.call_count, 2)


    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def make_page(self):
        page = AboutPage()
        self.addCleanup(page.deleteLater)
        return page

    def test_page_shows_version_support_and_links(self):
        page = self.make_page()
        self.assertEqual(page.version_chip.text(), version.version_tag())
        texts = " ".join(label.text() for label in page.findChildren(QLabel))
        self.assertIn("免费开源", texts)
        self.assertIn(AFDIAN_URL, texts)
        self.assertIn("许可与来源", texts)
        for module in REGISTRY.modules:
            self.assertIn(module.profile.name, texts)
        self.assertTrue(page.afdian_button.text().startswith("爱发电"))

    def test_link_buttons_open_github_and_afdian(self):
        page = self.make_page()
        opened = []
        with patch.object(AboutPage, "_open", side_effect=opened.append):
            page.github_button.click()
            page.afdian_button.click()
        self.assertEqual(opened, [GITHUB_URL, AFDIAN_URL])
        self.assertEqual(AFDIAN_URL, "https://afdian.com/a/yianbu")

    def test_license_button_opens_bundled_guide_and_falls_back(self):
        from garden_pilot import ui_about

        page = self.make_page()
        self.assertTrue(LICENSE_GUIDE_PATH.is_file())
        opened = []
        with patch.object(AboutPage, "_open", side_effect=opened.append):
            page.license_button.click()
        self.assertEqual(opened, [QUrl.fromLocalFile(str(LICENSE_GUIDE_PATH)).toString()])
        opened.clear()
        with patch.object(ui_about, "LICENSE_GUIDE_PATH", Path("missing-licenses.md")), \
                patch.object(AboutPage, "_open", side_effect=opened.append):
            page.license_button.click()
        self.assertEqual(opened, [f"{GITHUB_URL}/blob/main/docs/licenses.md"])

    def test_available_update_shows_release_link_and_notes(self):
        page = self.make_page()
        opened = []
        with patch.object(AboutPage, "_open", side_effect=opened.append):
            page.apply_update_result({
                "status": "available",
                "current": "v1.0.0",
                "version": "1.0.1",
                "tag": "v1.0.1",
                "url": updates.RELEASES_URL + "/tag/v1.0.1",
                "name": "v1.0.1",
                "notes": "修复若干问题",
            })
            self.assertIn("v1.0.1", page.update_status.text())
            self.assertFalse(page.release_button.isHidden())
            self.assertIn("修复若干问题", page.release_notes.text())
            page.release_button.click()
        self.assertEqual(opened, [updates.RELEASES_URL + "/tag/v1.0.1"])

    def test_latest_and_error_states(self):
        page = self.make_page()
        page.apply_update_result({
            "status": "latest", "current": "v1.0.0", "version": "1.0.0", "tag": "v1.0.0",
            "url": updates.RELEASES_URL,
        })
        self.assertIn("已是最新版本", page.update_status.text())
        self.assertTrue(page.release_button.isHidden())
        self.assertTrue(page.release_notes.isHidden())
        page.apply_update_error("无法连接更新服务：offline")
        self.assertIn("检查更新失败", page.update_status.text())

    def test_check_updates_runs_in_background(self):
        page = self.make_page()
        result = {
            "status": "available",
            "current": version.version_tag(),
            "version": "9.9.9",
            "tag": "v9.9.9",
            "url": updates.RELEASES_URL + "/tag/v9.9.9",
            "name": "",
            "notes": "",
        }
        with patch.object(updates, "check_for_update", return_value=result):
            page.check_button.click()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and "v9.9.9" not in page.update_status.text():
                QApplication.processEvents()
                time.sleep(0.01)
        self.assertIn("v9.9.9", page.update_status.text())
        self.assertTrue(page.check_button.isEnabled())

    @staticmethod
    def _available_result(**extra):
        result = {
            "status": "available",
            "current": version.version_tag(),
            "version": "9.9.9",
            "tag": "v9.9.9",
            "url": updates.RELEASES_URL + "/tag/v9.9.9",
            "name": "",
            "notes": "",
        }
        result.update(extra)
        return result

    def test_frozen_update_requires_package_asset(self):
        page = self.make_page()
        asset_url = (
            "https://github.com/YianBu/GardenPilot/releases/download/"
            "v9.9.9/GardenPilot-v9.9.9-win64.zip"
        )
        with patch.object(updates, "is_frozen", return_value=True):
            page.apply_update_result(self._available_result())
            self.assertTrue(page.update_button.isHidden())
            self.assertIn("未提供 Windows 更新包", page.update_status.text())
            self.assertFalse(page.release_button.isHidden())
            page.apply_update_result(
                self._available_result(
                    assets=[
                        {
                            "name": "GardenPilot-v9.9.9-win64.zip",
                            "url": asset_url,
                            "size": 123456,
                            "sha256": "ab" * 32,
                        }
                    ]
                )
            )
            self.assertFalse(page.update_button.isHidden())
            self.assertEqual(page.update_button.text(), "立即更新")
            self.assertIn("立即更新", page.update_status.text())

    def test_direct_update_downloads_and_requests_install(self):
        page = self.make_page()
        page.apply_update_result(self._available_result())
        self.assertFalse(page.update_button.isHidden())
        plan_dir = Path(tempfile.mkdtemp(prefix="GardenPilot-update-test-"))
        self.addCleanup(shutil.rmtree, plan_dir, True)
        plan = {"version": "9.9.9", "mode": "source", "work_dir": str(plan_dir)}
        received = []
        page.update_ready.connect(received.append)
        with patch.object(
            updates, "download_and_prepare", return_value=plan
        ) as prepare:
            page.update_button.click()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not received:
                QApplication.processEvents()
                time.sleep(0.01)
            self.assertEqual(received, [plan])
            self.assertEqual(prepare.call_count, 1)
        self.assertIn("已下载并准备就绪", page.update_status.text())
        self.assertEqual(page.update_button.text(), "安装更新")
        page.on_update_blocked("当前有任务正在运行")
        self.assertTrue(page.update_button.isEnabled())
        self.assertIn("当前有任务正在运行", page.update_status.text())
        page.update_button.click()
        self.assertEqual(received, [plan, plan])
        self.assertEqual(prepare.call_count, 1)
        page.on_update_launch_failed("无法启动更新程序")
        self.assertIn("启动更新程序失败", page.update_status.text())
        self.assertTrue(page.update_button.isEnabled())
        page.on_update_applying()
        self.assertIn("正在退出并安装更新", page.update_status.text())
        self.assertFalse(page.update_button.isEnabled())
        self.assertTrue(plan_dir.exists())

    def test_update_download_failure_shows_error_and_allows_retry(self):
        page = self.make_page()
        page.apply_update_result(self._available_result())
        received = []
        page.update_ready.connect(received.append)
        with patch.object(
            updates, "download_and_prepare", side_effect=updates.UpdateError("网络断开")
        ):
            page.update_button.click()
            deadline = time.monotonic() + 5
            while (
                time.monotonic() < deadline
                and "更新失败" not in page.update_status.text()
            ):
                QApplication.processEvents()
                time.sleep(0.01)
        self.assertIn("更新失败：网络断开", page.update_status.text())
        self.assertEqual(page.update_button.text(), "立即更新")
        self.assertTrue(page.update_button.isEnabled())
        self.assertEqual(received, [])

    def test_download_settings_button_requests_navigation(self):
        page = self.make_page()
        received = []
        page.download_settings_requested.connect(lambda: received.append(True))
        page.download_settings_button.click()
        self.assertEqual(received, [True])

    def test_download_panel_saves_direct_and_validates_custom_address(self):
        from garden_pilot.ui_settings.download_panel import DownloadPanel

        with tempfile.TemporaryDirectory() as folder, patch.object(
            updates, "UPDATE_SETTINGS_PATH", Path(folder) / "updates.json"
        ):
            panel = DownloadPanel()
            self.addCleanup(panel.deleteLater)
            self.assertFalse(panel.address_edit.isEnabled())
            panel.mode_combo.setCurrentIndex(panel.mode_combo.findData(updates.PROXY_CUSTOM))
            self.assertTrue(panel.address_edit.isEnabled())
            panel.address_edit.setText("ftp://bad")
            panel.save_button.click()
            self.assertIn("保存下载设置失败", panel.status_label.text())
            self.assertEqual(updates.load_download_proxy(), (updates.PROXY_SYSTEM, ""))
            panel.address_edit.setText("proxy.example.invalid:8888")
            panel.save_button.click()
            panel.mode_combo.setCurrentIndex(panel.mode_combo.findData(updates.PROXY_DIRECT))
            panel.save_button.click()
            self.assertFalse(panel.address_edit.isEnabled())
            self.assertEqual(updates.load_download_proxy(), (updates.PROXY_DIRECT, "http://proxy.example.invalid:8888"))

    def test_update_progress_text_and_bar(self):
        page = self.make_page()
        page.apply_update_result(self._available_result())
        page._update_task = object()
        try:
            page._on_download_progress(50 * 1024 * 1024, 100 * 1024 * 1024)
            self.assertIn("50.0 / 100.0 MB", page.update_status.text())
            self.assertIn("50%", page.update_status.text())
            self.assertEqual(page.update_progress.value(), 50)
            page._on_download_progress(3 * 1024 * 1024, 0)
            self.assertIn("3.0 MB", page.update_status.text())
            self.assertEqual(page.update_progress.maximum(), 0)
        finally:
            page._update_task = None


class UpdateWindowHandlerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def _stub(self, page, calls, *, busy=False, queue=None):
        stub = SimpleNamespace(
            about_page=page,
            _any_run_active=lambda: busy,
            _schedule_queue=[] if queue is None else queue,
            append_log=lambda *args, **kwargs: None,
            _request_quit=lambda: calls.append(("quit", None)),
        )
        stub._update_block_reason = lambda: garden_app.GardenWindow._update_block_reason(stub)
        return stub

    def test_busy_window_blocks_update_and_does_not_launch(self):
        calls = []
        page = SimpleNamespace(
            on_update_blocked=lambda reason: calls.append(("blocked", reason)),
            on_update_launch_failed=lambda message: calls.append(("failed", message)),
            on_update_applying=lambda: calls.append(("applying", None)),
        )
        stub = self._stub(page, calls, busy=True)
        with patch.object(updates, "launch_update_helper") as launch:
            garden_app.GardenWindow._on_update_ready(stub, {"work_dir": "x"})
        launch.assert_not_called()
        self.assertEqual(calls[0][0], "blocked")
        self.assertIn("正在运行", calls[0][1])

    def test_idle_window_launches_helper_and_quits(self):
        calls = []
        page = SimpleNamespace(
            on_update_blocked=lambda reason: calls.append(("blocked", reason)),
            on_update_launch_failed=lambda message: calls.append(("failed", message)),
            on_update_applying=lambda: calls.append(("applying", None)),
        )
        stub = self._stub(page, calls)
        with patch.object(updates, "launch_update_helper") as launch, patch.object(
            garden_app.QTimer, "singleShot", side_effect=lambda _ms, fn: fn()
        ):
            garden_app.GardenWindow._on_update_ready(stub, {"work_dir": "x"})
        launch.assert_called_once_with({"work_dir": "x"})
        self.assertIn(("applying", None), calls)
        self.assertIn(("quit", None), calls)

    def test_launch_failure_is_reported_to_about_page(self):
        calls = []
        page = SimpleNamespace(
            on_update_blocked=lambda reason: calls.append(("blocked", reason)),
            on_update_launch_failed=lambda message: calls.append(("failed", message)),
            on_update_applying=lambda: calls.append(("applying", None)),
        )
        stub = self._stub(page, calls)
        with patch.object(updates, "launch_update_helper", side_effect=updates.UpdateError("无法启动")), patch.object(
            garden_app, "_append_runtime_log"
        ):
            garden_app.GardenWindow._on_update_ready(stub, {"work_dir": "x"})
        self.assertEqual(calls, [("failed", "无法启动")])
        self.assertNotIn(("quit", None), calls)


class SidebarAboutEntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_sidebar_has_about_page(self):
        class Preview(garden_app.GardenWindow):
            def __init__(self):
                QMainWindow.__init__(self)
                self._step = None
                self._background_run_active = False
                self._background_marker = ""
                self.app_settings = SimpleNamespace(background_schedule=True, daily_reset_hour=5)
                self._build_ui()

            def _build_game_page(self, key):
                return QWidget()

            def _build_settings_page(self):
                return QWidget()

            def _build_test_page(self):
                return QWidget()

            def _sync_run_hud(self):
                pass

            def _any_run_active(self):
                return False

            def _plan_done_today(self, keys):
                return False

            def _load_plans_or_migrate(self):
                return []

        window = Preview()
        self.addCleanup(window.deleteLater)
        labels = [label for _key, label in window.nav_entries]
        self.assertEqual(labels[-1], "关于")
        self.assertEqual(window._nav_buttons_by_key["about"].text(), "关于")
        window._nav_buttons_by_key["about"].click()
        self.assertIs(window.pages.currentWidget(), window.about_page)
        self.assertEqual(window.page_title.text(), "关于")
        self.assertIn("检查更新", window.page_subtitle.text())


if __name__ == "__main__":
    unittest.main()
