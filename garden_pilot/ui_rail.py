"""侧栏底部的「纸上游园」装饰：通栏纸坡上的一株嫩芽。"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from .ui_theme import ACCENT_LINE, AMBER, BRAND

_ART_WIDTH = 212.0
_ART_HEIGHT = 236.0

# 暖阳半藏在右侧远坡之后
_SUN_CENTER = QPointF(170.0, 72.0)
_SUN_RADIUS = 16.0

_STEPS = 36

# 叶色：(根色, 中段, 叶尖, 描边, 茎色, 主脉透明度, 侧脉透明度)
_MAIN_PALETTE = (
    "#1B5539",
    "#2F7D5B",
    "#5AA684",
    QColor(27, 67, 50, 170),
    "#1B4332",
    112,
    62,
)
_COMPANION_PALETTE = (
    "#3F8A69",
    "#5BA283",
    "#82BFA2",
    QColor(27, 67, 50, 105),
    "#3C8565",
    74,
    42,
)


def _bezier_point(p0: QPointF, c: QPointF, p1: QPointF, t: float) -> QPointF:
    mt = 1.0 - t
    return QPointF(
        mt * mt * p0.x() + 2.0 * mt * t * c.x() + t * t * p1.x(),
        mt * mt * p0.y() + 2.0 * mt * t * c.y() + t * t * p1.y(),
    )


def _bezier_tangent(p0: QPointF, c: QPointF, p1: QPointF, t: float) -> tuple[float, float]:
    tx = 2.0 * (1.0 - t) * (c.x() - p0.x()) + 2.0 * t * (p1.x() - c.x())
    ty = 2.0 * (1.0 - t) * (c.y() - p0.y()) + 2.0 * t * (p1.y() - c.y())
    length = math.hypot(tx, ty) or 1.0
    return tx / length, ty / length


def _tapered_stem(
    painter: QPainter,
    base: QPointF,
    c1: QPointF,
    c2: QPointF,
    tip: QPointF,
    *,
    base_half: float,
    tip_half: float,
    color: QColor,
    steps: int = 36,
) -> None:
    """沿三次贝塞尔曲线画一根由粗到细的茎。"""
    left: list[QPointF] = []
    right: list[QPointF] = []
    for index in range(steps + 1):
        t = index / steps
        mt = 1.0 - t
        x = (
            mt**3 * base.x()
            + 3 * mt**2 * t * c1.x()
            + 3 * mt * t**2 * c2.x()
            + t**3 * tip.x()
        )
        y = (
            mt**3 * base.y()
            + 3 * mt**2 * t * c1.y()
            + 3 * mt * t**2 * c2.y()
            + t**3 * tip.y()
        )
        dx = (
            3 * mt**2 * (c1.x() - base.x())
            + 6 * mt * t * (c2.x() - c1.x())
            + 3 * t**2 * (tip.x() - c2.x())
        )
        dy = (
            3 * mt**2 * (c1.y() - base.y())
            + 6 * mt * t * (c2.y() - c1.y())
            + 3 * t**2 * (tip.y() - c2.y())
        )
        length = math.hypot(dx, dy) or 1.0
        nx = -dy / length
        ny = dx / length
        half = base_half + (tip_half - base_half) * t
        left.append(QPointF(x + nx * half, y + ny * half))
        right.append(QPointF(x - nx * half, y - ny * half))
    path = QPainterPath(left[0])
    for point in left[1:]:
        path.lineTo(point)
    for point in reversed(right):
        path.lineTo(point)
    path.closeSubpath()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)
    painter.drawEllipse(base, base_half, base_half)
    painter.drawEllipse(tip, tip_half, tip_half)


def _leaf_width(half_width: float, t: float) -> float:
    """叶宽轮廓：中前段最宽、叶尖锐收。"""
    if t <= 0.0 or t >= 1.0:
        return 0.0
    return half_width * (math.sin(math.pi * t) ** 0.9) * (1.0 - 0.22 * t)


class RailGardenArt(QWidget):
    """侧栏底部的通栏小景：三层纸坡、嫩芽、露珠与藏在远坡后的暖阳。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("railArt")
        self.setFixedHeight(int(_ART_HEIGHT))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width = float(self.width())
        height = float(self.height())
        scale = min(width / _ART_WIDTH, height / _ART_HEIGHT)
        painter.translate((width - _ART_WIDTH * scale) / 2.0, height - _ART_HEIGHT * scale)
        painter.scale(scale, scale)
        self._paint_scene(painter)
        painter.end()

    def _paint_scene(self, painter: QPainter) -> None:
        self._draw_sun_glow(painter)
        self._draw_sun(painter)
        self._draw_birds(painter)
        self._draw_mist_ridge(painter)
        self._draw_far_ridge(painter)
        self._draw_valley_mist(painter)
        self._draw_near_mound(painter)
        self._draw_sprout(
            painter,
            base=QPointF(86.0, 167.0),
            stem=(QPointF(83.0, 137.0), QPointF(92.0, 111.0), QPointF(93.0, 91.0)),
            leaves=(
                (QPointF(88.0, 128.0), QPointF(22.0, 97.0), 15.5, 14.8),
                (QPointF(93.0, 94.0), QPointF(132.0, 54.0), 10.0, 12.8),
            ),
            palette=_MAIN_PALETTE,
            base_half=2.6,
            tip_half=1.05,
        )
        self._draw_grass_tufts(painter)
        self._draw_dew(painter, QPointF(60.8, 105.5), 2.7)
        self._draw_sprout(
            painter,
            base=QPointF(152.0, 174.0),
            stem=(QPointF(151.0, 160.0), QPointF(150.0, 150.0), QPointF(148.0, 142.0)),
            leaves=(
                (QPointF(149.5, 154.0), QPointF(128.0, 143.0), 4.2, 5.4),
                (QPointF(148.5, 145.0), QPointF(164.0, 133.0), 3.2, 4.8),
            ),
            palette=_COMPANION_PALETTE,
            base_half=1.15,
            tip_half=0.5,
        )

    @staticmethod
    def _draw_sun_glow(painter: QPainter) -> None:
        glow = QRadialGradient(_SUN_CENTER, 90.0)
        glow.setColorAt(0.0, QColor(217, 119, 6, 36))
        glow.setColorAt(0.5, QColor(217, 119, 6, 14))
        glow.setColorAt(1.0, QColor(217, 119, 6, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(_SUN_CENTER, 90.0, 90.0)

    @staticmethod
    def _draw_sun(painter: QPainter) -> None:
        fill = QRadialGradient(
            QPointF(_SUN_CENTER.x() - 5.0, _SUN_CENTER.y() - 5.0),
            _SUN_RADIUS * 1.6,
        )
        fill.setColorAt(0.0, QColor("#FEF3DC"))
        fill.setColorAt(0.55, QColor("#FAE6BC"))
        fill.setColorAt(1.0, QColor("#F1C885"))
        rim = QPen(QColor(AMBER))
        rim.setWidthF(1.4)
        painter.setPen(rim)
        painter.setBrush(fill)
        painter.drawEllipse(_SUN_CENTER, _SUN_RADIUS, _SUN_RADIUS)

    @staticmethod
    def _draw_birds(painter: QPainter) -> None:
        pen = QPen(QColor(27, 67, 50, 92))
        pen.setWidthF(0.95)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for x, y, span in ((34.0, 52.0, 5.0), (49.0, 42.0, 3.6)):
            bird = QPainterPath(QPointF(x - span, y + span * 0.18))
            bird.quadTo(QPointF(x - span * 0.45, y - span * 0.62), QPointF(x, y))
            bird.quadTo(QPointF(x + span * 0.45, y - span * 0.62), QPointF(x + span, y + span * 0.18))
            painter.drawPath(bird)

    @staticmethod
    def _draw_crest_shadow(
        painter: QPainter,
        crest: QPainterPath,
        layer: QPainterPath,
        *,
        depth: int,
        alpha: int,
    ) -> None:
        """沿山脊内侧叠出柔和阴影，让纸坡像一层层叠放的剪纸。"""
        painter.save()
        painter.setClipPath(layer)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for step in range(1, depth + 1):
            fade = (depth - step + 1) / depth
            pen = QPen(QColor(27, 67, 50, int(alpha * fade**1.7)))
            pen.setWidthF(1.3)
            painter.setPen(pen)
            painter.drawPath(crest.translated(0.0, float(step)))
        painter.restore()

    @staticmethod
    def _draw_mist_ridge(painter: QPainter) -> None:
        path = QPainterPath(QPointF(-4.0, 174.0))
        path.cubicTo(QPointF(40.0, 166.0), QPointF(80.0, 152.0), QPointF(120.0, 142.0))
        path.cubicTo(QPointF(152.0, 134.0), QPointF(184.0, 126.0), QPointF(220.0, 124.0))
        path.lineTo(220.0, 242.0)
        path.lineTo(-4.0, 242.0)
        path.closeSubpath()
        fill = QLinearGradient(0.0, 124.0, 0.0, 236.0)
        fill.setColorAt(0.0, QColor("#F6F4E9"))
        fill.setColorAt(1.0, QColor("#EFF0E3"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPath(path)

    @staticmethod
    def _draw_far_ridge(painter: QPainter) -> None:
        crest = QPainterPath(QPointF(-4.0, 158.0))
        crest.cubicTo(QPointF(34.0, 150.0), QPointF(74.0, 134.0), QPointF(110.0, 110.0))
        crest.cubicTo(QPointF(136.0, 95.0), QPointF(158.0, 84.0), QPointF(182.0, 78.0))
        crest.cubicTo(QPointF(194.0, 75.0), QPointF(206.0, 76.0), QPointF(220.0, 80.0))
        path = QPainterPath(crest)
        path.lineTo(220.0, 242.0)
        path.lineTo(-4.0, 242.0)
        path.closeSubpath()
        fill = QLinearGradient(0.0, 76.0, 0.0, 200.0)
        fill.setColorAt(0.0, QColor("#EBF0E0"))
        fill.setColorAt(1.0, QColor("#DFE9D4"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPath(path)

        # 阳光洒在远坡靠近太阳的一侧
        painter.save()
        painter.setClipPath(path)
        spill = QRadialGradient(_SUN_CENTER, 78.0)
        spill.setColorAt(0.0, QColor(250, 214, 150, 112))
        spill.setColorAt(0.55, QColor(250, 214, 150, 40))
        spill.setColorAt(1.0, QColor(250, 214, 150, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(spill)
        painter.drawEllipse(_SUN_CENTER, 78.0, 78.0)
        painter.restore()

        RailGardenArt._draw_crest_shadow(painter, crest, path, depth=9, alpha=26)
        light = QPen(QColor(216, 227, 205, 200))
        light.setWidthF(0.9)
        painter.setPen(light)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(crest)

    @staticmethod
    def _draw_valley_mist(painter: QPainter) -> None:
        mist = QLinearGradient(0.0, 140.0, 0.0, 202.0)
        mist.setColorAt(0.0, QColor(251, 249, 243, 0))
        mist.setColorAt(0.52, QColor(251, 249, 243, 104))
        mist.setColorAt(1.0, QColor(251, 249, 243, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(mist)
        painter.drawRect(QRectF(0.0, 140.0, 212.0, 62.0))

    @staticmethod
    def _draw_near_mound(painter: QPainter) -> None:
        crest = QPainterPath(QPointF(-4.0, 192.0))
        crest.cubicTo(QPointF(36.0, 166.0), QPointF(86.0, 154.0), QPointF(128.0, 162.0))
        crest.cubicTo(QPointF(158.0, 168.0), QPointF(186.0, 176.0), QPointF(220.0, 170.0))
        path = QPainterPath(crest)
        path.lineTo(220.0, 242.0)
        path.lineTo(-4.0, 242.0)
        path.closeSubpath()
        fill = QLinearGradient(0.0, 154.0, 0.0, 236.0)
        fill.setColorAt(0.0, QColor("#DFEBD7"))
        fill.setColorAt(1.0, QColor("#C6DEBD"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPath(path)

        RailGardenArt._draw_crest_shadow(painter, crest, path, depth=12, alpha=32)
        light = QPen(QColor(ACCENT_LINE))
        light.setColor(QColor(183, 207, 175, 190))
        light.setWidthF(1.0)
        painter.setPen(light)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(crest)

    @staticmethod
    def _draw_sprout(
        painter: QPainter,
        *,
        base: QPointF,
        stem: tuple[QPointF, QPointF, QPointF],
        leaves: tuple[tuple[QPointF, QPointF, float, float], ...],
        palette: tuple,
        base_half: float,
        tip_half: float,
    ) -> None:
        _tapered_stem(
            painter,
            base,
            stem[0],
            stem[1],
            stem[2],
            base_half=base_half,
            tip_half=tip_half,
            color=QColor(palette[4]),
        )
        for leaf_base, leaf_tip, bend, half_width in leaves:
            RailGardenArt._draw_leaf(
                painter,
                base=leaf_base,
                tip=leaf_tip,
                bend=bend,
                half_width=half_width,
                palette=palette,
            )

    @staticmethod
    def _draw_grass_tufts(painter: QPainter) -> None:
        pen = QPen(QColor(74, 133, 107, 150))
        pen.setWidthF(1.15)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for x, y, tip_x, tip_y, bow in (
            (79.0, 166.5, 72.5, 156.5, -1.8),
            (93.5, 166.5, 99.0, 158.0, 1.4),
            (74.5, 169.0, 69.5, 162.5, -1.2),
        ):
            ctrl = QPointF((x + tip_x) / 2.0 + bow, (y + tip_y) / 2.0)
            blade = QPainterPath(QPointF(x, y))
            blade.quadTo(ctrl, QPointF(tip_x, tip_y))
            painter.drawPath(blade)

    @staticmethod
    def _draw_dew(painter: QPainter, center: QPointF, radius: float) -> None:
        body = QRadialGradient(
            QPointF(center.x() - radius * 0.35, center.y() - radius * 0.4),
            radius * 1.7,
        )
        body.setColorAt(0.0, QColor(255, 255, 255, 236))
        body.setColorAt(0.45, QColor(222, 240, 230, 188))
        body.setColorAt(1.0, QColor(143, 194, 168, 168))
        edge = QPen(QColor(17, 50, 37, 110))
        edge.setWidthF(0.5)
        painter.setPen(edge)
        painter.setBrush(body)
        painter.drawEllipse(center, radius, radius)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 220))
        painter.drawEllipse(
            QPointF(center.x() - radius * 0.35, center.y() - radius * 0.4),
            radius * 0.26,
            radius * 0.26,
        )

    @staticmethod
    def _draw_leaf(
        painter: QPainter,
        *,
        base: QPointF,
        tip: QPointF,
        bend: float,
        half_width: float,
        palette: tuple,
    ) -> None:
        root_color, mid_color, tip_color, outline_color, _, vein_main, vein_side = palette
        dx = tip.x() - base.x()
        dy = tip.y() - base.y()
        length = math.hypot(dx, dy) or 1.0
        nx = -dy / length
        ny = dx / length
        ctrl = QPointF(
            (base.x() + tip.x()) / 2.0 + nx * bend,
            (base.y() + tip.y()) / 2.0 + ny * bend,
        )
        spine: list[QPointF] = []
        normals: list[tuple[float, float]] = []
        upper: list[QPointF] = []
        lower: list[QPointF] = []
        for index in range(_STEPS + 1):
            t = index / _STEPS
            point = _bezier_point(base, ctrl, tip, t)
            tx, ty = _bezier_tangent(base, ctrl, tip, t)
            lx, ly = -ty, tx
            width = _leaf_width(half_width, t)
            spine.append(point)
            normals.append((lx, ly))
            upper.append(QPointF(point.x() + lx * width, point.y() + ly * width))
            lower.append(QPointF(point.x() - lx * width, point.y() - ly * width))

        path = QPainterPath(upper[0])
        for point in upper[1:]:
            path.lineTo(point)
        for point in reversed(lower):
            path.lineTo(point)
        path.closeSubpath()

        fill = QLinearGradient(base, tip)
        fill.setColorAt(0.0, QColor(root_color))
        fill.setColorAt(0.55, QColor(mid_color))
        fill.setColorAt(1.0, QColor(tip_color))
        outline = QPen(outline_color)
        outline.setWidthF(0.8)
        outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(outline)
        painter.setBrush(fill)
        painter.drawPath(path)

        # 上缘一条极细的受光边
        sheen = QPainterPath(upper[2])
        for point in upper[3:-3]:
            sheen.lineTo(point)
        sheen_pen = QPen(QColor(226, 243, 231, 70))
        sheen_pen.setWidthF(0.7)
        sheen_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(sheen_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(sheen)

        # 主叶脉沿叶脊到约 88% 处渐收
        vein_end = int(_STEPS * 0.88)
        vein = QPainterPath(spine[0])
        for point in spine[1 : vein_end + 1]:
            vein.lineTo(point)
        vein_pen = QPen(QColor(248, 245, 236, vein_main))
        vein_pen.setWidthF(0.8)
        vein_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        vein_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(vein_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(vein)

        # 三对细侧脉，越靠近叶尖越短、越淡
        for t, reach, fade in ((0.22, 0.62, 1.0), (0.40, 0.58, 0.9), (0.58, 0.50, 0.72)):
            index = int(round(t * _STEPS))
            point = spine[index]
            lx, ly = normals[index]
            tx, ty = ly, -lx
            tip_t = min(0.94, t + 0.17)
            edge_w = _leaf_width(half_width, tip_t) * reach
            step_len = length * 0.17
            for side in (-1.0, 1.0):
                end = QPointF(
                    point.x() + tx * step_len + lx * side * edge_w,
                    point.y() + ty * step_len + ly * side * edge_w,
                )
                branch_ctrl = QPointF(
                    point.x() + lx * side * edge_w * 0.45 + tx * step_len * 0.25,
                    point.y() + ly * side * edge_w * 0.45 + ty * step_len * 0.25,
                )
                branch = QPainterPath(point)
                branch.quadTo(branch_ctrl, end)
                side_pen = QPen(QColor(248, 245, 236, int(vein_side * fade)))
                side_pen.setWidthF(0.55)
                side_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(side_pen)
                painter.drawPath(branch)
