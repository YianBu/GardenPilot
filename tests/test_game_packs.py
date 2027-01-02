import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from garden_pilot import game_packs
from garden_pilot.orchestration.plan import build_plan_groups
from garden_pilot.version import VERSION


class GamePackTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.installed = self.root / "installed"
        self.enterContext(patch.object(game_packs, "PACK_ROOT", self.installed))
        self.enterContext(patch.object(game_packs, "managed", return_value=True))

    def archive(self, game, *, host_version=VERSION, extra=None):
        code = game_packs.PACK_CODES[game]
        archive = self.root / f"{code}.zip"
        manifest = dict(schema=1, platform="win64", game=game,
                        package_version=VERSION, host_version=host_version)
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr(f"{code}/manifest.json", json.dumps(manifest))
            for name in ("__init__.py", *game_packs._REQUIRED[code]):
                bundle.writestr(f"{code}/garden_pilot/{code}/{name}", "")
            if code in ("ww", "nte"):
                bundle.writestr(f"{code}/templates/example.png", "")
            if extra:
                bundle.writestr(extra, "unexpected")
        return archive

    def test_two_installations_and_removing_one_keep_the_other_available(self):
        for game in ("wuthering", "nte"):
            self.assertEqual(game_packs.state(game), "absent")
            game_packs.install(game, self.archive(game))
            self.assertEqual(game_packs.state(game), "installed")
        revision = game_packs.runner_revision()
        settings = self.root / "config"
        settings.mkdir()
        saved_plan = settings / "schedule_plans.json"
        saved_plan.write_text('["ww_daily","nte_daily"]', encoding="utf-8")

        game_packs.uninstall("nte")

        self.assertEqual(game_packs.state("wuthering"), "installed")
        self.assertEqual(game_packs.state("nte"), "absent")
        self.assertNotEqual(game_packs.runner_revision(), revision)
        self.assertEqual(saved_plan.read_text(encoding="utf-8"), '["ww_daily","nte_daily"]')
        issues = []
        self.assertEqual(build_plan_groups(["nte_daily", "ww_daily"], issues=issues),
                         [("engine", ["ww_daily"])])
        self.assertEqual(issues, ["异环未安装游戏包"])

    def test_reject_wrong_version_or_other_game_without_replacing_existing_pack(self):
        game_packs.install("ap", self.archive("ap"))
        revision = game_packs.runner_revision()
        for archive in (self.archive("ap", host_version="9.9.9"),
                        self.archive("sp", extra="sp/garden_pilot/ap/__init__.py")):
            with self.assertRaises(game_packs.PackError):
                game_packs.install("ap" if archive.name == "ap.zip" else "sp", archive)
        self.assertEqual(game_packs.state("ap"), "installed")
        self.assertEqual(game_packs.state("sp"), "absent")
        self.assertEqual(game_packs.runner_revision(), revision)

    def test_reject_windows_device_name_and_case_collisions(self):
        for path in ("ap/garden_pilot/ap/CON.txt", "AP/garden_pilot/ap/__init__.py",
                     "ap/garden_pilot/ap/__INIT__.PY"):
            with self.subTest(path=path), self.assertRaises(game_packs.PackError):
                game_packs.install("ap", self.archive("ap", extra=path))
        self.assertEqual(game_packs.state("ap"), "absent")

    def test_finder_uses_only_installed_package(self):
        finder = game_packs._PackFinder()
        with self.assertRaises(ModuleNotFoundError):
            finder.find_spec("garden_pilot.ww")
        game_packs.install("wuthering", self.archive("wuthering"))
        spec = finder.find_spec("garden_pilot.ww")
        self.assertTrue(Path(spec.origin).is_relative_to(self.installed))

    def test_pack_root_accepts_windows_short_path_alias(self):
        with patch.object(Path, "resolve", return_value=self.root / "ExpandedPath" / "installed"):
            self.assertEqual(game_packs._prepare_root(), self.installed)
        self.assertTrue(self.installed.is_dir())

    def test_pack_root_rejects_linked_ancestor_before_creating_directories(self):
        with patch.object(game_packs, "_linked", side_effect=lambda path: path == self.root):
            with self.assertRaises(game_packs.PackError):
                game_packs._prepare_root()
        self.assertFalse(self.installed.exists())

    def test_release_download_uses_selected_game_and_host_version(self):
        from garden_pilot import updates
        from garden_pilot.version import version_tag

        archive = self.archive("sp")
        name = game_packs.asset_name("sp")
        url = f"{updates.RELEASES_URL}/download/{version_tag()}/{name}"
        asset = dict(name=name, url=url, size=archive.stat().st_size, sha256="a" * 64)
        opener = object()
        with patch.object(updates, "download_opener", return_value=opener), patch.object(
            updates, "fetch_latest_release", return_value={"tag": version_tag(), "assets": [asset]},
        ) as fetch, patch.object(
            updates, "download_file", side_effect=lambda _, dest, **kwargs: shutil.copyfile(archive, dest),
        ) as download:
            game_packs.install_release("sp")
        self.assertTrue(fetch.call_args.kwargs["url"].endswith(f"/tags/{version_tag()}"))
        self.assertIs(fetch.call_args.kwargs["opener"], opener)
        self.assertEqual(download.call_args.args[0], url)
        self.assertIs(download.call_args.kwargs["opener"], opener)
        self.assertEqual(download.call_args.kwargs["expected_sha256"], "a" * 64)
        self.assertEqual(game_packs.state("sp"), "installed")
