"""SQLite storage: feature cache and settings."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

APP_DIR = Path.home() / ".filesift"
DB_PATH = APP_DIR / "filesift.db"
DEFAULT_VAULT = Path.home() / "Documents" / "FileSift Vault"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (
    path TEXT PRIMARY KEY, size INTEGER, mtime REAL, feat TEXT, sha TEXT, text TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS scan_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    roots TEXT NOT NULL,
    files INTEGER NOT NULL,
    groups_count INTEGER NOT NULL,
    reclaimable INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS cleanup_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    action TEXT NOT NULL,
    file_count INTEGER NOT NULL,
    total_bytes INTEGER NOT NULL,
    sample_paths TEXT NOT NULL
);
"""


class StoreOpenError(Exception):
    """Raised when the database file cannot be opened."""


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    if str(path) != ":memory:":
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StoreOpenError(f"Cannot create database directory: {exc}") from exc
    try:
        con = sqlite3.connect(str(path))
    except sqlite3.DatabaseError as exc:
        raise StoreOpenError(f"Cannot open database: {exc}") from exc
    con.row_factory = sqlite3.Row
    try:
        con.executescript(SCHEMA)
    except sqlite3.DatabaseError as exc:
        con.close()
        raise StoreOpenError(f"Cannot initialise database: {exc}") from exc
    return con


class Settings:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def get(self, key: str, default: str = "") -> str:
        row = self.con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set(self, key: str, value: str) -> None:
        self.con.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, value))
        self.con.commit()

    def get_list(self, key: str) -> list[str]:
        raw = self.get(key, "[]")
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list) and all(isinstance(x, str) for x in parsed):
                return list(parsed)
        except (ValueError, TypeError):
            pass
        return []

    def set_list(self, key: str, values: list[str]) -> None:
        self.set(key, json.dumps(values))

    @property
    def vault_dir(self) -> Path:
        return Path(self.get("vault_dir", str(DEFAULT_VAULT)))

    @vault_dir.setter
    def vault_dir(self, p: Path | str) -> None:
        self.set("vault_dir", str(p))


class Cache:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def get(self, path: str, size: int, mtime: float) -> sqlite3.Row | None:
        row = self.con.execute("SELECT * FROM cache WHERE path=?", (path,)).fetchone()
        if row and row["size"] == size and abs(row["mtime"] - mtime) < 1e-6:
            return row
        return None

    def put(self, path: str, size: int, mtime: float, feat: dict | None = None,
            sha: str | None = None, text: str | None = None) -> None:
        old = self.get(path, size, mtime)
        import json as _json
        feat_s = _json.dumps(feat) if feat is not None else (old["feat"] if old else None)
        sha = sha if sha is not None else (old["sha"] if old else None)
        text = text if text is not None else (old["text"] if old else None)
        self.con.execute(
            "INSERT OR REPLACE INTO cache(path,size,mtime,feat,sha,text) VALUES(?,?,?,?,?,?)",
            (path, size, mtime, feat_s, sha, text),
        )

    def commit(self) -> None:
        self.con.commit()

    def forget(self, paths: list[str]) -> None:
        self.con.executemany("DELETE FROM cache WHERE path=?", [(p,) for p in paths])
        self.con.commit()

    def count(self) -> int:
        row = self.con.execute("SELECT COUNT(*) AS c FROM cache").fetchone()
        return int(row["c"]) if row else 0

    def clear(self) -> None:
        self.con.execute("DELETE FROM cache")
        self.con.commit()


class History:
    """Persists completed scan summaries for the Recents view."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def add_scan(self, roots: list[str], files: int, groups_count: int,
                 reclaimable: int, ts: float | None = None) -> None:
        self.con.execute(
            "INSERT INTO scan_history(ts, roots, files, groups_count, reclaimable) VALUES(?,?,?,?,?)",
            (ts if ts is not None else time.time(), json.dumps(roots), files, groups_count, reclaimable),
        )
        self.con.commit()

    def recent_scans(self, limit: int = 25) -> list[dict]:
        rows = self.con.execute(
            "SELECT id, ts, roots, files, groups_count, reclaimable "
            "FROM scan_history ORDER BY ts DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out: list[dict] = []
        for r in rows:
            try:
                roots = json.loads(r["roots"])
            except (ValueError, TypeError):
                roots = []
            out.append({
                "id": r["id"],
                "ts": r["ts"],
                "roots": roots if isinstance(roots, list) else [],
                "files": r["files"],
                "groups_count": r["groups_count"],
                "reclaimable": r["reclaimable"],
            })
        return out

    def clear(self) -> None:
        self.con.execute("DELETE FROM scan_history")
        self.con.commit()

    def add_cleanup(self, action: str, paths: list[str], total_bytes: int,
                    ts: float | None = None) -> None:
        self.con.execute(
            "INSERT INTO cleanup_log(ts, action, file_count, total_bytes, sample_paths) VALUES(?,?,?,?,?)",
            (
                ts if ts is not None else time.time(),
                action,
                len(paths),
                total_bytes,
                json.dumps(paths[:10]),
            ),
        )
        self.con.commit()

    def recent_cleanups(self, limit: int = 50) -> list[dict]:
        rows = self.con.execute(
            "SELECT id, ts, action, file_count, total_bytes, sample_paths "
            "FROM cleanup_log ORDER BY ts DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out: list[dict] = []
        for r in rows:
            try:
                samples = json.loads(r["sample_paths"])
            except (ValueError, TypeError):
                samples = []
            out.append({
                "id": r["id"],
                "ts": r["ts"],
                "action": r["action"],
                "file_count": r["file_count"],
                "total_bytes": r["total_bytes"],
                "sample_paths": samples if isinstance(samples, list) else [],
            })
        return out

    def clear_cleanups(self) -> None:
        self.con.execute("DELETE FROM cleanup_log")
        self.con.commit()
