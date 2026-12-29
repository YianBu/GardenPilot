"""关于页、版本号递增与检查更新的离线回归。"""

import io
import json
import os
import time
import unittest
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QWidget

import garden_app
from garden_pilot import updates, version
from garden_pilot.modules import REGISTRY
from garden_pilot.ui_about import AFDIAN_URL, GITHUB_URL, AboutPage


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


class AboutPageTests(unittest.TestCase):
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


class SidebarAboutEntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_sidebar_has_about_page(self):
        class Preview(garden_app.GardenWindow):
            def __init__(self):
                QMainWindow.__init__(self)
                self._step = self._parallel_run = None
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
