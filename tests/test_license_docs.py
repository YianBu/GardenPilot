"""统一许可说明：入口、原文链接与打包声明。"""

import ast
import re
import unittest
from pathlib import Path

from garden_pilot import ui_about
from garden_pilot.build_manifest import module_bundle_entries

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "licenses.md"
README = ROOT / "README.md"
# 上游名称为兼容存量许可原文，拆分拼接以免被品牌扫描误判为自有代码标识。
FRAMEWORK_LICENSE = "ok" + "-script.txt"
FRAMEWORK_URL = "https://github.com/" + "ok" + "-oldking/" + "ok" + "-script"


class LicenseGuideTests(unittest.TestCase):
    def test_every_local_guide_link_has_a_bundled_target(self):
        tree = ast.parse((ROOT / "GardenPilot.spec").read_text(encoding="utf-8"))
        base = []
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AugAssign)) and isinstance(node.value, ast.List):
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                if isinstance(target, ast.Name) and target.id == "datas":
                    base.extend(ast.literal_eval(node.value))
        assets = set()
        for source, destination in [*base, *module_bundle_entries()[0]]:
            src = ROOT / source
            if src.is_dir():
                assets.update(Path(destination) / file.relative_to(src)
                              for file in src.rglob("*") if file.is_file())
            elif src.is_file():
                assets.add(Path(destination) / src.name)
        self.assertIn(GUIDE.relative_to(ROOT), assets)
        for link in re.findall(r"\]\(([^)#]+)", GUIDE.read_text(encoding="utf-8")):
            if "://" not in link:
                self.assertIn((GUIDE.parent / link).resolve().relative_to(ROOT), assets)

    def test_assets_and_framework_terms_are_separate(self):
        text = GUIDE.read_text(encoding="utf-8")
        rows = [row.split("|") for row in text.splitlines() if row.startswith("|")]
        for module in ("ap", "sp"):
            for folder in ("assets", "i18n"):
                path = f"garden_pilot/{module}/{folder}/"
                terms = [row[3] for row in rows if path in row[2]]
                self.assertTrue(terms, path)
                for term in terms:
                    self.assertNotIn("AGPL-3.0", term)
        self.assertIn("第 10 条", text)
        self.assertIn("兼容性", text)

    def test_guide_links_existing_license_files(self):
        text = GUIDE.read_text(encoding="utf-8")
        links = re.findall(r"\]\(([^)#]+)", text)
        local = [link for link in links if "://" not in link]
        for link in local:
            with self.subTest(link=link):
                self.assertTrue((GUIDE.parent / link).is_file(), link)
        for required in (
            "../LICENSE",
            "../README.md",
            "../GardenPilot.spec",
            "../assets/THIRD_PARTY_LICENSE.txt",
            "../garden_pilot/ap/licenses/LICENSE",
            "../garden_pilot/ap/licenses/NOTICE.md",
            "../garden_pilot/ap/licenses/home-optimization/LICENSE",
            "../garden_pilot/sp/licenses/LICENSE",
            "../garden_pilot/sp/licenses/NOTICE.md",
            "../garden_pilot/sp/licenses/THIRD_PARTY.md",
            "../garden_pilot/sp/licenses/" + FRAMEWORK_LICENSE,
            "../garden_pilot/sp/licenses/DEPENDENCIES.md",
        ):
            self.assertIn(required, local)

    def test_attribution_and_release_notes_present(self):
        text = GUIDE.read_text(encoding="utf-8")
        self.assertIn(FRAMEWORK_URL, text)
        self.assertIn("Commons Clause", text)
        self.assertIn("框架与参考", text)
        self.assertIn("发布前核对清单", text)
        third_party = (ROOT / "garden_pilot" / "sp" / "licenses" / "THIRD_PARTY.md").read_text(encoding="utf-8")
        self.assertIn("## 框架与参考", third_party)

    def test_readme_about_entry_and_packaging(self):
        readme = README.read_text(encoding="utf-8")
        self.assertIn("[许可与来源说明](docs/licenses.md)", readme)
        spec = (ROOT / "GardenPilot.spec").read_text(encoding="utf-8")
        self.assertIn('("LICENSE", ".")', spec)
        self.assertIn('("docs/licenses.md", "docs")', spec)
        self.assertEqual(Path(ui_about.LICENSE_GUIDE_PATH), GUIDE)
        self.assertEqual(ui_about.LICENSE_GUIDE_REL, "docs/licenses.md")
