"""运通全城·同城派送: 每天先结算昨日派遣, 再按星级派 N 单。"""

from .version import BUILD, VERSION

__version__ = VERSION

from .core import (  # noqa: E402
    OrderRow,
    Rect,
    count_stars,
    is_order_name,
    is_status_text,
    merge_line_rects,
    parse_countdown,
    pick_row,
    read_rows,
    row_pitch,
    split_orders,
)
from .positions import POS, DeliveryPositions  # noqa: E402

__all__ = [
    "BUILD",
    "DeliveryPositions",
    "OrderRow",
    "POS",
    "Rect",
    "count_stars",
    "is_order_name",
    "is_status_text",
    "merge_line_rects",
    "parse_countdown",
    "pick_row",
    "read_rows",
    "row_pitch",
    "split_orders",
]
