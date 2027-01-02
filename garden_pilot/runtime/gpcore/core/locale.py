from PySide6.QtCore import QLocale

class _LocaleSettings:
    language = "language"

    @property
    def value(self):
        from gpcore import og
        return QLocale((og.config or {}).get("locale") or "zh_CN")

    def get(self, key):
        if key != self.language:
            raise KeyError(key)
        return self

cfg = _LocaleSettings()
