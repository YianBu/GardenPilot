"""Offline checks for in-app update download, extraction and apply helper."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import threading
import sys
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest.mock import patch

from garden_pilot import updates


ASSET_URL = (
    "https://github.com/YianBu/GardenPilot/releases/download/"
    "v9.9.9/GardenPilot-v9.9.9-win64.zip"
)


class _Reply(io.BytesIO):
    def __init__(self, data: bytes, status: int = 200, headers: dict | None = None):
        super().__init__(data)
        self.status = status
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def make_zip(target: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


def package_zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("GardenPilot/GardenPilot.exe", b"new-exe")
        archive.writestr("GardenPilot/_internal/new.dll", b"new-dll")
    return buffer.getvalue()


def source_zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("GardenPilot-9.9.9/garden_app.py", b"print('new')")
        archive.writestr("GardenPilot-9.9.9/garden_pilot/__init__.py", b"")
    return buffer.getvalue()


class UpdateProxySettingsTests(unittest.TestCase):
    def test_normalize_proxy_accepts_bare_host_port(self):
        self.assertEqual(updates.normalize_proxy(""), "")
        self.assertEqual(
            updates.normalize_proxy("127.0.0.1:8888"), "http://127.0.0.1:8888"
        )
        self.assertEqual(
            updates.normalize_proxy(" http://proxy.local:3128 "),
            "http://proxy.local:3128",
        )
        for bad in ("ftp://proxy:1", "http://", "http:///path"):
            with self.subTest(bad=bad):
                with self.assertRaises(updates.UpdateError):
                    updates.normalize_proxy(bad)

    def test_save_and_load_proxy_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "updates.json"
            self.assertEqual(updates.load_proxy(path), "")
            saved = updates.save_proxy("127.0.0.1:8888", path)
            self.assertEqual(saved, "http://127.0.0.1:8888")
            self.assertEqual(updates.load_proxy(path), "http://127.0.0.1:8888")
            saved = updates.save_proxy("", path)
            self.assertEqual(saved, "")
            self.assertEqual(updates.load_proxy(path), "")
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(updates.load_proxy(path), "")

    def test_legacy_address_is_migrated_and_disabling_proxy_skips_environment(self):
        from urllib.request import ProxyHandler

        with tempfile.TemporaryDirectory() as folder, patch.object(
            updates, "UPDATE_SETTINGS_PATH", Path(folder) / "updates.json"
        ), patch.object(updates.urllib.request, "getproxies", return_value={"https": "http://system.proxy"}):
            updates.UPDATE_SETTINGS_PATH.write_text('{"proxy":"legacy.proxy:8888"}', encoding="utf-8")
            self.assertEqual(updates.load_download_proxy(), (updates.PROXY_CUSTOM, "http://legacy.proxy:8888"))
            for mode, expected in (
                (updates.PROXY_CUSTOM, ["http://legacy.proxy:8888"]),
                (updates.PROXY_DIRECT, []),
                (updates.PROXY_SYSTEM, ["http://system.proxy"]),
            ):
                updates.save_download_proxy(mode, "legacy.proxy:8888")
                opener = updates.download_opener().__self__
                self.assertEqual([h.proxies["https"] for h in opener.handlers if isinstance(h, ProxyHandler)], expected)


class ReleaseParsingTests(unittest.TestCase):
    def test_parse_release_keeps_valid_assets_and_digest(self):
        payload = {
            "tag_name": "v9.9.9",
            "html_url": updates.RELEASES_URL + "/tag/v9.9.9",
            "name": "GardenPilot v9.9.9",
            "body": "notes",
            "assets": [
                {
                    "name": "GardenPilot-v9.9.9-win64.zip",
                    "browser_download_url": ASSET_URL,
                    "size": 12345,
                    "digest": "sha256:" + "ab" * 32,
                },
                {
                    "name": "evil.zip",
                    "browser_download_url": "https://example.com/evil.zip",
                    "size": 1,
                },
                {"name": "", "browser_download_url": ASSET_URL},
            ],
        }
        release = updates.parse_release(payload)
        self.assertEqual(release["version"], "9.9.9")
        self.assertEqual(len(release["assets"]), 1)
        asset = release["assets"][0]
        self.assertEqual(asset["name"], "GardenPilot-v9.9.9-win64.zip")
        self.assertEqual(asset["url"], ASSET_URL)
        self.assertEqual(asset["size"], 12345)
        self.assertEqual(asset["sha256"], "ab" * 32)

    def test_update_target_package_requires_matching_asset(self):
        release = {
            "version": "9.9.9",
            "tag": "v9.9.9",
            "assets": [],
        }
        self.assertIsNone(updates.update_target(release, frozen=True))
        release["assets"] = [
            {
                "name": "GardenPilot-v9.9.9-win64.zip",
                "url": ASSET_URL,
                "size": 321,
                "sha256": "cd" * 32,
            }
        ]
        target = updates.update_target(release, frozen=True)
        self.assertEqual(target["kind"], "package")
        self.assertEqual(target["url"], ASSET_URL)
        self.assertEqual(target["sha256"], "cd" * 32)

    def test_update_target_source_uses_tag_archive(self):
        release = {"version": "9.9.9", "tag": "v9.9.9", "assets": []}
        target = updates.update_target(release, frozen=False)
        self.assertEqual(target["kind"], "source")
        self.assertEqual(
            target["url"],
            "https://github.com/YianBu/GardenPilot/archive/refs/tags/v9.9.9.zip",
        )


class DownloadAndExtractTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_download_verifies_size_and_sha256_with_progress(self):
        data = b"x" * (updates.DOWNLOAD_CHUNK + 17)
        digest = hashlib.sha256(data).hexdigest()
        seen = []
        dest = self.root / "pkg.zip"
        with patch.object(
            updates.urllib.request,
            "urlopen",
            return_value=_Reply(data, headers={"Content-Length": str(len(data))}),
        ) as open_url:
            updates.download_file(
                ASSET_URL,
                dest,
                progress=lambda done, total: seen.append((done, total)),
                expected_size=len(data),
                expected_sha256=digest,
            )
        self.assertEqual(dest.read_bytes(), data)
        self.assertEqual(seen[-1], (len(data), len(data)))
        self.assertGreaterEqual(len(seen), 2)
        self.assertFalse(dest.with_name(dest.name + ".part").exists())
        open_url.assert_called_once()

    def test_download_rejects_checksum_or_size_mismatch(self):
        data = b"payload"
        dest = self.root / "pkg.zip"
        for kwargs, expected in (
            ({"expected_sha256": "0" * 64}, "校验失败"),
            ({"expected_size": len(data) + 1}, "大小"),
        ):
            with self.subTest(kwargs=kwargs):
                with patch.object(
                    updates.urllib.request, "urlopen", return_value=_Reply(data)
                ):
                    with self.assertRaisesRegex(updates.UpdateError, expected):
                        updates.download_file(ASSET_URL, dest, **kwargs)
                self.assertFalse(dest.exists())
                self.assertFalse(dest.with_name(dest.name + ".part").exists())

    def test_download_rejects_untrusted_url_before_network(self):
        with patch.object(updates.urllib.request, "urlopen") as open_url:
            with self.assertRaises(updates.UpdateError):
                updates.download_file("https://example.com/x.zip", self.root / "x.zip")
        open_url.assert_not_called()

    def test_download_network_error_is_wrapped(self):
        with patch.object(
            updates.urllib.request,
            "urlopen",
            side_effect=urllib.error.URLError("offline"),
        ):
            with self.assertRaisesRegex(updates.UpdateError, "下载更新失败"):
                updates.download_file(ASSET_URL, self.root / "x.zip")

    def test_download_uses_configured_proxy(self):
        data = b"via proxy"
        fake_opener = type("_Opener", (), {"open": staticmethod(
            lambda request, timeout=0: _Reply(data)
        )})()
        with patch.object(updates.urllib.request, "ProxyHandler") as handler, patch.object(
            updates.urllib.request, "build_opener", return_value=fake_opener
        ) as build:
            dest = self.root / "proxy.zip"
            updates.download_file(
                ASSET_URL, dest, proxy="127.0.0.1:8888", expected_size=len(data)
            )
        handler.assert_called_once_with(
            {"http": "http://127.0.0.1:8888", "https": "http://127.0.0.1:8888"}
        )
        build.assert_called_once_with(handler.return_value)
        self.assertEqual(dest.read_bytes(), data)

    def test_invalid_proxy_rejected_before_network(self):
        with patch.object(updates.urllib.request, "urlopen") as open_url:
            with self.assertRaisesRegex(updates.UpdateError, "代理"):
                updates.download_file(
                    ASSET_URL, self.root / "x.zip", proxy="ftp://bad"
                )
        open_url.assert_not_called()

    def test_extract_archive_rejects_path_traversal_and_bad_zip(self):
        bad = self.root / "bad.zip"
        make_zip(bad, {"../evil.txt": b"boom"})
        with self.assertRaisesRegex(updates.UpdateError, "不安全"):
            updates.extract_archive(bad, self.root / "out1")
        self.assertFalse((self.root / "evil.txt").exists())

        absolute = self.root / "abs.zip"
        make_zip(absolute, {"/evil.txt": b"boom"})
        with self.assertRaisesRegex(updates.UpdateError, "不安全"):
            updates.extract_archive(absolute, self.root / "out2")

        broken = self.root / "broken.zip"
        broken.write_bytes(b"not a zip")
        with self.assertRaises(updates.UpdateError):
            updates.extract_archive(broken, self.root / "out3")

    def test_download_and_prepare_package(self):
        data = package_zip_bytes()
        release = {
            "version": "9.9.9",
            "tag": "v9.9.9",
            "assets": [
                {
                    "name": "GardenPilot-v9.9.9-win64.zip",
                    "url": ASSET_URL,
                    "size": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            ],
        }
        stages = []
        def open_download(request, timeout=10):
            return _Reply(data)

        with patch.object(updates, "download_opener", return_value=open_download) as opener:
            plan = updates.download_and_prepare(
                release, frozen=True, stage=stages.append, temp_dir=self.root,
            )
        opener.assert_called_once_with()
        self.assertEqual(stages, ["download", "extract"])
        self.assertEqual(plan["mode"], "package")
        self.assertEqual(plan["version"], "9.9.9")
        stage_root = Path(plan["stage_root"])
        self.assertTrue((stage_root / "GardenPilot.exe").is_file())
        self.assertTrue((stage_root / "_internal" / "new.dll").is_file())
        self.assertTrue(Path(plan["work_dir"]).name.startswith(updates.UPDATE_DIR_PREFIX))
        self.assertFalse((Path(plan["work_dir"]) / "GardenPilot-v9.9.9-win64.zip").exists())
        updates.cleanup_staged_update(plan)
        self.assertFalse(Path(plan["work_dir"]).exists())

    def test_download_and_prepare_source_and_invalid_package(self):
        data = source_zip_bytes()
        release = {"version": "9.9.9", "tag": "v9.9.9", "assets": []}
        plan = updates.download_and_prepare(
            release,
            frozen=False,
            temp_dir=self.root,
            opener=lambda request, timeout=10: _Reply(data),
        )
        self.assertEqual(plan["mode"], "source")
        self.assertTrue((Path(plan["stage_root"]) / "garden_app.py").is_file())
        updates.cleanup_staged_update(plan)

        bad = io.BytesIO()
        with zipfile.ZipFile(bad, "w") as archive:
            archive.writestr("GardenPilot/readme.txt", b"no exe")
        bad_data = bad.getvalue()
        plan_release = {
            "version": "9.9.9",
            "tag": "v9.9.9",
            "assets": [
                {
                    "name": "GardenPilot-v9.9.9-win64.zip",
                    "url": ASSET_URL,
                    "size": len(bad_data),
                }
            ],
        }
        with self.assertRaisesRegex(updates.UpdateError, "不完整"):
            updates.download_and_prepare(
                plan_release,
                frozen=True,
                temp_dir=self.root,
                opener=lambda request, timeout=10: _Reply(bad_data),
            )
        leftovers = [
            path for path in self.root.iterdir() if path.name.startswith(updates.UPDATE_DIR_PREFIX)
        ]
        self.assertEqual(leftovers, [])


class HelperPlanTests(unittest.TestCase):
    def test_build_update_plan_and_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stage = root / "stage"
            work = root / "GardenPilot-update-9.9.9-abc"
            work.mkdir()
            plan = updates.build_update_plan(
                "9.9.9",
                "source",
                stage_root=stage,
                work_dir=work,
                install_dir=root / "install",
                parent_pid=4321,
                launch_exe="pythonw.exe",
                launch_args=[str(root / "garden_app.py")],
                working_dir=root / "install",
                log_path=root / "logs" / "update.log",
            )
            self.assertEqual(plan["mode"], "source")
            self.assertEqual(plan["parent_pid"], 4321)
            self.assertIn("garden_app.py", plan["launch_args_line"])
            plan_path = updates.write_plan(plan, work)
            loaded = json.loads(plan_path.read_text(encoding="utf-8-sig"))
            self.assertEqual(loaded["install_dir"], str(root / "install"))
            script = updates.write_helper_script(work)
            self.assertTrue(script.is_file())
            command = updates.helper_command(script, plan_path)
            self.assertEqual(command[0], "powershell.exe")
            self.assertIn("-File", command)
            self.assertIn(str(plan_path), command)

    def test_cleanup_staged_update_refuses_foreign_dirs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            foreign = root / "important"
            foreign.mkdir()
            (foreign / "keep.txt").write_text("keep", encoding="utf-8")
            updates.cleanup_staged_update({"work_dir": str(foreign)})
            self.assertTrue((foreign / "keep.txt").is_file())


@unittest.skipUnless(
    os.name == "nt" and shutil.which("powershell.exe"), "Windows PowerShell required"
)
class UpdateHelperIntegrationTests(unittest.TestCase):
    def _run_helper(self, plan: dict, work_dir: Path) -> subprocess.CompletedProcess:
        plan_path = updates.write_plan(plan, work_dir)
        script = updates.write_helper_script(work_dir)
        return subprocess.run(
            updates.helper_command(script, plan_path),
            capture_output=True,
            timeout=90,
            check=False,
        )

    def _wait_for(self, path: Path, timeout: float = 8.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if path.is_file():
                return True
            time.sleep(0.05)
        return path.is_file()

    def test_package_mode_replaces_files_preserves_data_and_relaunches(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        install = root / "GardenPilot"
        install.mkdir()
        (install / "GardenPilot.exe").write_text("old-exe", encoding="utf-8")
        (install / "_internal").mkdir()
        (install / "_internal" / "old.dll").write_bytes(b"old")
        (install / "config").mkdir()
        (install / "config" / "keep.json").write_text('{"keep": true}', encoding="utf-8")
        (install / "logs").mkdir()
        (install / "logs" / "a.log").write_text("log", encoding="utf-8")
        (install / "cache").mkdir()
        (install / "cache" / "c.bin").write_bytes(b"c")
        work = root / "GardenPilot-update-9.9.9-test"
        stage = work / "extracted" / "GardenPilot"
        (stage / "_internal").mkdir(parents=True)
        (stage / "GardenPilot.exe").write_text("new-exe", encoding="utf-8")
        (stage / "_internal" / "new.dll").write_bytes(b"new")
        (root / "run.cmd").write_text(
            '@echo off\r\necho launched > "%CD%\\relaunch.txt"\r\n', encoding="ascii"
        )
        plan = updates.build_update_plan(
            "9.9.9",
            "package",
            stage_root=stage,
            work_dir=work,
            install_dir=install,
            parent_pid=999999,
            launch_exe="cmd.exe",
            launch_args=["/c", str(root / "run.cmd")],
            working_dir=root,
            log_path=root / "update.log",
        )
        result = self._run_helper(plan, work)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertEqual((install / "GardenPilot.exe").read_text(encoding="utf-8"), "new-exe")
        self.assertTrue((install / "_internal" / "new.dll").is_file())
        self.assertFalse((install / "_internal" / "old.dll").exists())
        self.assertEqual(
            (install / "config" / "keep.json").read_text(encoding="utf-8"), '{"keep": true}'
        )
        self.assertEqual((install / "logs" / "a.log").read_text(encoding="utf-8"), "log")
        self.assertTrue((install / "cache" / "c.bin").is_file())
        self.assertFalse(list(install.glob(".update-backup-*")))
        self.assertTrue(self._wait_for(root / "relaunch.txt"))
        time.sleep(0.4)
        log = (root / "update.log").read_text(encoding="utf-8-sig")
        self.assertIn("package files replaced", log)
        self.assertIn("update finished, relaunched=True", log)

    def _fixture(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        install = root / "installed"
        work = root / "GardenPilot-update-9.9.9-fixture"
        stage = work / "extracted" / "GardenPilot"
        for folder, tag in ((stage, "new"), (install, "old")):
            (folder / "_internal").mkdir(parents=True)
            (folder / "_internal" / "module.dll").write_text(tag)
            (folder / "GardenPilot.exe").write_text(tag)
        plan = updates.build_update_plan(
            "9.9.9", "package", stage_root=stage, install_dir=install, work_dir=work,
            parent_pid=999999, launch_exe=sys.executable, launch_args=["-c", "pass"],
            working_dir=root, log_path=root / "update.log",
        )
        return plan, install, work, stage

    def test_locked_executable_retries_entire_package(self):
        plan, install, work, _ = self._fixture()
        log = Path(plan["log_path"])
        with (install / "GardenPilot.exe").open("rb") as locked:
            def release():
                for _ in range(200):
                    if log.exists() and "attempt 1 failed" in log.read_text(encoding="utf-8-sig"):
                        break
                    time.sleep(0.05)
                locked.close()

            worker = threading.Thread(target=release)
            worker.start()
            result = self._run_helper(plan, work)
            worker.join()
        self.assertIn("attempt 1 failed", log.read_text(encoding="utf-8-sig"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((install / "GardenPilot.exe").read_text(), "new")
        self.assertEqual((install / "_internal/module.dll").read_text(), "new")

    def test_partial_install_and_failed_rollback_preserve_backup(self):
        plan, install, work, stage = self._fixture()
        script = updates._APPLY_UPDATE_PS1.replace(
            "$installed.Push($name)", '$installed.Push($name)\n                throw "simulated install failure"'
        ).replace('foreach ($name in $saved) {', 'foreach ($name in $saved) { throw "simulated rollback failure"')
        with patch.object(updates, "_APPLY_UPDATE_PS1", script):
            result = self._run_helper(plan, work)
        self.assertEqual(result.returncode, 2)
        backup = next(install.glob(".update-*/previous"))
        self.assertEqual((backup / "GardenPilot.exe").read_text(), "old")
        self.assertEqual((backup / "_internal/module.dll").read_text(), "old")
        self.assertTrue((stage / "_internal/module.dll").is_file())

    def test_extra_package_directories_rejected_twice(self):
        plan, install, work, stage = self._fixture()
        for name in ("config", "logs", "cache", ".git", "other"):
            for root in (install, stage):
                (root / name).mkdir()
                (root / name / "data").write_text(root.name)
        with self.assertRaises(updates.UpdateError):
            updates._validate_stage(stage, "package")
        result = self._run_helper(plan, work)
        self.assertNotEqual(result.returncode, 0)
        for name in ("config", "logs", "cache", ".git", "other"):
            self.assertEqual((install / name / "data").read_text(), install.name)
        self.assertEqual((install / "GardenPilot.exe").read_text(), "old")

    def test_source_dirty_tree_refuses_launch(self):
        plan, install, work, stage = self._fixture()
        plan["mode"] = "source"
        (install / ".git").mkdir()
        (stage / "garden_pilot").mkdir()
        (stage / "garden_app.py").write_text("new")
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b" M x")), \
                patch.object(subprocess, "Popen") as launch:
            with self.assertRaisesRegex(updates.UpdateError, "未提交"):
                updates.launch_update_helper(plan)
        launch.assert_not_called()

    def test_source_mode_overlays_files_and_preserves_user_data(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        install = root / "GardenPilot"
        install.mkdir()
        (install / "garden_app.py").write_text("old", encoding="utf-8")
        (install / "garden_pilot").mkdir()
        (install / "garden_pilot" / "old.py").write_text("old", encoding="utf-8")
        (install / "config").mkdir()
        (install / "config" / "keep.json").write_text('{"keep": true}', encoding="utf-8")
        (install / ".git").mkdir()
        (install / ".git" / "HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
        work = root / "GardenPilot-update-9.9.9-src"
        stage = work / "extracted" / "GardenPilot-9.9.9"
        (stage / "garden_pilot").mkdir(parents=True)
        (stage / "garden_app.py").write_text("new", encoding="utf-8")
        (stage / "garden_pilot" / "new.py").write_text("new", encoding="utf-8")
        (root / "run.cmd").write_text(
            '@echo off\r\necho launched > "%CD%\\relaunch.txt"\r\n', encoding="ascii"
        )
        plan = updates.build_update_plan(
            "9.9.9",
            "source",
            stage_root=stage,
            work_dir=work,
            install_dir=install,
            parent_pid=999999,
            launch_exe="cmd.exe",
            launch_args=["/c", str(root / "run.cmd")],
            working_dir=root,
            log_path=root / "update.log",
        )
        result = self._run_helper(plan, work)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertEqual((install / "garden_app.py").read_text(encoding="utf-8"), "new")
        self.assertTrue((install / "garden_pilot" / "new.py").is_file())
        self.assertEqual(
            (install / "config" / "keep.json").read_text(encoding="utf-8"), '{"keep": true}'
        )
        self.assertTrue((install / ".git" / "HEAD").is_file())
        self.assertTrue(self._wait_for(root / "relaunch.txt"))
        time.sleep(0.4)
        log = (root / "update.log").read_text(encoding="utf-8-sig")
        self.assertIn("source files updated", log)
        self.assertIn("update finished, relaunched=True", log)


if __name__ == "__main__":
    unittest.main()
