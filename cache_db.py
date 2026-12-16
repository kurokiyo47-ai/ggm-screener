"""SQLite-backed persistent stock cache (fast, crash-safe, resumable for 4,000+ TSE stocks)."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

DATA_DIR = Path(os.environ.get("DATA_DIR") or (Path(__file__).parent / "data"))
DB_PATH = DATA_DIR / "screener_cache.db"
LEGACY_JSON_CACHE = DATA_DIR / "cache.json"


class SQLiteCache:
    """Thread-safe SQLite store for fetched Yahoo Finance stock records."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS stock_cache (
                code TEXT PRIMARY KEY,
                schema_version INTEGER NOT NULL DEFAULT 3,
                data_source TEXT NOT NULL DEFAULT 'yahoo_finance',
                fetched_ts REAL NOT NULL,
                annual_volatility REAL,
                payload_json TEXT NOT NULL
            )
            """
        )
        # Non-destructive migration for existing SQLite databases
        cols = {row[1] for row in self._conn.execute("PRAGMA table_info(stock_cache)").fetchall()}
        if "annual_volatility" not in cols:
            self._conn.execute("ALTER TABLE stock_cache ADD COLUMN annual_volatility REAL")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_stock_cache_ts ON stock_cache (fetched_ts)"
        )
        self._conn.commit()
        self._migrate_legacy_json()

    def _migrate_legacy_json(self) -> None:
        if not LEGACY_JSON_CACHE.exists():
            return
        try:
            data = json.loads(LEGACY_JSON_CACHE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data:
                with self._lock:
                    cur = self._conn.cursor()
                    for code, rec in data.items():
                        if not isinstance(rec, dict):
                            continue
                        ts = float(rec.get("fetched_ts") or time.time())
                        sv = int(rec.get("schema_version") or 1)
                        src = str(rec.get("data_source") or "yahoo_finance")
                        cur.execute(
                            """
                            INSERT OR IGNORE INTO stock_cache (code, schema_version, data_source, fetched_ts, payload_json)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (code, sv, src, ts, json.dumps(rec, ensure_ascii=False)),
                        )
                    self._conn.commit()
        except Exception:
            pass

    def get(self, code: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM stock_cache WHERE code = ?", (code,)
            ).fetchone()
        if not row:
            return None
        try:
            return json.loads(row[0])
        except Exception:
            return None

    def get_many(self, codes: Iterable[str], min_schema_version: int = 2) -> Dict[str, Dict[str, Any]]:
        code_list = list(codes)
        if not code_list:
            return {}
        result: Dict[str, Dict[str, Any]] = {}
        # SQLite max variable limit safe chunking (500 per query)
        with self._lock:
            for i in range(0, len(code_list), 500):
                chunk = code_list[i : i + 500]
                placeholders = ",".join("?" for _ in chunk)
                rows = self._conn.execute(
                    f"""
                    SELECT code, payload_json FROM stock_cache
                    WHERE code IN ({placeholders}) AND schema_version >= ?
                    """,
                    (*chunk, min_schema_version),
                ).fetchall()
                for code, payload_json in rows:
                    try:
                        result[code] = json.loads(payload_json)
                    except Exception:
                        pass
        return result

    def get_fresh_codes(
        self,
        codes: Iterable[str],
        ttl_seconds: float,
        min_schema_version: int = 2,
    ) -> Set[str]:
        code_list = list(codes)
        if not code_list:
            return set()
        cutoff = time.time() - ttl_seconds
        fresh: Set[str] = set()
        with self._lock:
            for i in range(0, len(code_list), 500):
                chunk = code_list[i : i + 500]
                placeholders = ",".join("?" for _ in chunk)
                rows = self._conn.execute(
                    f"""
                    SELECT code FROM stock_cache
                    WHERE code IN ({placeholders})
                      AND data_source = 'yahoo_finance'
                      AND schema_version >= ?
                      AND fetched_ts >= ?
                    """,
                    (*chunk, min_schema_version, cutoff),
                ).fetchall()
                for (code,) in rows:
                    fresh.add(code)
        return fresh

    def set(self, code: str, record: Dict[str, Any]) -> None:
        ts = float(record.get("fetched_ts") or time.time())
        sv = int(record.get("schema_version") or 3)
        src = str(record.get("data_source") or "yahoo_finance")
        vol = record.get("annual_volatility")
        vol_val = float(vol) if vol is not None else None
        payload = json.dumps(record, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO stock_cache (code, schema_version, data_source, fetched_ts, annual_volatility, payload_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (code, sv, src, ts, vol_val, payload),
            )
            self._conn.commit()

    def stats(self, min_schema_version: int = 2) -> Dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT COUNT(*), MAX(fetched_ts) FROM stock_cache
                WHERE data_source = 'yahoo_finance' AND schema_version >= ?
                """,
                (min_schema_version,),
            ).fetchone()
        count = int(row[0]) if row and row[0] else 0
        latest_ts = float(row[1]) if row and row[1] else 0.0
        latest_iso = (
            datetime.fromtimestamp(latest_ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
            if latest_ts > 0
            else None
        )
        return {
            "cached_live_count": count,
            "last_updated": latest_iso,
            "latest_ts": latest_ts if latest_ts > 0 else None,
        }

    def clear_all(self) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM stock_cache")
            self._conn.commit()
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            self._conn.close()
