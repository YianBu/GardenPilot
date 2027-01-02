"""Indexed lookups for game role and option lists."""
from operator import getitem


def safe_get(sequence, index, default=None):
    """Return the indexed item, allowing negative indices and an out-of-range default."""
    try:
        return getitem(sequence, index)
    except IndexError:
        return default
