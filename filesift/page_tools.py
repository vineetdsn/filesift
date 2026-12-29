"""Tools page: Space Hogs (>50 MB) finder and Empty Folders & 0-Byte cleaner."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QHBoxLayout,
                               QLabel, QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import dialogs, fileops, icons, scanner, theme
from .context import AppContext
from .models import FileInfo, human_size
from .widgets import Card, PillButton, SquircleBadge


def _default_roots(ctx: AppContext) -> list[str]:
    roots = ctx.settings.get_list("scan_roots")
    if not roots:
        roots = [
            str(p) for p in (Path.home() / "Pictures", Path.home() / "Downloads")
            if p.exists()
        ]
    return roots


def _open_containing_folder(path: str, is_dir: bool = False) -> None:
    target = path if is_dir else str(Path(path).parent)
    if not os.path.isdir(target):
        return
    try:
        if hasattr(os, "startfile"):
            os.startfile(target)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))
    except OSError:
        QDesktopServices.openUrl(QUrl.fromLocalFile(target))


class _LargeFilesWorker(QThread):
    ready = Signal(list)
    failed = Signal(str)

    def __init__(self, roots: list[str], min_bytes: int, skip_names: list[str], parent=None):
        super().__init__(parent)
        self._roots = list(roots)
        self._min_bytes = min_bytes
        self._skip_names = list(skip_names)
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            files = scanner.find_large_files(
                self._roots,
                min_bytes=self._min_bytes,
                limit=100,
                skip_names=self._skip_names,
                cancel=lambda: self._cancelled,
            )
            if not self._cancelled:
                self.ready.emit(files)
        except Exception as exc:  # noqa: BLE001
            if not self._cancelled:
                self.failed.emit(str(exc))


class _EmptyScanWorker(QThread):
    ready = Signal(list, list)
    failed = Signal(str)

    def __init__(self, roots: list[str], skip_names: list[str], parent=None):
        super().__init__(parent)
        self._roots = list(roots)
        self._skip_names = list(skip_names)
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            empty_dirs, zero_files = scanner.find_empty_and_zero_byte(
                self._roots,
                skip_names=self._skip_names,
                cancel=lambda: self._cancelled,
            )
            if not self._cancelled:
                self.ready.emit(empty_dirs, zero_files)
        except Exception as exc:  # noqa: BLE001
            if not self._cancelled:
                self.failed.emit(str(exc))


class _ToolTabButton(QPushButton):
    """Nordic Zen checkable pill tab with vector glyph."""

    def __init__(self, icon_name: str, text: str, parent=None):
        super().__init__(text, parent)
        self._icon_name = icon_name
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(36)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        f = self.font()
        f.setPointSize(10)
        f.setWeight(QFont.Weight.Medium)
        self.setFont(f)

    def sizeHint(self) -> QSize:
        f = self.font()
        f.setBold(True)
        fm = QFontMetrics(f)
        return QSize(16 + 10 + fm.horizontalAdvance(self.text()) + 36, 36)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        pal = theme.current()
        r = QRectF(0.5, 0.5, float(self.width()) - 1.0, float(self.height()) - 1.0)

        if self.isChecked():
            p.setPen(QPen(QColor(pal.accent), 1.0))
            if pal.name == "light":
                p.setBrush(QColor("#FFF5E8"))
                fg = QColor("#B45309")
                icon_col = pal.accent
            else:
                p.setBrush(QColor("#28211A"))
                fg = QColor(pal.accent)
                icon_col = pal.accent
        elif self.underMouse():
            p.setPen(QPen(QColor(pal.panel_border), 1.0))
            p.setBrush(QColor(pal.nav_hover))
            fg = QColor(pal.text)
            icon_col = pal.text
        else:
            p.setPen(QPen(QColor(pal.panel_border), 1.0))
            p.setBrush(QColor(pal.panel) if pal.name == "light" else QColor(pal.bg))
            fg = QColor(pal.text_muted)
            icon_col = pal.text_muted

        p.drawRoundedRect(r, 8.0, 8.0)

        pm = icons.icon(self._icon_name, icon_col).pixmap(QSize(16, 16))
        f = self.font()
        f.setBold(self.isChecked())
        p.setFont(f)
        fm = p.fontMetrics()
        text_w = fm.horizontalAdvance(self.text())
        total_w = pm.width() + 10 + text_w
        start_x = max(14.0, (float(self.width()) - float(total_w)) / 2.0)
        icon_y = (float(self.height()) - float(pm.height())) / 2.0

        p.drawPixmap(QPointF(start_x, icon_y), pm)
        p.setPen(fg)
        text_r = QRectF(start_x + pm.width() + 10.0, 0.0, float(text_w) + 6.0, float(self.height()))
        p.drawText(text_r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())


class _LargeFileRowCard(Card):
    """Nordic Zen row card for a large space-hog file."""
    open_requested = Signal(str)
    recycle_requested = Signal(str, int)

    def __init__(self, fi: FileInfo, parent=None):
        super().__init__("panel", parent)
        self._fi = fi
        self.setFixedHeight(74)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(14)

        icon_name = "image" if fi.is_image else "file"
        lay.addWidget(SquircleBadge(icon_name, size=38, icon_size=19, parent=self))

        info_col = QVBoxLayout()
        info_col.setSpacing(3)

        top_h = QHBoxLayout()
        top_h.setSpacing(8)
        name_lbl = QLabel(fi.name)
        nf = name_lbl.font()
        nf.setPointSize(12)
        nf.setBold(True)
        name_lbl.setFont(nf)
        top_h.addWidget(name_lbl)

        size_pill = QLabel(human_size(fi.size))
        size_pill.setProperty("kind", "micro-badge")
        top_h.addWidget(size_pill)
        top_h.addStretch(1)

        path_lbl = QLabel(fi.path)
        path_lbl.setProperty("kind", "muted")
        path_lbl.setToolTip(fi.path)

        info_col.addLayout(top_h)
        info_col.addWidget(path_lbl)
        lay.addLayout(info_col, 1)

        open_btn = PillButton("Open")
        open_btn.setFixedHeight(32)
        open_btn.clicked.connect(lambda: self.open_requested.emit(self._fi.path))
        lay.addWidget(open_btn)

        recycle_btn = PillButton("Recycle", danger=True)
        recycle_btn.setFixedHeight(32)
        recycle_btn.clicked.connect(lambda: self.recycle_requested.emit(self._fi.path, self._fi.size))
        lay.addWidget(recycle_btn)


class _EmptyItemRowCard(Card):
    """Nordic Zen row card for an empty directory or zero-byte file."""
    open_requested = Signal(str, bool)

    def __init__(self, path: str, is_dir: bool, parent=None):
        super().__init__("panel", parent)
        self._path = path
        self._is_dir = is_dir
        self.setFixedHeight(68)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(14)

        lay.addWidget(SquircleBadge("folder" if is_dir else "file", size=36, icon_size=18, parent=self))

        info_col = QVBoxLayout()
        info_col.setSpacing(2)

        top_h = QHBoxLayout()
        top_h.setSpacing(8)
        name_lbl = QLabel(Path(path).name or path)
        nf = name_lbl.font()
        nf.setPointSize(11)
        nf.setBold(True)
        name_lbl.setFont(nf)
        top_h.addWidget(name_lbl)

        kind_pill = QLabel("Empty Folder" if is_dir else "0 B File")
        kind_pill.setProperty("kind", "tag-badge")
        top_h.addWidget(kind_pill)
        top_h.addStretch(1)

        path_lbl = QLabel(path)
        path_lbl.setProperty("kind", "muted")
        path_lbl.setToolTip(path)

        info_col.addLayout(top_h)
        info_col.addWidget(path_lbl)
        lay.addLayout(info_col, 1)

        open_btn = PillButton("Open")
        open_btn.setFixedHeight(30)
        open_btn.clicked.connect(lambda: self.open_requested.emit(self._path, self._is_dir))
        lay.addWidget(open_btn)


def _clear_layout(layout: QVBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()


class ToolsPage(QWidget):
    """Utility tools page: Space Hogs (>50 MB) and Empty Folders & 0-Byte."""

    _THRESHOLDS = [
        ("50 MB", 50 * 1024 * 1024),
        ("100 MB", 100 * 1024 * 1024),
        ("500 MB", 500 * 1024 * 1024),
    ]

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._large_worker: _LargeFilesWorker | None = None
        self._empty_worker: _EmptyScanWorker | None = None
        self._large_files: list[FileInfo] = []
        self._empty_dirs: list[str] = []
        self._zero_files: list[FileInfo] = []
        self._large_scanned = False
        self._empty_scanned = False

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(14)

        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 4)
        top_bar.setSpacing(14)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        page_title = QLabel("Storage Tools")
        ptf = page_title.font()
        ptf.setPointSize(21)
        ptf.setWeight(QFont.Weight.DemiBold)
        page_title.setFont(ptf)

        page_desc = QLabel("Find oversized space hogs and safely sweep empty folders or zero-byte clutter.")
        page_desc.setProperty("kind", "muted")

        title_box.addWidget(page_title)
        title_box.addWidget(page_desc)
        top_bar.addLayout(title_box, 1)
        root.addLayout(top_bar)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setProperty("kind", "separator")
        root.addWidget(sep)

        # Two pill tabs
        tab_row = QHBoxLayout()
        tab_row.setSpacing(10)
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)

        self._tab_large = _ToolTabButton("disk", "Space Hogs (>50 MB)", self)
        self._tab_empty = _ToolTabButton("cleanup", "Empty Folders & 0-Byte", self)
        self._tab_large.setChecked(True)
        self._tab_group.addButton(self._tab_large, 0)
        self._tab_group.addButton(self._tab_empty, 1)
        self._tab_group.idClicked.connect(self._on_tab_changed)

        tab_row.addWidget(self._tab_large)
        tab_row.addWidget(self._tab_empty)
        tab_row.addStretch(1)
        root.addLayout(tab_row)

        self._stack = QStackedWidget(self)
        root.addWidget(self._stack, 1)

        self._stack.addWidget(self._build_large_tab())
        self._stack.addWidget(self._build_empty_tab())

        self._render_large_list()
        self._render_empty_list()

    def _build_large_tab(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(12)

        ctrl = Card("content", page)
        cl = QHBoxLayout(ctrl)
        cl.setContentsMargins(16, 12, 16, 12)
        cl.setSpacing(12)

        thresh_lbl = QLabel("Min size:")
        thresh_lbl.setProperty("kind", "muted")
        self._thresh_combo = QComboBox(ctrl)
        for label, bytes_val in self._THRESHOLDS:
            self._thresh_combo.addItem(label, bytes_val)
        self._thresh_combo.currentIndexChanged.connect(self._on_threshold_changed)

        self._large_status = QLabel("Click Scan to find large files across your scan roots.")
        self._large_status.setProperty("kind", "muted")

        self._large_scan_btn = PillButton("Scan Space Hogs", primary=True)
        self._large_scan_btn.setFixedHeight(34)
        self._large_scan_btn.clicked.connect(self.scan_large_files)

        cl.addWidget(thresh_lbl)
        cl.addWidget(self._thresh_combo)
        cl.addWidget(self._large_status, 1)
        cl.addWidget(self._large_scan_btn)
        lay.addWidget(ctrl)

        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._large_host = QWidget()
        self._large_host.setStyleSheet("background: transparent;")
        self._large_lay = QVBoxLayout(self._large_host)
        self._large_lay.setContentsMargins(0, 2, 4, 8)
        self._large_lay.setSpacing(10)

        scroll.setWidget(self._large_host)
        lay.addWidget(scroll, 1)
        return page

    def _build_empty_tab(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(12)

        ctrl = Card("content", page)
        cl = QHBoxLayout(ctrl)
        cl.setContentsMargins(16, 12, 16, 12)
        cl.setSpacing(10)

        self._empty_dir_badge = QLabel("0 empty folders")
        self._empty_dir_badge.setProperty("kind", "micro-badge")
        self._zero_file_badge = QLabel("0 zero-byte files")
        self._zero_file_badge.setProperty("kind", "tag-badge")

        self._empty_status = QLabel("Ready to scan.")
        self._empty_status.setProperty("kind", "muted")

        self._empty_scan_btn = PillButton("Scan")
        self._empty_scan_btn.setFixedHeight(34)
        self._empty_scan_btn.clicked.connect(self.scan_empty_items)

        self._clean_safe_btn = PillButton("Clean All Safe", primary=True)
        self._clean_safe_btn.setFixedHeight(34)
        self._clean_safe_btn.setEnabled(False)
        self._clean_safe_btn.clicked.connect(self._clean_all_safe)

        cl.addWidget(self._empty_dir_badge)
        cl.addWidget(self._zero_file_badge)
        cl.addWidget(self._empty_status, 1)
        cl.addWidget(self._empty_scan_btn)
        cl.addWidget(self._clean_safe_btn)
        lay.addWidget(ctrl)

        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._empty_host = QWidget()
        self._empty_host.setStyleSheet("background: transparent;")
        self._empty_lay = QVBoxLayout(self._empty_host)
        self._empty_lay.setContentsMargins(0, 2, 4, 8)
        self._empty_lay.setSpacing(10)

        scroll.setWidget(self._empty_host)
        lay.addWidget(scroll, 1)
        return page

    def _on_tab_changed(self, idx: int) -> None:
        self._stack.setCurrentIndex(idx)

    def _on_threshold_changed(self) -> None:
        label = self._thresh_combo.currentText()
        self._tab_large.setText(f"Space Hogs (>{label})")
        if self._large_scanned:
            self.scan_large_files()

    def scan_large_files(self) -> None:
        if self._large_worker and self._large_worker.isRunning():
            self._large_worker.cancel()
            self._large_worker.wait(2000)

        roots = _default_roots(self.ctx)
        if not roots:
            self._large_status.setText("No scan roots configured.")
            return

        min_bytes = int(self._thresh_combo.currentData() or (50 * 1024 * 1024))
        skip_names = self.ctx.settings.get_list("custom_skip_names")
        self._large_scan_btn.setEnabled(False)
        self._large_status.setText("Scanning for large files…")

        self._large_worker = _LargeFilesWorker(roots, min_bytes, skip_names, self)
        self._large_worker.ready.connect(self._on_large_ready)
        self._large_worker.failed.connect(self._on_large_failed)
        self._large_worker.start()

    def _on_large_ready(self, files: list[FileInfo]) -> None:
        self._large_scanned = True
        self._large_files = list(files)
        self._large_scan_btn.setEnabled(True)
        self._render_large_list()

    def _on_large_failed(self, msg: str) -> None:
        self._large_scan_btn.setEnabled(True)
        self._large_status.setText(f"Scan error: {msg}")

    def _render_large_list(self) -> None:
        _clear_layout(self._large_lay)
        total_bytes = sum(f.size for f in self._large_files)

        if self._large_scanned:
            self._large_status.setText(
                f"{len(self._large_files)} file{'s' if len(self._large_files) != 1 else ''}"
                f" ({human_size(total_bytes)} total)"
            )

        if not self._large_files:
            empty = Card("panel", self._large_host)
            el = QVBoxLayout(empty)
            el.setContentsMargins(24, 34, 24, 34)
            el.setSpacing(8)
            msg_title = QLabel("No large files found" if self._large_scanned else "Space Hogs Scanner")
            tf = msg_title.font()
            tf.setPointSize(13)
            tf.setBold(True)
            msg_title.setFont(tf)
            msg_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

            sub_txt = (
                f"No files >= {self._thresh_combo.currentText()} were found in your scan roots."
                if self._large_scanned
                else "Scan your configured folders to surface the largest files taking up disk space."
            )
            sub = QLabel(sub_txt)
            sub.setProperty("kind", "muted")
            sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
            el.addWidget(msg_title)
            el.addWidget(sub)
            self._large_lay.addWidget(empty)
        else:
            for fi in self._large_files:
                card = _LargeFileRowCard(fi, self._large_host)
                card.open_requested.connect(lambda p: _open_containing_folder(p, is_dir=False))
                card.recycle_requested.connect(self._on_recycle_large)
                self._large_lay.addWidget(card)

        self._large_lay.addStretch(1)

    def _on_recycle_large(self, path: str, size: int) -> None:
        done, errors = fileops.trash_files([path])
        if done:
            self.ctx.history.add_cleanup("Space Hogs Recycle", done, size)
            self._large_files = [f for f in self._large_files if f.path not in done]
            self._render_large_list()
        if errors:
            dialogs.message(self, "Recycle Error", fileops.error_dialog_text(errors))

    def scan_empty_items(self) -> None:
        if self._empty_worker and self._empty_worker.isRunning():
            self._empty_worker.cancel()
            self._empty_worker.wait(2000)

        roots = _default_roots(self.ctx)
        if not roots:
            self._empty_status.setText("No scan roots configured.")
            return

        skip_names = self.ctx.settings.get_list("custom_skip_names")
        self._empty_scan_btn.setEnabled(False)
        self._clean_safe_btn.setEnabled(False)
        self._empty_status.setText("Scanning for empty folders & 0-byte files…")

        self._empty_worker = _EmptyScanWorker(roots, skip_names, self)
        self._empty_worker.ready.connect(self._on_empty_ready)
        self._empty_worker.failed.connect(self._on_empty_failed)
        self._empty_worker.start()

    def _on_empty_ready(self, empty_dirs: list[str], zero_files: list[FileInfo]) -> None:
        self._empty_scanned = True
        self._empty_dirs = list(empty_dirs)
        self._zero_files = list(zero_files)
        self._empty_scan_btn.setEnabled(True)
        self._render_empty_list()

    def _on_empty_failed(self, msg: str) -> None:
        self._empty_scan_btn.setEnabled(True)
        self._empty_status.setText(f"Scan error: {msg}")

    def _render_empty_list(self) -> None:
        _clear_layout(self._empty_lay)
        n_dirs = len(self._empty_dirs)
        n_files = len(self._zero_files)
        self._empty_dir_badge.setText(f"{n_dirs} empty folder{'s' if n_dirs != 1 else ''}")
        self._zero_file_badge.setText(f"{n_files} zero-byte file{'s' if n_files != 1 else ''}")
        self._clean_safe_btn.setEnabled(bool(n_dirs or n_files))

        if self._empty_scanned:
            self._empty_status.setText(f"{n_dirs + n_files} item{'s' if (n_dirs + n_files) != 1 else ''} detected")

        if not n_dirs and not n_files:
            empty = Card("panel", self._empty_host)
            el = QVBoxLayout(empty)
            el.setContentsMargins(24, 34, 24, 34)
            el.setSpacing(8)
            msg_title = QLabel("All clean!" if self._empty_scanned else "Empty Folders & 0-Byte Scanner")
            tf = msg_title.font()
            tf.setPointSize(13)
            tf.setBold(True)
            msg_title.setFont(tf)
            msg_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

            sub_txt = (
                "No empty folders or zero-byte files were found in your scan roots."
                if self._empty_scanned
                else "Scan your folders to detect empty directories and 0-byte leftover files."
            )
            sub = QLabel(sub_txt)
            sub.setProperty("kind", "muted")
            sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
            el.addWidget(msg_title)
            el.addWidget(sub)
            self._empty_lay.addWidget(empty)
        else:
            for d in self._empty_dirs:
                card = _EmptyItemRowCard(d, is_dir=True, parent=self._empty_host)
                card.open_requested.connect(lambda p, is_d: _open_containing_folder(p, is_dir=is_d))
                self._empty_lay.addWidget(card)
            for fi in self._zero_files:
                card = _EmptyItemRowCard(fi.path, is_dir=False, parent=self._empty_host)
                card.open_requested.connect(lambda p, is_d: _open_containing_folder(p, is_dir=is_d))
                self._empty_lay.addWidget(card)

        self._empty_lay.addStretch(1)

    def _clean_all_safe(self) -> None:
        n_dirs = len(self._empty_dirs)
        n_files = len(self._zero_files)
        if not n_dirs and not n_files:
            return

        msg = (
            f"Move {n_files} zero-byte file{'s' if n_files != 1 else ''} to the Recycle Bin "
            f"and remove {n_dirs} empty folder{'s' if n_dirs != 1 else ''}?"
        )
        if not dialogs.confirm(self, "Clean Empty Folders & 0-Byte", msg, ok_text="Clean All Safe"):
            return

        trashed_done, errors = fileops.trash_files([f.path for f in self._zero_files])
        trashed_set = set(trashed_done)
        self._zero_files = [f for f in self._zero_files if f.path not in trashed_set]

        removed_dirs: list[str] = []
        remaining_dirs: list[str] = []
        for d in self._empty_dirs:
            try:
                os.rmdir(d)
                removed_dirs.append(d)
            except OSError as exc:
                errors.append(f"{Path(d).name or d}: {exc}")
                remaining_dirs.append(d)
        self._empty_dirs = remaining_dirs

        cleaned_paths = list(trashed_done) + removed_dirs
        if cleaned_paths:
            self.ctx.history.add_cleanup("Empty & Zero-Byte Clean", cleaned_paths, 0)

        self._render_empty_list()
        if errors:
            dialogs.message(self, "Cleanup Partial Errors", fileops.error_dialog_text(errors))

    def stop_workers(self) -> None:
        if self._large_worker and self._large_worker.isRunning():
            self._large_worker.cancel()
            self._large_worker.wait(3000)
        if self._empty_worker and self._empty_worker.isRunning():
            self._empty_worker.cancel()
            self._empty_worker.wait(3000)
