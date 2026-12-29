"""Comprehensive security, invariant, and performance tests for FileSift."""
from __future__ import annotations

import csv
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication

from filesift import cleanup_logic, fileops, reports, scanner, store, theme
from filesift.app import MainWindow
from filesift.context import AppContext
from filesift.models import DupGroup, FileInfo
from filesift.selection import SelectionState, ToggleResult


def test_csv_formula_injection_neutralized():
    tmp = Path(tempfile.mkdtemp())
    try:
        evil_files = [
            FileInfo(path=str(tmp / "=cmd|'calc'!A0.txt"), size=10, mtime=1.0, ctime=1.0, ext=".txt", is_image=False),
            FileInfo(path=str(tmp / "+SUM(1,2)"), size=20, mtime=1.0, ctime=1.0, ext=".txt", is_image=False),
            FileInfo(path=str(tmp / "@evil"), size=30, mtime=1.0, ctime=1.0, ext=".txt", is_image=False),
            FileInfo(path=str(tmp / "-2+3"), size=40, mtime=1.0, ctime=1.0, ext=".txt", is_image=False),
        ]
        csv_files = tmp / "files.csv"
        assert reports.export_files_csv(csv_files, evil_files) == 4
        with open(csv_files, encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:
            assert r["name"].startswith("'"), f"Unescaped formula name: {r['name']}"

        csv_dups = tmp / "dups.csv"
        grp = DupGroup(kind="exact", files=evil_files[:2])
        assert reports.export_duplicates_csv(csv_dups, [grp]) == 2
        with open(csv_dups, encoding="utf-8") as fh:
            drows = list(csv.DictReader(fh))
        for r in drows:
            assert r["name"].startswith("'"), f"Unescaped dup name: {r['name']}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_system_path_and_root_protection():
    assert not fileops.is_safe_user_path("C:\\")
    assert not fileops.is_safe_user_path(r"C:\Windows\System32\notepad.exe")
    assert not fileops.is_safe_user_path(r"C:\Program Files\SomeApp\app.exe")

    done, errors = fileops.trash_files([r"C:\Windows\System32\notepad.exe", "C:\\"])
    assert done == []
    assert len(errors) == 2

    tmp = Path(tempfile.mkdtemp())
    try:
        user_file = tmp / "safe_to_delete.txt"
        user_file.write_text("ok", encoding="utf-8")
        assert fileops.is_safe_user_path(str(user_file))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_sql_injection_resistance():
    con = store.connect(":memory:")
    payload = "'; DROP TABLE cache; --"
    s = store.Settings(con)
    s.set(payload, payload)
    assert s.get(payload) == payload

    c = store.Cache(con)
    c.put(payload, 123, 1.0, sha=payload, text=payload)
    c.commit()
    assert c.count() == 1
    assert c.get(payload, 123, 1.0)["sha"] == payload

    h = store.History(con)
    h.add_scan([payload], files=1, groups_count=0, reclaimable=0)
    h.add_cleanup(payload, [payload], 0)
    assert len(h.recent_scans()) == 1
    assert len(h.recent_cleanups()) == 1


def test_protected_file_invariants():
    prot = FileInfo(path="C:\\Vault\\doc.pdf", size=100, mtime=1.0, ctime=1.0, ext=".pdf", is_image=False, protected=True)
    norm = FileInfo(path="C:\\Downloads\\doc.pdf", size=100, mtime=1.0, ctime=1.0, ext=".pdf", is_image=False, protected=False, bucket="delete")

    st = SelectionState([DupGroup(kind="exact", files=[prot, norm])])
    assert st.toggle(prot.path) == ToggleResult.REFUSED_PROTECTED
    assert st.toggle(norm.path) == ToggleResult.MARKED
    # Last remaining file cannot be marked even if not protected
    st2 = SelectionState([DupGroup(kind="exact", files=[norm])])
    assert st2.toggle(norm.path) == ToggleResult.REFUSED_LAST

    ticks = cleanup_logic.TickSet()
    assert not ticks.toggle(prot)
    ticks.tick_all_safe([prot, norm])
    assert ticks.actionable([prot, norm]) == [norm]


def test_find_large_files_heap_performance():
    tmp = Path(tempfile.mkdtemp())
    try:
        for i in range(500):
            (tmp / f"tiny_{i}.txt").write_bytes(b"x")
        sizes = [1200, 3500, 2100, 5000, 1500]
        for idx, sz in enumerate(sizes):
            (tmp / f"big_{idx}.bin").write_bytes(b"z" * sz)

        t0 = time.perf_counter()
        top3 = scanner.find_large_files([str(tmp)], min_bytes=1000, limit=3)
        elapsed = time.perf_counter() - t0
        assert [f.size for f in top3] == [5000, 3500, 2100]
        assert elapsed < 2.0, f"Heap scan too slow: {elapsed:.2f}s"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_all_pages_and_theme_toggle_smoke():
    app = QApplication.instance() or QApplication([])
    con = store.connect(":memory:")
    ctx = AppContext(con, store.Settings(con), store.Cache(con))
    win = MainWindow(ctx)
    win.show()
    for mode in ("light", "dark"):
        theme.apply_theme(app, mode)
        win._sidebar.apply_theme_mode(mode)
        for pid in ("scan", "storage", "recents", "duplicates", "cleanup", "tools", "settings"):
            win._show_page(pid)
            app.processEvents()
    win.close()
