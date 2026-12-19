"""GardenPilot automation package.

The recognition assets under assets/templates are independent captures of
the game UI. Third-party licensed material is documented in
assets/THIRD_PARTY_LICENSE.txt.
"""

from .features import TemplateSet
from .ww.runner import GardenRunner

__all__ = ["TemplateSet", "GardenRunner"]
