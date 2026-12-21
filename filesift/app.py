"""Main window and entry point — modern UI/UX Pro Max."""
from __future__ import annotations

import sys

from PySide6.QtWidgets import (QApplication, QHBoxLayout, QMainWindow,
                               QStackedWidget, QWidget)

from . import icons, presenters, store, theme
from .context import AppContext
from .page_cleanup import CleanupPage
from .page_duplicates import DuplicatesPage
from .page_recents import RecentsPage
from .page_scan import ScanPage
from .page_settings import SettingsPage
from .page_storage import StoragePage
from .page_tools import ToolsPage
from .widgets import Sidebar


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("FileSift — Storage Optimizer")
        self.setWindowIcon(icons.icon("brand", "#E2B170"))
        self.resize(1280, 820)
        self.setMinimumSize(1020, 680)

        central = QWidget()
        self.setCentralWidget(central)
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._sidebar = Sidebar(central)
        self._stack = QStackedWidget(central)
        lay.addWidget(self._sidebar)
        lay.addWidget(self._stack, 1)

        self._scan_page = ScanPage(ctx, self._stack)
        self._storage_page = StoragePage(ctx, self._stack)
        self._recents_page = RecentsPage(ctx, self._stack)
        self._dup_page = DuplicatesPage(ctx, self._stack)
        self._clean_page = CleanupPage(ctx, self._stack)
        self._tools_page = ToolsPage(ctx, self._stack)
        self._settings_page = SettingsPage(ctx, self._stack)

        self._stack.addWidget(self._scan_page)
        self._stack.addWidget(self._storage_page)
        self._stack.addWidget(self._recents_page)
        self._stack.addWidget(self._dup_page)
        self._stack.addWidget(self._clean_page)
        self._stack.addWidget(self._tools_page)
        self._stack.addWidget(self._settings_page)

        self._page_map = {
            "scan": 0,
            "storage": 1,
            "recents": 2,
            "duplicates": 3,
            "cleanup": 4,
            "tools": 5,
            "settings": 6,
        }
        self._sidebar.page_requested.connect(self._show_page)
        self._sidebar.theme_changed.connect(self._on_sidebar_theme)
        self._scan_page.result_ready.connect(self._on_result)

        self._storage_page.add_target_requested.connect(self._add_drive_target)
        self._storage_page.scan_drive_requested.connect(self._scan_drive)
        self._recents_page.rescan_requested.connect(self._rescan_roots)
        self._recents_page.new_scan_requested.connect(lambda: self._show_page("scan"))
        self._dup_page.scan_requested.connect(lambda: self._show_page("scan"))
        self._clean_page.scan_requested.connect(lambda: self._show_page("scan"))
        self._settings_page.theme_changed.connect(self._sidebar.apply_theme_mode)

        self._show_page("scan")

    def _show_page(self, page_id: str) -> None:
        idx = self._page_map.get(page_id, 0)
        self._stack.setCurrentIndex(idx)
        self._sidebar.set_active(page_id)
        if page_id == "storage":
            self._storage_page.refresh()
        elif page_id == "recents":
            self._recents_page.refresh()
        elif page_id == "settings":
            self._settings_page.refresh()

    def _on_sidebar_theme(self, mode: str) -> None:
        self.ctx.settings.set("theme", mode)
        self._settings_page.refresh()
        if self._storage_page._stack.currentIndex() == 0:
            self._storage_page.refresh()

    def _add_drive_target(self, drive_root: str) -> None:
        self._scan_page.add_target(drive_root)
        self._show_page("scan")

    def _scan_drive(self, drive_root: str) -> None:
        self._scan_page.add_target(drive_root)
        self._show_page("scan")
        self._scan_page.start_scan()

    def _rescan_roots(self, roots: list[str]) -> None:
        if roots:
            self._scan_page.set_targets(roots)
            self._show_page("scan")
            self._scan_page.start_scan()

    def _on_result(self, result) -> None:
        stats = presenters.scan_stats(result)
        roots = self.ctx.settings.get_list("scan_roots")
        self.ctx.history.add_scan(
            roots=roots,
            files=stats.files,
            groups_count=stats.groups,
            reclaimable=stats.reclaimable,
        )
        self._recents_page.refresh()

        self._dup_page.load(result.groups)
        self._clean_page.load(result.files)
        n_dups = len(result.groups)
        n_safe = self._clean_page.safe_to_delete_count()
        self._sidebar.set_badges(n_dups, n_safe)
        if n_dups > 0:
            self._show_page("duplicates")
        else:
            self._show_page("cleanup")

    def closeEvent(self, event) -> None:
        self._scan_page.stop_workers()
        self._storage_page.stop_workers()
        self._tools_page.stop_workers()
        event.accept()


def make_context() -> AppContext:
    con = store.connect()
    return AppContext(con, store.Settings(con), store.Cache(con), store.History(con))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication([a for a in argv if a != "--reminders"])
    app.setStyle("Fusion")
    theme.pick_font(app)
    ctx = make_context()
    saved_theme = ctx.settings.get("theme", "dark")
    theme.apply_theme(app, saved_theme)
    win = MainWindow(ctx)
    win._sidebar._theme_pill.set_mode(theme.normalize(saved_theme))
    win.show()
    return app.exec()
