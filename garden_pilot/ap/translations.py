"""蓝色星原的可选引擎译文。简中离线可用，其他语言仅在本进程内复用。"""

from __future__ import annotations

import gettext
import hashlib
import io
import os
import urllib.request
from functools import lru_cache
from http.client import HTTPException

from ..updates import REPO, USER_AGENT, proxy_opener, load_proxy
from .assets import I18N_DIR

# 仓库的不可变 Git blob、字节数和 SHA-256。发布新译文时一起更新。
CATALOGS = {
    "en_US": ("32121d237a59a6f3ec3c6ed5c3686ded45af766b", 96867,
              "b756e81d32ed501d151bbe48c4181a3f69ae239611cb6f6bcb5372e8fd77c783"),
    "ja_JP": ("54f0e13a0e9dd889c09f9fc94b100d2c1b76efa2", 157057,
              "bc94df4356b0eb166dec1affacfea056d450acec585fea9ea1dbf2c87b87bb56"),
    "ko_KR": ("85b54199e357d12a61ea40f0f4cdb4d7d3b084e8", 106341,
              "be8d9d275a41ad2bc10f394cb0191c41be24cfa2132a9d24c644400206164f8a"),
    "zh_TW": ("d67602a02c078ca9c4d80701b13d1c5151b5db56", 132044,
              "e6e4d847239fb3070da1bdd3183d1c5c0d11333758908d6d44b1d890ece8744b"),
}


@lru_cache(maxsize=len(CATALOGS))
def _remote_catalog(locale: str) -> gettext.GNUTranslations:
    blob, size, digest = CATALOGS[locale]
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/git/blobs/{blob}",
        headers={"Accept": "application/vnd.github.raw+json", "User-Agent": USER_AGENT},
    )
    open_url = proxy_opener(load_proxy()) or urllib.request.urlopen
    with open_url(request, timeout=5) as response:
        data = response.read(size + 1)
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("语言包校验失败")
    return gettext.GNUTranslations(io.BytesIO(data))


def load_catalog() -> gettext.NullTranslations:
    """只切换引擎文案，不改变游戏 OCR 语言、任务配置键或其他游戏的翻译。"""
    locale = os.environ.get("GARDENPILOT_AP_LANGUAGE", "").strip().replace("-", "_")
    if locale in CATALOGS:
        try:
            return _remote_catalog(locale)
        except (OSError, ValueError, HTTPException):
            pass
    return gettext.translation("gardenpilot", I18N_DIR, languages=["zh_CN"], fallback=True)
