"""Folder walking."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Callable, Iterable

from .models import IMAGE_EXT, FileInfo

SKIP_DIR_NAMES = {
    "$recycle.bin", "system volume information", "windows", "program files",
    "program files (x86)", "programdata", "appdata", "node_modules", ".git",
    "__pycache__", ".venv", "venv",
}

INSTALLER_EXTS = {".exe", ".msi", ".apk", ".dmg", ".iso"}


def quick_dir_stats(path: str, max_items: int = 12000) -> tuple[int, int]:
    """Fast non-hashing estimate of (total_bytes, file_count) under a directory."""
    total_bytes = 0
    count = 0
    stack = [path]
    while stack and count < max_items:
        cur = stack.pop()
        try:
            it = os.scandir(cur)
        except OSError:
            continue
        with it:
            for entry in it:
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.lower() in SKIP_DIR_NAMES or entry.name.startswith("."):
                            continue
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        total_bytes += entry.stat().st_size
                        count += 1
                        if count >= max_items:
                            break
                except OSError:
                    continue
    return total_bytes, count


def estimate_windows_caches() -> dict[str, tuple[int, list[str]]]:
    """Estimate reclaimable sizes and paths for Temp, Browser caches, and Installers."""
    local_app = os.environ.get("LOCALAPPDATA", "")
    temp_dirs = [d for d in {tempfile.gettempdir()} if d and os.path.isdir(d)]

    browser_candidates = []
    if local_app:
        browser_candidates = [
            os.path.join(local_app, "Google", "Chrome", "User Data", "Default", "Cache"),
            os.path.join(local_app, "Microsoft", "Edge", "User Data", "Default", "Cache"),
            os.path.join(local_app, "BraveSoftware", "Brave-Browser", "User Data", "Default", "Cache"),
        ]
    browser_dirs = [d for d in browser_candidates if os.path.isdir(d)]

    temp_bytes = sum(quick_dir_stats(d, max_items=4000)[0] for d in temp_dirs)
    browser_bytes = sum(quick_dir_stats(d, max_items=4000)[0] for d in browser_dirs)

    downloads = str(Path.home() / "Downloads")
    inst_bytes = 0
    if os.path.isdir(downloads):
        try:
            with os.scandir(downloads) as it:
                for entry in it:
                    try:
                        if entry.is_file(follow_symlinks=False):
                            if os.path.splitext(entry.name)[1].lower() in INSTALLER_EXTS:
                                inst_bytes += entry.stat().st_size
                    except OSError:
                        continue
        except OSError:
            pass

    return {
        "temp": (temp_bytes, temp_dirs),
        "browser": (browser_bytes, browser_dirs),
        "installers": (inst_bytes, [downloads] if os.path.isdir(downloads) else []),
    }


def _norm(p: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def is_under(path: str, parents: Iterable[str]) -> bool:
    p = _norm(path)
    for parent in parents:
        q = _norm(parent)
        if p == q or p.startswith(q + os.sep):
            return True
    return False


def walk(
    roots: list[str],
    protected_dirs: list[str] | None = None,
    skip_dirs: list[str] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> list[FileInfo]:
    """Return every regular file under roots.

    protected_dirs: scanned but flagged protected (never suggested for deletion).
    skip_dirs: not scanned at all.
    """
    protected = [_norm(p) for p in (protected_dirs or [])]
    skip = [_norm(p) for p in (skip_dirs or [])]
    seen: set[str] = set()
    out: list[FileInfo] = []
    stack = [str(r) for r in roots]
    while stack:
        if cancel and cancel():
            break
        current = stack.pop()
        if is_under(current, skip):
            continue
        try:
            it = os.scandir(current)
        except OSError:
            continue
        with it:
            for entry in it:
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.lower() in SKIP_DIR_NAMES or entry.name.startswith("."):
                            continue
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        key = _norm(entry.path)
                        if key in seen:
                            continue
                        seen.add(key)
                        st = entry.stat()
                        ext = os.path.splitext(entry.name)[1].lower()
                        out.append(
                            FileInfo(
                                path=entry.path,
                                size=st.st_size,
                                mtime=st.st_mtime,
                                ctime=st.st_ctime,
                                ext=ext,
                                is_image=ext in IMAGE_EXT,
                                protected=is_under(entry.path, protected),
                            )
                        )
                except OSError:
                    continue
    return out
