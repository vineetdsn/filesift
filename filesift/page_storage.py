"""Storage & Drives page: live drive detection and disk capacity visualizer."""
from __future__ import annotations

import ctypes
import os
import shutil
import string
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from . import icons, scanner, theme
from .context import AppContext
from .models import human_size
from .storage_viz import FolderBreakdownView
from .widgets import Card, PillButton, SquircleBadge, StorageGauge


class _TreeWorker(QThread):
    """Background worker for analyze_folder_tree."""
    ready = Signal(object)

    def __init__(self, path_str: str, parent=None):
        super().__init__(parent)
        self._path = path_str
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        tree = scanner.analyze_folder_tree(
            self._path,
            max_depth=2,
            max_children=12,
            cancel=lambda: self._cancelled,
        )
        if not self._cancelled:
            self.ready.emit(tree)


@dataclass(frozen=True)
class DriveInfo:
    root: str
    label: str
    kind: str
    total: int
    used: int
    free: int


_DRIVE_TYPES = {
    2: "Removable Drive",
    3: "Local Fixed Disk",
    4: "Network Drive",
    5: "Optical Drive",
    6: "RAM Disk",
}


def detect_drives() -> list[DriveInfo]:
    """Return mounted local/removable drives with disk usage statistics."""
    drives: list[DriveInfo] = []
    if os.name == "nt":
        try:
            mask = ctypes.windll.kernel32.GetLogicalDrives()
        except Exception:
            mask = 0
        candidates = [
            f"{letter}:\\"
            for idx, letter in enumerate(string.ascii_uppercase)
            if mask & (1 << idx)
        ]
        if not candidates:
            candidates = [f"{l}:\\" for l in string.ascii_uppercase if os.path.exists(f"{l}:\\")]

        for root in candidates:
            try:
                dtype = ctypes.windll.kernel32.GetDriveTypeW(root)
            except Exception:
                dtype = 3
            if dtype in (0, 1, 5):  # unknown / no root / CD-ROM
                continue
            try:
                usage = shutil.disk_usage(root)
            except OSError:
                continue
            vol_buf = ctypes.create_unicode_buffer(256)
            try:
                ctypes.windll.kernel32.GetVolumeInformationW(
                    root, vol_buf, len(vol_buf), None, None, None, None, 0
                )
                vol_name = vol_buf.value.strip()
            except Exception:
                vol_name = ""
            kind = _DRIVE_TYPES.get(dtype, "Storage Volume")
            label = vol_name or kind
            drives.append(DriveInfo(
                root=root,
                label=label,
                kind=kind,
                total=usage.total,
                used=usage.used,
                free=usage.free,
            ))
    else:
        root = Path.home().anchor or "/"
        try:
            usage = shutil.disk_usage(root)
            drives.append(DriveInfo(
                root=root,
                label="System Volume",
                kind="Local Disk",
                total=usage.total,
                used=usage.used,
                free=usage.free,
            ))
        except OSError:
            pass
    return drives


class _SummaryMetricCard(Card):
    """Compact bento metric card for storage totals with semantic color coding."""

    def __init__(self, icon_name: str, title: str, value: str, role: str = "", parent=None):
        super().__init__("content", parent)
        self._role = role
        self.setFixedHeight(98)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(SquircleBadge(icon_name, size=28, icon_size=15, parent=self))
        t_lbl = QLabel(title)
        t_lbl.setProperty("kind", "bento-title")
        top.addWidget(t_lbl)
        top.addStretch(1)
        lay.addLayout(top)

        self._val = QLabel(value)
        vf = self._val.font()
        vf.setPointSize(19)
        vf.setWeight(QFont.Weight.DemiBold)
        self._val.setFont(vf)
        self._val.setProperty("kind", "bento-stat")
        lay.addWidget(self._val)
        self._apply_role_color()

    def _apply_role_color(self) -> None:
        pal = theme.current()
        is_light = pal.name == "light"
        if self._role == "used":
            col = "#D97706" if is_light else "#E0A96D"
        elif self._role == "free":
            col = "#16A34A" if is_light else "#98C379"
        elif self._role == "total":
            col = "#2563EB" if is_light else "#61AFEF"
        else:
            col = pal.text
        self._val.setStyleSheet(f"color: {col}; font-weight: 600;")

    def set_value(self, value: str) -> None:
        self._val.setText(value)
        self._apply_role_color()


class DriveUsageCard(Card):
    """Nordic Zen card displaying a single drive's capacity, gauge, and scan actions."""
    add_target_requested = Signal(str)
    scan_drive_requested = Signal(str)
    explore_requested = Signal(str)

    def __init__(self, info: DriveInfo, is_targeted: bool = False, parent=None):
        super().__init__("panel", parent)
        self._info = info
        self.setFixedHeight(104)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(12)

        icon_name = "disk" if info.kind == "Local Fixed Disk" else "folder"
        top_row.addWidget(SquircleBadge(icon_name, size=40, icon_size=20, parent=self))

        info_col = QVBoxLayout()
        info_col.setSpacing(2)

        title_h = QHBoxLayout()
        title_h.setSpacing(8)
        clean_root = info.root.rstrip("\\/")
        title_lbl = QLabel(f"{info.label} ({clean_root})")
        tf = title_lbl.font()
        tf.setPointSize(13)
        tf.setBold(True)
        title_lbl.setFont(tf)
        title_h.addWidget(title_lbl)

        kind_pill = QLabel(info.kind)
        kind_pill.setProperty("kind", "tag-badge")
        title_h.addWidget(kind_pill)

        if is_targeted:
            active_pill = QLabel("● Active Target")
            active_pill.setProperty("kind", "micro-badge")
            title_h.addWidget(active_pill)

        title_h.addStretch(1)

        pct = (info.used / info.total * 100.0) if info.total > 0 else 0.0
        is_light = theme.current().name == "light"
        used_col = "#D97706" if is_light else "#E0A96D"
        free_col = "#16A34A" if is_light else "#98C379"
        tot_col = "#2563EB" if is_light else "#61AFEF"

        stats_h = QHBoxLayout()
        stats_h.setSpacing(14)
        for col_hex, txt in (
            (used_col, f"● Used: {human_size(info.used)} ({pct:.0f}%)"),
            (free_col, f"● Free: {human_size(info.free)}"),
            (tot_col, f"● Total: {human_size(info.total)}"),
        ):
            lbl = QLabel(txt)
            lbl.setStyleSheet(f"color: {col_hex}; font-size: 11px; font-weight: 600;")
            stats_h.addWidget(lbl)
        stats_h.addStretch(1)

        info_col.addLayout(title_h)
        info_col.addLayout(stats_h)
        top_row.addLayout(info_col, 1)

        explore_btn = PillButton("Sunburst ›")
        explore_btn.setToolTip("Open Hybrid Sunburst & Ranked Folder Breakdown")
        explore_btn.setFixedHeight(32)
        explore_btn.clicked.connect(lambda: self.explore_requested.emit(self._info.root))
        top_row.addWidget(explore_btn)

        add_btn = PillButton("In Targets" if is_targeted else "+ Add Target")
        add_btn.setFixedHeight(32)
        add_btn.setEnabled(not is_targeted)
        add_btn.clicked.connect(lambda: self.add_target_requested.emit(self._info.root))
        top_row.addWidget(add_btn)

        scan_btn = PillButton("Scan Drive", primary=True)
        scan_btn.setFixedHeight(32)
        scan_btn.clicked.connect(lambda: self.scan_drive_requested.emit(self._info.root))
        top_row.addWidget(scan_btn)

        lay.addLayout(top_row)

        gauge = StorageGauge(self)
        used_ratio = (info.used / info.total) if info.total > 0 else 0.5
        gauge.set_ratios([
            used_ratio * 0.45,
            used_ratio * 0.28,
            used_ratio * 0.17,
            used_ratio * 0.10,
        ])
        lay.addWidget(gauge)


class StoragePage(QWidget):
    """Dedicated Storage & Drives overview page."""
    add_target_requested = Signal(str)
    scan_drive_requested = Signal(str)

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._tree_worker: _TreeWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(14)

        # Header
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 4)
        top_bar.setSpacing(14)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        page_title = QLabel("Storage & Drives")
        ptf = page_title.font()
        ptf.setPointSize(21)
        ptf.setWeight(QFont.Weight.DemiBold)
        page_title.setFont(ptf)

        page_desc = QLabel("Inspect connected drives, explore folder space usage, and launch volume scans.")
        page_desc.setProperty("kind", "muted")

        title_box.addWidget(page_title)
        title_box.addWidget(page_desc)
        top_bar.addLayout(title_box, 1)

        refresh_btn = PillButton("Refresh Drives")
        refresh_btn.setFixedHeight(36)
        refresh_btn.clicked.connect(self.refresh)
        top_bar.addWidget(refresh_btn)

        self._hybrid_btn = PillButton("Hybrid Diagram", primary=True)
        self._hybrid_btn.setFixedHeight(36)
        self._hybrid_btn.setToolTip("Open Sunburst + Ranked Folder Breakdown for primary drive")
        self._hybrid_btn.clicked.connect(self._open_primary_breakdown)
        top_bar.addWidget(self._hybrid_btn)
        root.addLayout(top_bar)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setProperty("kind", "separator")
        root.addWidget(sep)

        self._stack = QStackedWidget(self)
        root.addWidget(self._stack, 1)

        # Page 0: Drives Overview
        drives_page = QWidget()
        dp_lay = QVBoxLayout(drives_page)
        dp_lay.setContentsMargins(0, 0, 0, 0)
        dp_lay.setSpacing(14)

        summary_row = QHBoxLayout()
        summary_row.setSpacing(14)
        self._card_count = _SummaryMetricCard("disk", "Connected Drives", "0", "", self)
        self._card_total = _SummaryMetricCard("cards", "Total Capacity", "0 B", "total", self)
        self._card_used = _SummaryMetricCard("scan", "Used Storage", "0 B", "used", self)
        self._card_free = _SummaryMetricCard("shield", "Available Free", "0 B", "free", self)
        for c in (self._card_count, self._card_total, self._card_used, self._card_free):
            summary_row.addWidget(c)
        dp_lay.addLayout(summary_row)

        scroll = QScrollArea(drives_page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._list_host = QWidget()
        self._list_host.setStyleSheet("background: transparent;")
        self._list_lay = QVBoxLayout(self._list_host)
        self._list_lay.setContentsMargins(0, 2, 4, 8)
        self._list_lay.setSpacing(12)

        scroll.setWidget(self._list_host)
        dp_lay.addWidget(scroll, 1)
        self._stack.addWidget(drives_page)

        # Page 1: Interactive Folder Breakdown (Sunburst + Ranked Bars)
        self._breakdown = FolderBreakdownView(self)
        self._breakdown.back_to_drives.connect(lambda: self._stack.setCurrentIndex(0))
        self._breakdown.folder_selected.connect(self.explore_folder)
        self._breakdown.scan_folder_requested.connect(self.scan_drive_requested.emit)
        self._stack.addWidget(self._breakdown)

        self.refresh()

    def _open_primary_breakdown(self) -> None:
        drives = detect_drives()
        if drives:
            self.explore_folder(drives[0].root)

    def stop_workers(self) -> None:
        if self._tree_worker and self._tree_worker.isRunning():
            self._tree_worker.cancel()
            self._tree_worker.wait(2000)

    def explore_folder(self, path_str: str) -> None:
        if not path_str:
            return
        self.stop_workers()
        self._stack.setCurrentIndex(1)
        self._breakdown.set_loading(path_str)
        self._tree_worker = _TreeWorker(path_str, self)
        self._tree_worker.ready.connect(self._breakdown.set_tree)
        self._tree_worker.start()

    def refresh(self) -> None:
        while self._list_lay.count():
            item = self._list_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        drives = detect_drives()
        saved_roots = {r.rstrip("\\/").lower() for r in self.ctx.settings.get_list("scan_roots")}

        total_b = sum(d.total for d in drives)
        used_b = sum(d.used for d in drives)
        free_b = sum(d.free for d in drives)

        self._card_count.set_value(str(len(drives)))
        self._card_total.set_value(human_size(total_b))
        self._card_used.set_value(human_size(used_b))
        self._card_free.set_value(human_size(free_b))

        if not drives:
            empty = Card("panel", self)
            el = QVBoxLayout(empty)
            el.setContentsMargins(24, 32, 24, 32)
            lbl = QLabel("No mounted storage drives detected.")
            lbl.setProperty("kind", "muted")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            el.addWidget(lbl)
            self._list_lay.addWidget(empty)
        else:
            for d in drives:
                is_targeted = d.root.rstrip("\\/").lower() in saved_roots
                card = DriveUsageCard(d, is_targeted=is_targeted, parent=self._list_host)
                card.add_target_requested.connect(self.add_target_requested.emit)
                card.scan_drive_requested.connect(self.scan_drive_requested.emit)
                card.explore_requested.connect(self.explore_folder)
                self._list_lay.addWidget(card)

        self._list_lay.addStretch(1)
