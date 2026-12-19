"""同城派送界面坐标(1920x1080 归一化)。订单行位置不在本表, 由 OCR 现算。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class DeliveryPositions:
    # 「都市闲趣」入口中心 ≈ (117, 963)/1920x1080。
    map_pastime_icon: tuple[float, float] = (0.061, 0.892)
    map_pastime_area: tuple[float, float, float, float] = (0.0, 0.80, 0.17, 0.98)

    # 都市闲趣面板: 第一张卡片就是「同城派送」。
    panel_card1: tuple[float, float, float, float] = (0.10, 0.22, 0.42, 0.44)

    # 订单列表: 只用来框 OCR 和滚轮落点, 不含任何行坐标。
    order_list_area: tuple[float, float, float, float] = (0.02, 0.165, 0.27, 0.855)
    list_scroll_point: tuple[float, float] = (0.15, 0.50)

    # 「刷新 x/x」只判亮/暗不读次数: 亮=白底亮度 212, 暗=灰底 131。
    refresh_lit_area: tuple[float, float, float, float] = (0.0474, 0.7759, 0.2146, 0.8037)
    refresh_point: tuple[float, float] = (0.131, 0.790)

    # 右侧详情面板标题 x1482-1666 y127-167, 下沿在「货运订单」上方。
    detail_title_area: tuple[float, float, float, float] = (0.76, 0.110, 0.90, 0.168)
    # 标题下方、星级上方的标签行。特殊单这里多一行「特殊订单」, 普通单没有。
    detail_tag_area: tuple[float, float, float, float] = (0.73, 0.150, 0.95, 0.210)
    tab_self_area: tuple[float, float, float, float] = (0.72, 0.02, 0.80, 0.08)
    tab_driver_area: tuple[float, float, float, float] = (0.83, 0.02, 0.94, 0.08)
    # 圆形加号圆心 (1813, 171)/1920x1080, 半径 41px, 只能点坐标。
    plus_slot: tuple[float, float] = (0.9443, 0.1583)
    plus_slot_area: tuple[float, float, float, float] = (0.89, 0.11, 0.99, 0.21)

    # 「派遣 / 派遣中」文字 x1568-1632 y921-959。
    main_button_area: tuple[float, float, float, float] = (0.62, 0.84, 0.94, 0.96)

    # 「需亲自派送」居中提示条: 黑带 y531-611 通栏, 白字 x715-1205 y555-583。
    special_toast_area: tuple[float, float, float, float] = (0.20, 0.445, 0.80, 0.555)

    # 「派遣管理」文字 x190-304 y947-981。
    manage_area: tuple[float, float, float, float] = (0.02, 0.86, 0.30, 0.99)

    # 派遣管理面板(全屏): 标题、右下「全部结算」、右上关闭。
    manage_title_area: tuple[float, float, float, float] = (0.08, 0.10, 0.42, 0.21)
    settle_area: tuple[float, float, float, float] = (0.60, 0.84, 0.90, 0.96)
    settle_point: tuple[float, float] = (0.735, 0.870)
    close_point: tuple[float, float] = (0.844, 0.065)


POS = DeliveryPositions()
