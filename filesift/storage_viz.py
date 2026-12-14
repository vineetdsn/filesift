"""Interactive Sunburst & Ranked Folder Breakdown widgets — Nordic Zen style."""
from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea,
                               QSizePolicy, QToolTip, QVBoxLayout, QWidget)

from . import theme
from .models import human_size
from .scanner import DirNode
from .widgets import Card, PillButton, SquircleBadge

_PALETTE = [
    "#E0A96D",
    "#98C379",
    "#61AFEF",
    "#E06C75",
    "#D99543",
    "#C678DD",
    "#56B6C2",
    "#7C7A89",
]


@dataclass
class _ArcSlice:
    node: DirNode
    inner_r: float
    outer_r: float
    start_deg: float  # Qt degrees (90 = top, negative = clockwise)
    span_deg: float
    color: QColor


class SunburstChart(QWidget):
    """Interactive 2-level concentric Sunburst ring chart with hover and click drill-down."""
    folder_clicked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 320)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._root: DirNode | None = None
        self._slices: list[_ArcSlice] = []
        self._hovered: _ArcSlice | None = None

    def set_tree(self, root: DirNode | None) -> None:
        self._root = root
        self._hovered = None
        self._rebuild_slices()
        self.update()

    def resizeEvent(self, e) -> None:
        self._rebuild_slices()
        super().resizeEvent(e)

    def _rebuild_slices(self) -> None:
        self._slices.clear()
        if not self._root or self._root.size <= 0:
            return
        side = min(float(self.width()), float(self.height()))
        r0 = max(46.0, side * 0.20)
        r1 = max(r0 + 28.0, side * 0.34)
        r2 = max(r1 + 24.0, side * 0.46)

        total = float(self._root.size)
        ang = 90.0
        for idx, child in enumerate(self._root.children):
            if child.size <= 0:
                continue
            span = -(child.size / total) * 360.0
            if abs(span) < 1.2:
                continue
            col = QColor(_PALETTE[idx % len(_PALETTE)])
            self._slices.append(_ArcSlice(child, r0, r1, ang, span, col))

            if child.children and child.size > 0:
                c_ang = ang
                c_total = float(child.size)
                for c_idx, grand in enumerate(child.children):
                    if grand.size <= 0:
                        continue
                    c_span = (grand.size / c_total) * span
                    if abs(c_span) < 1.0:
                        continue
                    c_col = QColor(col)
                    if c_idx % 2 == 1:
                        c_col = c_col.darker(115)
                    else:
                        c_col = c_col.lighter(110)
                    self._slices.append(_ArcSlice(grand, r1 + 3.0, r2, c_ang, c_span, c_col))
                    c_ang += c_span
            ang += span

    def _hit_test(self, pos: QPointF) -> _ArcSlice | None:
        cx, cy = self.width() / 2.0, self.height() / 2.0
        dx = pos.x() - cx
        dy = pos.y() - cy
        dist = math.hypot(dx, dy)
        # Qt angle: 0 = 3 o'clock, 90 = 12 o'clock, counter-clockwise positive
        ang = math.degrees(math.atan2(-dy, dx))
        # Normalize to <= 90 and >= -270 to match our [90, -270) sweep
        if ang > 90.0:
            ang -= 360.0
        for s in self._slices:
            if s.inner_r <= dist <= s.outer_r:
                a_end = s.start_deg + s.span_deg  # span_deg is negative
                if a_end <= ang <= s.start_deg:
                    return s
        return None

    def mouseMoveEvent(self, e) -> None:
        hit = self._hit_test(e.position())
        if hit is not self._hovered:
            self._hovered = hit
            self.update()
        if hit and self._root and self._root.size > 0:
            pct = hit.node.size / self._root.size * 100.0
            tip = f"{hit.node.name}\n{human_size(hit.node.size)} ({pct:.1f}%) • {hit.node.item_count:,} items"
            QToolTip.showText(e.globalPosition().toPoint(), tip, self)
        else:
            QToolTip.hideText()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e) -> None:
        if self._hovered is not None:
            self._hovered = None
            self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            hit = self._hit_test(e.position())
            if hit and hit.node.is_dir:
                self.folder_clicked.emit(hit.node.path)
        super().mousePressEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = theme.current()
        cx, cy = self.width() / 2.0, self.height() / 2.0
        side = min(float(self.width()), float(self.height()))
        r0 = max(46.0, side * 0.20)

        for s in self._slices:
            path = QPainterPath()
            ro = QRectF(cx - s.outer_r, cy - s.outer_r, s.outer_r * 2.0, s.outer_r * 2.0)
            ri = QRectF(cx - s.inner_r, cy - s.inner_r, s.inner_r * 2.0, s.inner_r * 2.0)
            path.arcMoveTo(ro, s.start_deg)
            path.arcTo(ro, s.start_deg, s.span_deg)
            path.arcTo(ri, s.start_deg + s.span_deg, -s.span_deg)
            path.closeSubpath()

            col = QColor(s.color)
            if s is self._hovered:
                col = col.lighter(118)
            p.setBrush(col)
            p.setPen(QPen(QColor(pal.panel), 2.0))
            p.drawPath(path)

        # Center hub
        p.setBrush(QColor(pal.panel))
        p.setPen(QPen(QColor(pal.panel_border), 1.5))
        p.drawEllipse(QPointF(cx, cy), r0 - 4.0, r0 - 4.0)

        active_node = self._hovered.node if self._hovered else self._root
        size_text = human_size(active_node.size) if active_node else "0 B"
        name_text = active_node.name if active_node else "Empty"
        if len(name_text) > 16:
            name_text = name_text[:15] + "…"

        p.setPen(QColor(pal.text))
        f1 = QFont(self.font())
        f1.setPointSize(13)
        f1.setBold(True)
        p.setFont(f1)
        p.drawText(QRectF(cx - r0 + 6, cy - 22, (r0 - 6) * 2, 24),
                   Qt.AlignmentFlag.AlignCenter, size_text)

        p.setPen(QColor(pal.accent))
        f2 = QFont(self.font())
        f2.setPointSize(9)
        f2.setBold(True)
        p.setFont(f2)
        p.drawText(QRectF(cx - r0 + 6, cy + 4, (r0 - 6) * 2, 18),
                   Qt.AlignmentFlag.AlignCenter, name_text)


class RankedFolderRow(QFrame):
    """Ranked folder row with proportional inline usage bar and Open/Scan actions."""
    open_requested = Signal(str)
    scan_requested = Signal(str)

    def __init__(self, node: DirNode, parent_size: int, color_hex: str, parent=None):
        super().__init__(parent)
        self._node = node
        self._ratio = (node.size / parent_size) if parent_size > 0 else 0.0
        self._color_hex = color_hex
        self.setFixedHeight(56)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 6, 14, 6)
        lay.setSpacing(10)

        dot = QLabel("●")
        dot.setStyleSheet(f"color: {color_hex}; font-size: 13px; background: transparent;")
        lay.addWidget(dot)

        col = QVBoxLayout()
        col.setSpacing(1)
        top_h = QHBoxLayout()
        top_h.setSpacing(8)
        name_lbl = QLabel(node.name)
        nf = name_lbl.font()
        nf.setBold(True)
        nf.setPointSize(11)
        name_lbl.setFont(nf)
        top_h.addWidget(name_lbl)

        pct_lbl = QLabel(f"{self._ratio * 100.0:.1f}%")
        pct_lbl.setProperty("kind", "tag-badge")
        top_h.addWidget(pct_lbl)
        top_h.addStretch(1)

        sub_lbl = QLabel(f"{node.item_count:,} items")
        sub_lbl.setProperty("kind", "muted")
        sf = sub_lbl.font()
        sf.setPointSize(9)
        sub_lbl.setFont(sf)

        col.addLayout(top_h)
        col.addWidget(sub_lbl)
        lay.addLayout(col, 1)

        sz_lbl = QLabel(human_size(node.size))
        szf = sz_lbl.font()
        szf.setBold(True)
        szf.setPointSize(11)
        sz_lbl.setFont(szf)
        lay.addWidget(sz_lbl)

        if node.is_dir:
            open_btn = PillButton("Open ›")
            open_btn.setFixedHeight(28)
            open_btn.clicked.connect(lambda: self.open_requested.emit(self._node.path))
            lay.addWidget(open_btn)

            scan_btn = PillButton("Scan")
            scan_btn.setFixedHeight(28)
            scan_btn.clicked.connect(lambda: self.scan_requested.emit(self._node.path))
            lay.addWidget(scan_btn)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = theme.current()
        r = QRectF(0.5, 0.5, float(self.width()) - 1.0, float(self.height()) - 1.0)
        p.setPen(QPen(QColor(pal.panel_border), 1.0))
        p.setBrush(QColor(pal.card_top) if pal.name == "dark" else QColor(pal.panel))
        p.drawRoundedRect(r, 9.0, 9.0)

        fill_col = QColor(self._color_hex)
        fill_col.setAlpha(34 if pal.name == "dark" else 42)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill_col)
        fw = max(12.0, (float(self.width()) - 2.0) * self._ratio)
        p.drawRoundedRect(QRectF(1.0, 1.0, fw, float(self.height()) - 2.0), 8.0, 8.0)


class FolderBreakdownView(QWidget):
    """Interactive Sunburst + Ranked Folder Breakdown drill-down view."""
    back_to_drives = Signal()
    folder_selected = Signal(str)
    scan_folder_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._current_path = ""
        self._show_sunburst = True

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        # Toolbar: Breadcrumb + Mode Toggle + Actions
        bar = QHBoxLayout()
        bar.setSpacing(10)

        back_btn = PillButton("‹ Back to Drives")
        back_btn.setFixedHeight(32)
        back_btn.clicked.connect(self.back_to_drives.emit)
        bar.addWidget(back_btn)

        self._up_btn = PillButton("↑ Up")
        self._up_btn.setFixedHeight(32)
        self._up_btn.clicked.connect(self._go_up)
        bar.addWidget(self._up_btn)

        self._crumb = QLabel("")
        cf = self._crumb.font()
        cf.setBold(True)
        cf.setPointSize(11)
        self._crumb.setFont(cf)
        bar.addWidget(self._crumb, 1)

        self._mode_btn = PillButton("Ranked Only")
        self._mode_btn.setFixedHeight(32)
        self._mode_btn.clicked.connect(self._toggle_mode)
        bar.addWidget(self._mode_btn)

        self._scan_cur_btn = PillButton("Scan Folder", primary=True)
        self._scan_cur_btn.setFixedHeight(32)
        self._scan_cur_btn.clicked.connect(lambda: self.scan_folder_requested.emit(self._current_path))
        bar.addWidget(self._scan_cur_btn)
        root.addLayout(bar)

        # Main Card containing Sunburst (left) + Ranked List (right)
        self._card = Card("panel", self)
        card_lay = QHBoxLayout(self._card)
        card_lay.setContentsMargins(18, 16, 18, 16)
        card_lay.setSpacing(20)

        self._sunburst_wrap = QWidget(self._card)
        self._sunburst_wrap.setStyleSheet("background: transparent;")
        sw_lay = QVBoxLayout(self._sunburst_wrap)
        sw_lay.setContentsMargins(0, 0, 0, 0)
        sw_lay.setSpacing(8)
        s_cap = QLabel("Sunburst Ring View (Hover / Click to Drill Down)")
        s_cap.setProperty("kind", "muted")
        sw_lay.addWidget(s_cap)
        self._sunburst = SunburstChart(self._sunburst_wrap)
        self._sunburst.folder_clicked.connect(self.folder_selected.emit)
        sw_lay.addWidget(self._sunburst, 1)
        card_lay.addWidget(self._sunburst_wrap, 4)

        right_col = QVBoxLayout()
        right_col.setSpacing(8)
        self._list_cap = QLabel("Top Space-Consuming Folders")
        lcf = self._list_cap.font()
        lcf.setBold(True)
        self._list_cap.setFont(lcf)
        right_col.addWidget(self._list_cap)

        scroll = QScrollArea(self._card)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._rows_host = QWidget()
        self._rows_host.setStyleSheet("background: transparent;")
        self._rows_lay = QVBoxLayout(self._rows_host)
        self._rows_lay.setContentsMargins(0, 0, 4, 4)
        self._rows_lay.setSpacing(8)
        scroll.setWidget(self._rows_host)
        right_col.addWidget(scroll, 1)

        card_lay.addLayout(right_col, 6)
        root.addWidget(self._card, 1)

    def _toggle_mode(self) -> None:
        self._show_sunburst = not self._show_sunburst
        self._sunburst_wrap.setVisible(self._show_sunburst)
        self._mode_btn.setText("Ranked Only" if self._show_sunburst else "Show Sunburst")

    def _go_up(self) -> None:
        from pathlib import Path
        p = Path(self._current_path)
        if p.parent != p:
            self.folder_selected.emit(str(p.parent))

    def set_loading(self, path_str: str) -> None:
        self._current_path = path_str
        self._crumb.setText(path_str)
        self._scan_cur_btn.setText(f"Scan {path_str.rstrip(chr(92)) or path_str}")
        from pathlib import Path
        p = Path(path_str)
        self._up_btn.setEnabled(p.parent != p)
        self._sunburst.set_tree(None)
        self._clear_rows()
        lbl = QLabel("Analyzing folder sizes…")
        lbl.setProperty("kind", "muted")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._rows_lay.addWidget(lbl)
        self._rows_lay.addStretch(1)

    def set_tree(self, tree: DirNode) -> None:
        self._current_path = tree.path
        self._crumb.setText(f"{tree.path}  •  {human_size(tree.size)} ({tree.item_count:,} items)")
        self._sunburst.set_tree(tree)
        self._clear_rows()

        if not tree.children:
            lbl = QLabel("No subfolders or files found here.")
            lbl.setProperty("kind", "muted")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._rows_lay.addWidget(lbl)
        else:
            for idx, child in enumerate(tree.children):
                col = _PALETTE[idx % len(_PALETTE)]
                row = RankedFolderRow(child, tree.size, col, parent=self._rows_host)
                row.open_requested.connect(self.folder_selected.emit)
                row.scan_requested.connect(self.scan_folder_requested.emit)
                self._rows_lay.addWidget(row)
                row.show()
        self._rows_lay.addStretch(1)
        self._rows_lay.activate()
        self._rows_host.updateGeometry()

    def _clear_rows(self) -> None:
        while self._rows_lay.count():
            it = self._rows_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
