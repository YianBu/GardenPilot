"""Catalogs are scoped to the active game, never installed in builtins."""
import gettext
from pathlib import Path


def get_translations(language="zh_CN", folder=None):
    if not folder:
        from gpcore import og
        folder = (og.config or {}).get("i18n_dir")
    if not folder:
        return gettext.NullTranslations()
    return gettext.translation("gardenpilot", Path(folder), languages=[language], fallback=True)


def get_ocr_translations(language):
    from gpcore import og
    root = (og.config or {}).get("i18n_dir")
    if not root:
        return gettext.NullTranslations()
    return gettext.translation("ocr", root, languages=[language], fallback=True)
