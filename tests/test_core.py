"""Smoke tests for the core logic. Run:  python -m pytest tests  (or python tests/test_core.py)"""
import os
import shutil
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from filesift import store  # noqa: E402
from filesift.duplicates import find_duplicates, pick_keeper  # noqa: E402
from filesift.pipeline import ScanOptions, run_scan  # noqa: E402


def _photo(path, seed, size=(400, 300), scale=1.0, fmt="JPEG", quality=90):
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 255, (12, 16, 3), dtype=np.uint8)
    im = Image.fromarray(base).resize(size, Image.Resampling.BICUBIC)
    if scale != 1.0:
        im = im.resize((int(size[0] * scale), int(size[1] * scale)))
    im.save(path, fmt, **({"quality": quality} if fmt == "JPEG" else {}))


def test_scan_duplicates_and_classify():
    tmp = Path(tempfile.mkdtemp())
    try:
        _photo(tmp / "a.jpg", 1)
        shutil.copy(tmp / "a.jpg", tmp / "a_copy.jpg")           # exact duplicate
        _photo(tmp / "a_small.jpg", 1, scale=0.5, quality=60)     # similar (resized)
        _photo(tmp / "other.jpg", 2)                              # unrelated
        _photo(tmp / "Screenshot_2020-01-01-10-00-00.png", 3, size=(1080, 2400), fmt="PNG")
        old = time.time() - 900 * 86400
        os.utime(tmp / "Screenshot_2020-01-01-10-00-00.png", (old, old))
        (tmp / "doc.pdf").write_bytes(b"%PDF-1.4 same")
        (tmp / "doc2.pdf").write_bytes(b"%PDF-1.4 same")

        con = store.connect(":memory:")
        res = run_scan(ScanOptions([str(tmp)], similar=True), store.Cache(con))
        kinds = sorted((g.kind, len(g.files)) for g in res.groups)
        assert ("similar", 3) in kinds, kinds          # a, a_copy, a_small
        assert ("exact", 2) in kinds, kinds            # the two PDFs
        assert all("other.jpg" not in [f.name for f in g.files] for g in res.groups)

        shot = next(f for f in res.files if f.name.startswith("Screenshot"))
        assert shot.category == "screenshot" and shot.bucket == "delete", (shot.category, shot.score)

        grp = next(g for g in res.groups if len(g.files) == 3)
        assert pick_keeper(grp, "Highest resolution").name in ("a.jpg", "a_copy.jpg")

        # protected folders are never proposed for deletion
        res2 = run_scan(ScanOptions([str(tmp)], protected_dirs=[str(tmp)]), store.Cache(con))
        assert all(f.bucket == "keep" for f in res2.files)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_store_migration():
    """Old DB with bills table must survive opening with new store."""
    import sqlite3, tempfile, os
    tmp = tempfile.mktemp(suffix=".db")
    try:
        con_old = sqlite3.connect(tmp)
        con_old.executescript("""
            CREATE TABLE IF NOT EXISTS cache (path TEXT PRIMARY KEY, size INTEGER, mtime REAL, feat TEXT, sha TEXT, text TEXT);
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS bills (id INTEGER PRIMARY KEY, product TEXT);
            CREATE TABLE IF NOT EXISTS reminders_sent (bill_id INTEGER, kind TEXT, stage INTEGER);
            INSERT INTO bills VALUES (1, 'TV');
            INSERT INTO settings VALUES ('vault_dir', '/some/path');
        """)
        con_old.commit()
        con_old.close()
        from filesift.store import connect, Settings
        con_new = connect(tmp)
        rows = con_new.execute("SELECT * FROM bills").fetchall()
        assert len(rows) == 1, "bills table must be preserved"
        s = Settings(con_new)
        assert "some" in str(s.vault_dir), f"vault_dir not read: {s.vault_dir}"
        con_new.close()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def test_history_and_cache_helpers():
    con = store.connect(":memory:")
    cache = store.Cache(con)
    assert cache.count() == 0
    cache.put("C:\\a.jpg", 100, 1.0, sha="abc")
    cache.commit()
    assert cache.count() == 1
    cache.clear()
    assert cache.count() == 0

    hist = store.History(con)
    hist.add_scan(["C:\\Pictures", "C:\\Downloads"], files=42, groups_count=3, reclaimable=2048, ts=1700000000.0)
    rows = hist.recent_scans()
    assert len(rows) == 1
    assert rows[0]["roots"] == ["C:\\Pictures", "C:\\Downloads"]
    assert rows[0]["files"] == 42 and rows[0]["groups_count"] == 3
    hist.clear()
    assert hist.recent_scans() == []


def test_quick_dir_stats_and_cache_estimate():
    from filesift.scanner import estimate_windows_caches, quick_dir_stats
    tmp = Path(tempfile.mkdtemp())
    try:
        (tmp / "a.bin").write_bytes(b"x" * 100)
        sub = tmp / "sub"
        sub.mkdir()
        (sub / "b.bin").write_bytes(b"y" * 250)
        total_b, cnt = quick_dir_stats(str(tmp))
        assert total_b == 350 and cnt == 2
        est = estimate_windows_caches()
        assert set(est.keys()) == {"temp", "browser", "installers"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_analyze_folder_tree():
    from filesift.scanner import analyze_folder_tree
    tmp = Path(tempfile.mkdtemp())
    try:
        big = tmp / "big_dir"
        big.mkdir()
        (big / "file1.bin").write_bytes(b"a" * 500)
        sub = big / "nested"
        sub.mkdir()
        (sub / "file2.bin").write_bytes(b"b" * 300)

        small = tmp / "small_dir"
        small.mkdir()
        (small / "tiny.bin").write_bytes(b"c" * 50)
        (tmp / "root.txt").write_bytes(b"d" * 100)

        tree = analyze_folder_tree(str(tmp), max_depth=2)
        assert tree.size == 950
        assert tree.item_count == 4
        assert tree.children[0].name == "big_dir" and tree.children[0].size == 800
        assert tree.children[0].children[0].name == "Loose Files"
        assert tree.children[0].children[1].name == "nested"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_custom_skip_names():
    from filesift.scanner import walk
    tmp = Path(tempfile.mkdtemp())
    try:
        (tmp / "keep.txt").write_bytes(b"ok")
        skip_dir = tmp / "my_build_cache"
        skip_dir.mkdir()
        (skip_dir / "ignored.txt").write_bytes(b"no")
        found = walk([str(tmp)], skip_names=["MY_BUILD_CACHE"])
        names = [f.name for f in found]
        assert "keep.txt" in names and "ignored.txt" not in names
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_large_empty_and_cleanup_log():
    from filesift.cleanup_logic import filter_and_sort
    from filesift.models import FileInfo
    from filesift.scanner import find_empty_and_zero_byte, find_large_files

    tmp = Path(tempfile.mkdtemp())
    try:
        empty_sub = tmp / "empty_sub"
        empty_sub.mkdir()
        (tmp / "zero.tmp").write_bytes(b"")
        (tmp / "big_movie.mkv").write_bytes(b"x" * 2048)

        empty_dirs, zero_files = find_empty_and_zero_byte([str(tmp)])
        assert any(Path(d).name == "empty_sub" for d in empty_dirs)
        assert len(zero_files) == 1 and zero_files[0].name == "zero.tmp"

        big = find_large_files([str(tmp)], min_bytes=1024, limit=10)
        assert len(big) == 1 and big[0].name == "big_movie.mkv"

        con = store.connect(":memory:")
        hist = store.History(con)
        hist.add_cleanup("Quick Clean", [str(tmp / "zero.tmp")], 0, ts=1700000100.0)
        logs = hist.recent_cleanups()
        assert len(logs) == 1 and logs[0]["action"] == "Quick Clean"

        sample = [FileInfo(path=str(tmp / "big_movie.mkv"), size=2048, mtime=1.0, ctime=1.0, ext=".mkv", is_image=False, category="video")]
        assert len(filter_and_sort(sample, "All", "All categories", "Score", query="mkv")) == 1
        assert len(filter_and_sort(sample, "All", "All categories", "Score", query="missing")) == 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_scan_duplicates_and_classify()
    test_store_migration()
    test_history_and_cache_helpers()
    test_quick_dir_stats_and_cache_estimate()
    test_analyze_folder_tree()
    test_custom_skip_names()
    test_large_empty_and_cleanup_log()
    print("ALL OK")
