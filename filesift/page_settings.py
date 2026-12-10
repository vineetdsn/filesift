"""Settings page: appearance, cache management, exclusions, and engine status."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QScrollArea, QVBoxLayout, QWidget)

from . import scanner, store, textextract, theme
from .context import AppContext
from .widgets import Card, ListRow, PillButton, SquircleBadge


class SettingsPage(QWidget):
    """Dedicated Settings page in Nordic Zen style."""
    theme_changed = Signal(str)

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
        page_title = QLabel("Settings")
        ptf = page_title.font()
        ptf.setPointSize(21)
        ptf.setWeight(QFont.Weight.DemiBold)
        page_title.setFont(ptf)

        page_desc = QLabel("Configure theme preferences, vault location, exclusions, and local feature cache.")
        page_desc.setProperty("kind", "muted")

        title_box.addWidget(page_title)
        title_box.addWidget(page_desc)
        top_bar.addLayout(title_box, 1)
        root.addLayout(top_bar)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setProperty("kind", "separator")
        root.addWidget(sep)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        body = QWidget()
        body.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 2, 4, 12)
        lay.setSpacing(14)

        # 1. Appearance & Vault Card
        app_card = Card("panel", body)
        ac_lay = QVBoxLayout(app_card)
        ac_lay.setContentsMargins(18, 16, 18, 16)
        ac_lay.setSpacing(12)
        ac_lay.addWidget(self._section_header("cards", "Appearance & Isolation Vault"))

        theme_row = ListRow(
            "cards",
            "Interface Theme",
            "Switch between Nordic Zen Dark Charcoal and Warm Alabaster Light mode.",
        )
        theme_btns = QWidget()
        tb_lay = QHBoxLayout(theme_btns)
        tb_lay.setContentsMargins(0, 0, 0, 0)
        tb_lay.setSpacing(8)
        self._btn_light = PillButton("Light")
        self._btn_dark = PillButton("Dark")
        self._btn_light.setFixedHeight(32)
        self._btn_dark.setFixedHeight(32)
        self._btn_light.clicked.connect(lambda: self._select_theme("light"))
        self._btn_dark.clicked.connect(lambda: self._select_theme("dark"))
        tb_lay.addWidget(self._btn_light)
        tb_lay.addWidget(self._btn_dark)
        theme_row.set_trailing(theme_btns)
        ac_lay.addWidget(theme_row)

        self._vault_row = ListRow(
            "shield",
            "Safe Isolation Vault Folder",
            str(self.ctx.settings.vault_dir),
        )
        change_vault = PillButton("Change…")
        change_vault.setFixedHeight(32)
        change_vault.clicked.connect(self._pick_vault)
        self._vault_row.set_trailing(change_vault)
        ac_lay.addWidget(self._vault_row)
        lay.addWidget(app_card)

        # 2. Scanner Exclusions Card
        excl_card = Card("panel", body)
        ex_lay = QVBoxLayout(excl_card)
        ex_lay.setContentsMargins(18, 16, 18, 16)
        ex_lay.setSpacing(10)
        ex_lay.addWidget(self._section_header("folder", "Scanner Exclusions"))

        sys_lbl = QLabel(
            "Built-in system exclusions: " + ", ".join(sorted(scanner.SKIP_DIR_NAMES))
        )
        sys_lbl.setProperty("kind", "muted")
        sys_lbl.setWordWrap(True)
        ex_lay.addWidget(sys_lbl)

        custom_row = QHBoxLayout()
        custom_row.setSpacing(8)
        self._skip_input = QLineEdit()
        self._skip_input.setPlaceholderText("Add custom folder names to skip (comma-separated, e.g. build, dist)")
        self._skip_input.setText(", ".join(self.ctx.settings.get_list("custom_skip_names")))
        save_skip = PillButton("Save Exclusions")
        save_skip.setFixedHeight(34)
        save_skip.clicked.connect(self._save_exclusions)
        custom_row.addWidget(self._skip_input, 1)
        custom_row.addWidget(save_skip)
        ex_lay.addLayout(custom_row)

        self._excl_status = QLabel("")
        self._excl_status.setProperty("kind", "muted")
        ex_lay.addWidget(self._excl_status)
        lay.addWidget(excl_card)

        # 3. Feature Cache & Engines Card
        sys_card = Card("panel", body)
        sy_lay = QVBoxLayout(sys_card)
        sy_lay.setContentsMargins(18, 16, 18, 16)
        sy_lay.setSpacing(12)
        sy_lay.addWidget(self._section_header("disk", "Local Cache & Detection Engines"))

        self._cache_row = ListRow(
            "disk",
            "SQLite Feature Cache",
            f"{self.ctx.cache.count():,} cached file fingerprints  •  {store.DB_PATH}",
        )
        clear_cache_btn = PillButton("Clear Cache")
        clear_cache_btn.setFixedHeight(32)
        clear_cache_btn.clicked.connect(self._clear_cache)
        self._cache_row.set_trailing(clear_cache_btn)
        sy_lay.addWidget(self._cache_row)

        ocr_ok = textextract.ocr_available()
        pdf_ok = textextract.has_pdf_support()
        ocr_desc = f"Tesseract OCR ({textextract.ocr_languages()})" if ocr_ok else "Tesseract binary not found on PATH"
        pdf_desc = "PyMuPDF (fitz) active" if pdf_ok else "PyMuPDF not installed"

        eng_row = ListRow(
            "scan",
            "Document & OCR Engines",
            f"OCR: {ocr_desc}  |  PDF: {pdf_desc}",
        )
        status_pill = QLabel("Ready" if (ocr_ok or pdf_ok) else "Unavailable")
        status_pill.setProperty("kind", "micro-badge" if (ocr_ok or pdf_ok) else "tag-badge")
        eng_row.set_trailing(status_pill)
        sy_lay.addWidget(eng_row)

        lay.addWidget(sys_card)
        lay.addStretch(1)

        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        self.refresh()

    @staticmethod
    def _section_header(icon_name: str, title: str) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background: transparent;")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 2)
        h.setSpacing(10)
        h.addWidget(SquircleBadge(icon_name, size=28, icon_size=15, parent=w))
        lbl = QLabel(title)
        lf = lbl.font()
        lf.setPointSize(13)
        lf.setBold(True)
        lbl.setFont(lf)
        h.addWidget(lbl)
        h.addStretch(1)
        return w

    def _select_theme(self, mode: str) -> None:
        self.ctx.settings.set("theme", mode)
        self.theme_changed.emit(mode)
        self.refresh()

    def _pick_vault(self) -> None:
        d = QFileDialog.getExistingDirectory(
            self, "Choose Vault Folder", str(self.ctx.settings.vault_dir)
        )
        if d:
            self.ctx.settings.vault_dir = d
            self._vault_row.set_subtitle(str(self.ctx.settings.vault_dir))

    def _save_exclusions(self) -> None:
        names = [x.strip() for x in self._skip_input.text().split(",") if x.strip()]
        self.ctx.settings.set_list("custom_skip_names", names)
        self._excl_status.setText(f"Saved {len(names)} custom exclusion(s).")

    def _clear_cache(self) -> None:
        self.ctx.cache.clear()
        self.refresh()

    def refresh(self) -> None:
        cur = theme.current().name
        self._btn_light.setEnabled(cur != "light")
        self._btn_dark.setEnabled(cur != "dark")
        self._cache_row.set_subtitle(
            f"{self.ctx.cache.count():,} cached file fingerprints  •  {store.DB_PATH}"
        )
        self._vault_row.set_subtitle(str(self.ctx.settings.vault_dir))
