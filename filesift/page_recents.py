"""Recents page: scan history log and quick re-scan actions."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .context import AppContext
from .models import human_size
from .widgets import Card, PillButton, SquircleBadge


class _RecentsMetricCard(Card):
    """Compact bento metric card for scan history totals."""

    def __init__(self, icon_name: str, title: str, value: str, parent=None):
        super().__init__("content", parent)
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

    def set_value(self, value: str) -> None:
        self._val.setText(value)


class RecentScanCard(Card):
    """Nordic Zen card representing one completed scan run."""
    rescan_requested = Signal(list)

    def __init__(self, entry: dict, parent=None):
        super().__init__("panel", parent)
        self._roots = list(entry.get("roots") or [])
        self.setFixedHeight(78)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(14)

        lay.addWidget(SquircleBadge("scan", size=40, icon_size=20, parent=self))

        info_col = QVBoxLayout()
        info_col.setSpacing(3)

        top_h = QHBoxLayout()
        top_h.setSpacing(8)
        names = [Path(r).name or r for r in self._roots]
        title_str = ", ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "")
        title_lbl = QLabel(title_str or "Custom Scan")
        tf = title_lbl.font()
        tf.setPointSize(12)
        tf.setBold(True)
        title_lbl.setFont(tf)
        top_h.addWidget(title_lbl)

        reclaim_pill = QLabel(f"{human_size(entry.get('reclaimable', 0))} reclaimable")
        reclaim_pill.setProperty("kind", "micro-badge")
        top_h.addWidget(reclaim_pill)

        groups_pill = QLabel(f"{entry.get('groups_count', 0)} dup groups")
        groups_pill.setProperty("kind", "tag-badge")
        top_h.addWidget(groups_pill)

        files_pill = QLabel(f"{entry.get('files', 0)} files")
        files_pill.setProperty("kind", "tag-badge")
        top_h.addWidget(files_pill)
        top_h.addStretch(1)

        ts_val = float(entry.get("ts") or 0.0)
        when = datetime.fromtimestamp(ts_val).strftime("%d %b %Y, %I:%M %p") if ts_val else "Recently"
        sub_lbl = QLabel(f"{when}  •  {', '.join(self._roots)}")
        sub_lbl.setProperty("kind", "muted")

        info_col.addLayout(top_h)
        info_col.addWidget(sub_lbl)
        lay.addLayout(info_col, 1)

        rescan_btn = PillButton("Rescan")
        rescan_btn.setFixedHeight(32)
        rescan_btn.setEnabled(bool(self._roots))
        rescan_btn.clicked.connect(lambda: self.rescan_requested.emit(self._roots))
        lay.addWidget(rescan_btn)


class CleanupLogCard(Card):
    """Nordic Zen card representing one cleanup audit log entry."""

    def __init__(self, entry: dict, parent=None):
        super().__init__("panel", parent)
        self.setFixedHeight(78)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(14)

        lay.addWidget(SquircleBadge("cleanup", size=40, icon_size=20, parent=self))

        info_col = QVBoxLayout()
        info_col.setSpacing(3)

        top_h = QHBoxLayout()
        top_h.setSpacing(8)
        action_lbl = QLabel(entry.get("action") or "Cleanup Action")
        af = action_lbl.font()
        af.setPointSize(12)
        af.setBold(True)
        action_lbl.setFont(af)
        top_h.addWidget(action_lbl)

        freed = int(entry.get("total_bytes") or 0)
        freed_pill = QLabel(f"{human_size(freed)} freed")
        freed_pill.setProperty("kind", "micro-badge")
        top_h.addWidget(freed_pill)

        count = int(entry.get("file_count") or 0)
        count_pill = QLabel(f"{count} item{'s' if count != 1 else ''}")
        count_pill.setProperty("kind", "tag-badge")
        top_h.addWidget(count_pill)
        top_h.addStretch(1)

        ts_val = float(entry.get("ts") or 0.0)
        when = datetime.fromtimestamp(ts_val).strftime("%d %b %Y, %I:%M %p") if ts_val else "Recently"
        samples = [str(p) for p in (entry.get("sample_paths") or [])]
        sample_names = [Path(p).name or p for p in samples[:3]]
        sample_str = ", ".join(sample_names)
        if len(samples) > 3:
            sample_str += f" +{len(samples) - 3}"
        sub_text = f"{when}  •  {sample_str}" if sample_str else when

        sub_lbl = QLabel(sub_text)
        sub_lbl.setProperty("kind", "muted")
        if samples:
            sub_lbl.setToolTip("\n".join(samples))

        info_col.addLayout(top_h)
        info_col.addWidget(sub_lbl)
        lay.addLayout(info_col, 1)


class RecentsPage(QWidget):
    """Dedicated Recent Scans history page."""
    rescan_requested = Signal(list)
    new_scan_requested = Signal()

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(14)

        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 4)
        top_bar.setSpacing(14)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        page_title = QLabel("Recent Scans")
        ptf = page_title.font()
        ptf.setPointSize(21)
        ptf.setWeight(QFont.Weight.DemiBold)
        page_title.setFont(ptf)

        page_desc = QLabel("History of completed directory sifts, duplicate groups, and reclaimable space.")
        page_desc.setProperty("kind", "muted")

        title_box.addWidget(page_title)
        title_box.addWidget(page_desc)
        top_bar.addLayout(title_box, 1)

        self._clear_btn = PillButton("Clear History")
        self._clear_btn.setFixedHeight(36)
        self._clear_btn.clicked.connect(self._clear_history)
        top_bar.addWidget(self._clear_btn)
        root.addLayout(top_bar)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setProperty("kind", "separator")
        root.addWidget(sep)

        summary_row = QHBoxLayout()
        summary_row.setSpacing(14)
        self._card_scans = _RecentsMetricCard("scan", "Completed Scans", "0", self)
        self._card_files = _RecentsMetricCard("file", "Files Analyzed", "0", self)
        self._card_reclaim = _RecentsMetricCard("duplicates", "Reclaimable Found", "0 B", self)
        for c in (self._card_scans, self._card_files, self._card_reclaim):
            summary_row.addWidget(c)
        root.addLayout(summary_row)

        tab_row = QHBoxLayout()
        tab_row.setSpacing(10)
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)

        self._tab_scans = PillButton("Scan History")
        self._tab_scans.setCheckable(True)
        self._tab_scans.setChecked(True)
        self._tab_scans.setFixedHeight(34)

        self._tab_cleanups = PillButton("Cleanup Audit Log")
        self._tab_cleanups.setCheckable(True)
        self._tab_cleanups.setFixedHeight(34)

        self._tab_group.addButton(self._tab_scans, 0)
        self._tab_group.addButton(self._tab_cleanups, 1)
        self._tab_group.idClicked.connect(lambda _id: self.refresh())

        tab_row.addWidget(self._tab_scans)
        tab_row.addWidget(self._tab_cleanups)
        tab_row.addStretch(1)
        root.addLayout(tab_row)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._list_host = QWidget()
        self._list_host.setStyleSheet("background: transparent;")
        self._list_lay = QVBoxLayout(self._list_host)
        self._list_lay.setContentsMargins(0, 2, 4, 8)
        self._list_lay.setSpacing(10)

        scroll.setWidget(self._list_host)
        root.addWidget(scroll, 1)

        self.refresh()

    def _clear_history(self) -> None:
        if self._tab_group.checkedId() == 1:
            self.ctx.history.clear_cleanups()
        else:
            self.ctx.history.clear()
        self.refresh()

    def refresh(self) -> None:
        while self._list_lay.count():
            item = self._list_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        entries = self.ctx.history.recent_scans()
        cleanups = self.ctx.history.recent_cleanups()
        show_cleanups = self._tab_group.checkedId() == 1

        self._card_scans.set_value(str(len(entries)))
        self._card_files.set_value(f"{sum(e['files'] for e in entries):,}")
        self._card_reclaim.set_value(human_size(sum(e["reclaimable"] for e in entries)))

        if show_cleanups:
            self._clear_btn.setText("Clear Log")
            self._clear_btn.setEnabled(bool(cleanups))
            if not cleanups:
                empty = Card("panel", self)
                el = QVBoxLayout(empty)
                el.setContentsMargins(24, 36, 24, 36)
                el.setSpacing(10)

                title = QLabel("No cleanup actions logged yet")
                tf = title.font()
                tf.setPointSize(14)
                tf.setBold(True)
                title.setFont(tf)
                title.setAlignment(Qt.AlignmentFlag.AlignCenter)

                sub = QLabel("Actions from Duplicates, Cleanup, and Storage Tools will be recorded here.")
                sub.setProperty("kind", "muted")
                sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

                el.addWidget(title)
                el.addWidget(sub)
                self._list_lay.addWidget(empty)
            else:
                for c in cleanups:
                    card = CleanupLogCard(c, self._list_host)
                    self._list_lay.addWidget(card)
        else:
            self._clear_btn.setText("Clear History")
            self._clear_btn.setEnabled(bool(entries))
            if not entries:
                empty = Card("panel", self)
                el = QVBoxLayout(empty)
                el.setContentsMargins(24, 36, 24, 36)
                el.setSpacing(10)

                title = QLabel("No scan history yet")
                tf = title.font()
                tf.setPointSize(14)
                tf.setBold(True)
                title.setFont(tf)
                title.setAlignment(Qt.AlignmentFlag.AlignCenter)

                sub = QLabel("Run a scan from File cards or Storage & Drives to record results here.")
                sub.setProperty("kind", "muted")
                sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

                go_btn = PillButton("Go to File Cards →", primary=True)
                go_btn.setFixedHeight(36)
                go_btn.clicked.connect(self.new_scan_requested.emit)

                btn_row = QHBoxLayout()
                btn_row.addStretch(1)
                btn_row.addWidget(go_btn)
                btn_row.addStretch(1)

                el.addWidget(title)
                el.addWidget(sub)
                el.addLayout(btn_row)
                self._list_lay.addWidget(empty)
            else:
                for e in entries:
                    card = RecentScanCard(e, self._list_host)
                    card.rescan_requested.connect(self.rescan_requested.emit)
                    self._list_lay.addWidget(card)

        self._list_lay.addStretch(1)
