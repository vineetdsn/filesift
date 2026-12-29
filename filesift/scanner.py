"""Folder walking."""
from __future__ import annotations

import heapq
import os
import tempfile
from dataclasses import dataclass, field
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


@dataclass
class DirNode:
    """Folder or aggregated file bucket node for storage breakdown visualization."""
    name: str
    path: str
    size: int = 0
    item_count: int = 0
    is_dir: bool = True
    children: list["DirNode"] = field(default_factory=list)


def _subtree_size(path: str, cancel: Callable[[], bool] | None = None) -> tuple[int, int]:
    """Return (total_bytes, file_count) recursively, skipping symlinks/junctions."""
    total = 0
    count = 0
    stack = [path]
    while stack:
        if cancel and cancel():
            break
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
                        if entry.name.lower() in {"$recycle.bin", "system volume information"}:
                            continue
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat().st_size
                        count += 1
                except OSError:
                    continue
    return total, count


def analyze_folder_tree(
    root_path: str,
    max_depth: int = 2,
    max_children: int = 12,
    cancel: Callable[[], bool] | None = None,
) -> DirNode:
    """Build a size-sorted folder tree up to max_depth levels for visualization."""
    root_name = Path(root_path).name or root_path.rstrip("\\/")
    root_node = DirNode(name=root_name, path=root_path, is_dir=True)

    def _build(node: DirNode, depth: int) -> None:
        if cancel and cancel():
            return
        direct_files_size = 0
        direct_files_cnt = 0
        sub_nodes: list[DirNode] = []

        try:
            it = os.scandir(node.path)
        except OSError:
            return
        with it:
            for entry in it:
                if cancel and cancel():
                    return
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.lower() in {"$recycle.bin", "system volume information"}:
                            continue
                        if depth < max_depth:
                            child = DirNode(name=entry.name, path=entry.path, is_dir=True)
                            _build(child, depth + 1)
                        else:
                            sz, cnt = _subtree_size(entry.path, cancel)
                            child = DirNode(
                                name=entry.name, path=entry.path,
                                size=sz, item_count=cnt, is_dir=True,
                            )
                        if child.size > 0 or child.item_count > 0:
                            sub_nodes.append(child)
                    elif entry.is_file(follow_symlinks=False):
                        direct_files_size += entry.stat().st_size
                        direct_files_cnt += 1
                except OSError:
                    continue

        if direct_files_size > 0 or direct_files_cnt > 0:
            sub_nodes.append(DirNode(
                name="Loose Files",
                path=node.path,
                size=direct_files_size,
                item_count=direct_files_cnt,
                is_dir=False,
            ))

        sub_nodes.sort(key=lambda n: n.size, reverse=True)
        node.size = sum(c.size for c in sub_nodes)
        node.item_count = sum(c.item_count for c in sub_nodes)

        if len(sub_nodes) > max_children:
            head = sub_nodes[: max_children - 1]
            tail = sub_nodes[max_children - 1 :]
            other_sz = sum(c.size for c in tail)
            other_cnt = sum(c.item_count for c in tail)
            if other_sz > 0:
                head.append(DirNode(
                    name=f"Other ({len(tail)} items)",
                    path=node.path,
                    size=other_sz,
                    item_count=other_cnt,
                    is_dir=False,
                ))
            node.children = head
        else:
            node.children = sub_nodes

    _build(root_node, 1)
    return root_node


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
    skip_names: Iterable[str] | None = None,
) -> list[FileInfo]:
    """Return every regular file under roots.

    protected_dirs: scanned but flagged protected (never suggested for deletion).
    skip_dirs: not scanned at all.
    skip_names: extra folder names (case-insensitive) to skip.
    """
    protected = [_norm(p) for p in (protected_dirs or [])]
    skip = [_norm(p) for p in (skip_dirs or [])]
    skip_name_set = SKIP_DIR_NAMES | {n.strip().lower() for n in (skip_names or []) if n.strip()}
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
                        if entry.name.lower() in skip_name_set or entry.name.startswith("."):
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


def find_large_files(
    roots: list[str],
    min_bytes: int = 50 * 1024 * 1024,
    limit: int = 100,
    skip_names: Iterable[str] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> list[FileInfo]:
    """Return top `limit` largest files >= `min_bytes` sorted descending using a bounded min-heap."""
    if limit <= 0:
        return []
    skip_set = SKIP_DIR_NAMES | {n.strip().lower() for n in (skip_names or []) if n.strip()}
    seen: set[str] = set()
    heap: list[tuple[int, int, os.DirEntry, os.stat_result]] = []
    seq = 0
    stack = [str(r) for r in roots if os.path.isdir(str(r))]

    while stack:
        if cancel and cancel():
            break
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
                        if entry.name.lower() in skip_set or entry.name.startswith("."):
                            continue
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        key = _norm(entry.path)
                        if key in seen:
                            continue
                        seen.add(key)
                        st = entry.stat()
                        if st.st_size < min_bytes:
                            continue
                        seq += 1
                        item = (st.st_size, seq, entry, st)
                        if len(heap) < limit:
                            heapq.heappush(heap, item)
                        elif st.st_size > heap[0][0]:
                            heapq.heapreplace(heap, item)
                except OSError:
                    continue

    heap.sort(key=lambda x: x[0], reverse=True)
    out: list[FileInfo] = []
    for sz, _seq, entry, st in heap:
        ext = os.path.splitext(entry.name)[1].lower()
        out.append(FileInfo(
            path=entry.path,
            size=sz,
            mtime=st.st_mtime,
            ctime=st.st_ctime,
            ext=ext,
            is_image=ext in IMAGE_EXT,
        ))
    return out


def find_empty_and_zero_byte(
    roots: list[str],
    skip_names: Iterable[str] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> tuple[list[str], list[FileInfo]]:
    """Return (empty_dirs, zero_byte_files) under roots, skipping system & hidden dirs."""
    skip_set = SKIP_DIR_NAMES | {n.strip().lower() for n in (skip_names or []) if n.strip()}
    norm_roots = {_norm(r) for r in roots}
    empty_dirs: list[str] = []
    zero_files: list[FileInfo] = []
    all_dirs: list[str] = []

    stack = [str(r) for r in roots if os.path.isdir(str(r))]
    while stack:
        if cancel and cancel():
            break
        cur = stack.pop()
        all_dirs.append(cur)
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
                        if entry.name.lower() in skip_set or entry.name.startswith("."):
                            continue
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        st = entry.stat()
                        if st.st_size == 0:
                            ext = os.path.splitext(entry.name)[1].lower()
                            zero_files.append(FileInfo(
                                path=entry.path,
                                size=0,
                                mtime=st.st_mtime,
                                ctime=st.st_ctime,
                                ext=ext,
                                is_image=ext in IMAGE_EXT,
                            ))
                except OSError:
                    continue

    # Check bottom-up so nested empty dirs are also caught cleanly
    for d in reversed(all_dirs):
        if _norm(d) in norm_roots:
            continue
        try:
            with os.scandir(d) as it:
                if next(it, None) is None:
                    empty_dirs.append(d)
        except OSError:
            continue

    return empty_dirs, zero_files


def collect_cache_files(
    cache_dirs: list[str],
    installer_dir: str | None = None,
) -> list[FileInfo]:
    """Collect FileInfo entries from Temp/Browser cache dirs and optional Downloads installers."""
    seen: set[str] = set()
    out: list[FileInfo] = []

    def _add_entry(entry: os.DirEntry) -> None:
        key = _norm(entry.path)
        if key in seen:
            return
        seen.add(key)
        st = entry.stat()
        ext = os.path.splitext(entry.name)[1].lower()
        out.append(FileInfo(
            path=entry.path,
            size=st.st_size,
            mtime=st.st_mtime,
            ctime=st.st_ctime,
            ext=ext,
            is_image=ext in IMAGE_EXT,
            bucket="delete",
            score=90,
        ))

    for d in cache_dirs:
        if not os.path.isdir(d):
            continue
        stack = [d]
        while stack:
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
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            _add_entry(entry)
                    except OSError:
                        continue

    if installer_dir and os.path.isdir(installer_dir):
        try:
            with os.scandir(installer_dir) as it:
                for entry in it:
                    try:
                        if entry.is_file(follow_symlinks=False):
                            if os.path.splitext(entry.name)[1].lower() in INSTALLER_EXTS:
                                _add_entry(entry)
                    except OSError:
                        continue
        except OSError:
            pass

    return out
