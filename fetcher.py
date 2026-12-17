"""Yahoo Finance throttled parallel live fetcher, SQLite cache, JPX master integration, and resumable job manager."""

from __future__ import annotations

import json
import math
import os
import queue
import random
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yfinance as yf

from cache_db import SQLiteCache
from gordon_model import compute_annual_dividends_from_events
from jpx_master import JPXMasterManager
from presets import FINANCIAL_SECTORS_EN, FINANCIAL_SECTORS_JP, PRESET_BY_CODE, normalize_jp_ticker

DATA_DIR = Path(os.environ.get("DATA_DIR") or (Path(__file__).parent / "data"))
WATCHLIST_PATH = DATA_DIR / "watchlist.json"

DEFAULT_CACHE_TTL_DAYS = 7.0
SCHEMA_VERSION = 4
READ_MIN_SCHEMA_VERSION = 2

JPX_UNIVERSE_IDS = {
    "tse_prime",
    "tse_prime_large_mid",
    "tse_standard",
    "tse_growth",
    "tse_all",
}


def _ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _is_rate_limit_error(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    return (
        "ratelimit" in name
        or "429" in msg
        or "too many requests" in msg
        or "rate limit" in msg
        or "throttl" in msg
    )


class StorageManager:
    """Thread-safe SQLite cache + JSON watchlist + JPX TSE master manager (real-data only)."""

    def __init__(self, cache_db: Optional[SQLiteCache] = None, jpx: Optional[JPXMasterManager] = None) -> None:
        _ensure_data_dir()
        self._lock = threading.Lock()
        self.db = cache_db or SQLiteCache()
        self.jpx = jpx or JPXMasterManager()
        self._watchlist: List[Dict[str, str]] = self._read_json(WATCHLIST_PATH, [])

    @staticmethod
    def _read_json(path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            with path.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        _ensure_data_dir()
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        tmp.replace(path)

    def get_watchlist(self) -> List[Dict[str, str]]:
        with self._lock:
            return list(self._watchlist)

    def add_watchlist_tickers(self, raw_entries: List[str]) -> Dict[str, Any]:
        added: List[Dict[str, str]] = []
        invalid: List[str] = []
        with self._lock:
            existing = {item["code"] for item in self._watchlist}
            for raw in raw_entries:
                text = raw.strip()
                if not text:
                    continue
                parts = [p.strip() for p in text.split(",", 1)]
                code = normalize_jp_ticker(parts[0])
                if not code:
                    invalid.append(text)
                    continue
                custom_name = parts[1] if len(parts) > 1 and parts[1] else ""
                jpx_meta = self.jpx.get_stock_info(code) or {}
                preset_meta = PRESET_BY_CODE.get(code, {})
                name = custom_name or jpx_meta.get("name") or preset_meta.get("name") or code.replace(".T", "")
                if code not in existing:
                    entry = {"code": code, "name": name}
                    self._watchlist.append(entry)
                    existing.add(code)
                    added.append(entry)
            self._write_json(WATCHLIST_PATH, self._watchlist)
            watchlist_copy = list(self._watchlist)
        return {"added": added, "invalid": invalid, "watchlist": watchlist_copy}

    def remove_watchlist_ticker(self, code: str) -> List[Dict[str, str]]:
        norm = normalize_jp_ticker(code) or code.upper()
        with self._lock:
            self._watchlist = [w for w in self._watchlist if w["code"] != norm]
            self._write_json(WATCHLIST_PATH, self._watchlist)
            return list(self._watchlist)

    def get_cached(self, code: str) -> Optional[Dict[str, Any]]:
        return self.db.get(code)

    def get_fresh_codes(self, codes: List[str], ttl_days: float = DEFAULT_CACHE_TTL_DAYS) -> set[str]:
        return self.db.get_fresh_codes(codes, ttl_seconds=ttl_days * 86400.0, min_schema_version=SCHEMA_VERSION)

    def set_cached(self, code: str, record: Dict[str, Any]) -> None:
        self.db.set(code, record)

    def get_stocks_for_screening(
        self,
        codes: List[str],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        """Return real cached Yahoo Finance stock records for the requested universe plus coverage stats."""
        unique_codes: List[str] = []
        seen = set()
        for c in codes:
            if c not in seen:
                seen.add(c)
                unique_codes.append(c)

        cached_map = self.db.get_many(unique_codes, min_schema_version=READ_MIN_SCHEMA_VERSION)

        results: List[Dict[str, Any]] = []
        live_count = 0
        unfetched_count = 0

        for code in unique_codes:
            if code in cached_map:
                rec = dict(cached_map[code])
                jpx_meta = self.jpx.get_stock_info(code)
                if jpx_meta:
                    rec["name"] = jpx_meta.get("name") or rec.get("name")
                    rec["sector"] = jpx_meta.get("sector") or rec.get("sector")
                    rec["market"] = jpx_meta.get("market") or ""
                    rec["scale"] = jpx_meta.get("scale") or ""
                results.append(rec)
                live_count += 1
            else:
                unfetched_count += 1

        coverage = {
            "universe_total": len(unique_codes),
            "cached_live_in_universe": live_count,
            "sample_in_universe": 0,
            "unfetched_in_universe": unfetched_count,
        }
        return results, coverage

    def cache_stats(self) -> Dict[str, Any]:
        return self.db.stats(min_schema_version=READ_MIN_SCHEMA_VERSION)

    def get_cache_age_hours(self) -> Optional[float]:
        st = self.db.stats(min_schema_version=READ_MIN_SCHEMA_VERSION)
        if not st.get("cached_live_count") or not st.get("latest_ts"):
            return None
        return round((time.time() - float(st["latest_ts"])) / 3600.0, 2)


def _extract_statement_row(df: Any, candidates: List[str]) -> Tuple[Optional[Any], Optional[str]]:
    if df is None or getattr(df, "empty", True):
        return None, None
    idx_map = {str(k).strip().lower(): k for k in df.index}
    for name in candidates:
        key = idx_map.get(name.lower())
        if key is not None:
            return df.loc[key], name
    return None, None


def fetch_single_ticker_yfinance(
    code: str,
    custom_name: Optional[str] = None,
    jpx_meta: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Fetch live price, historical dividends, income statement, balance sheet, and cash flow from Yahoo Finance."""
    ticker = yf.Ticker(code)
    preset_meta = PRESET_BY_CODE.get(code, {})
    jpx_meta = jpx_meta or {}

    info: Dict[str, Any] = {}
    try:
        info = ticker.info or {}
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise
        info = {}

    price = _safe_float(info.get("currentPrice")) or _safe_float(info.get("regularMarketPrice"))
    if price is None:
        try:
            fi = ticker.fast_info
            price = _safe_float(getattr(fi, "last_price", None))
        except Exception as exc:
            if _is_rate_limit_error(exc):
                raise
    # 1-year daily close history -> Annualized Volatility (std of daily returns * sqrt(245)) + price fallback
    annual_volatility: Optional[float] = None
    volatility_days: int = 0
    try:
        hist_1y = ticker.history(period="1y", interval="1d", auto_adjust=True)
        if hist_1y is not None and not hist_1y.empty and "Close" in hist_1y.columns:
            closes = hist_1y["Close"].dropna()
            if price is None and not closes.empty:
                price = _safe_float(closes.iloc[-1])
            if len(closes) >= 21:
                daily_returns = closes.pct_change().dropna()
                daily_returns = daily_returns[daily_returns.abs() < 0.8]  # filter corrupted ticks
                if len(daily_returns) >= 20:
                    std_daily = _safe_float(daily_returns.std(ddof=1))
                    if std_daily is not None and std_daily >= 0:
                        annual_volatility = round(std_daily * math.sqrt(245.0), 4)
                        volatility_days = int(len(daily_returns))
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise

    div_events: List[Dict[str, Any]] = []
    try:
        divs = ticker.dividends
        if divs is not None and not divs.empty:
            for dt, amt in divs.items():
                val = _safe_float(amt)
                if val and val > 0:
                    div_events.append({"date": str(dt)[:10], "amount": val})
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise

    current_year = datetime.now().year
    annual_dividends = compute_annual_dividends_from_events(div_events, current_year=current_year)
    # Retain up to 11 completed years so 10-year consecutive non-cut streak and 5-year trend can be evaluated
    annual_dividends = annual_dividends[-11:]

    sector_en = str(info.get("sector") or "")
    sector_jp = jpx_meta.get("sector") or preset_meta.get("sector") or _translate_sector(sector_en)
    is_financial = sector_jp in FINANCIAL_SECTORS_JP or sector_en in FINANCIAL_SECTORS_EN

    name = (
        jpx_meta.get("name")
        or preset_meta.get("name")
        or custom_name
        or info.get("shortName")
        or info.get("longName")
        or code.replace(".T", "")
    )

    # 1) Annual Income Statement (Operating Income, Revenue, Net Income, Diluted/Basic EPS)
    financial_history: List[Dict[str, Any]] = []
    latest_net_income: Optional[float] = None
    eps_history: List[float] = []
    try:
        inc = ticker.income_stmt
        if inc is not None and not inc.empty:
            op_row, matched_op = _extract_statement_row(
                inc,
                ["Operating Income", "Total Operating Income As Reported", "EBIT"],
            )
            metric_label = "営業利益"
            if op_row is None and is_financial:
                op_row, matched_op = _extract_statement_row(inc, ["Pretax Income", "Net Income"])
                metric_label = "税引前利益(金融)" if matched_op == "Pretax Income" else "純利益(金融)"

            rev_row, _ = _extract_statement_row(inc, ["Total Revenue", "Operating Revenue"])
            ni_row, _ = _extract_statement_row(inc, ["Net Income", "Net Income Common Stockholders"])
            eps_row, _ = _extract_statement_row(inc, ["Diluted EPS", "Basic EPS"])

            for col in sorted(inc.columns):
                year_str = str(col)[:4]
                op_val = _safe_float(op_row.get(col)) if op_row is not None else None
                rev_val = _safe_float(rev_row.get(col)) if rev_row is not None else None
                ni_val = _safe_float(ni_row.get(col)) if ni_row is not None else None
                eps_val = _safe_float(eps_row.get(col)) if eps_row is not None else None
                if ni_val is not None:
                    latest_net_income = ni_val
                if eps_val is not None:
                    eps_history.append(eps_val)
                if op_val is not None or rev_val is not None:
                    financial_history.append(
                        {
                            "year": year_str,
                            "revenue": rev_val,
                            "operating_income": op_val,
                            "metric_label": metric_label,
                        }
                    )
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise

    # 2) Annual Balance Sheet (Equity Ratio)
    balance_history: List[Dict[str, Any]] = []
    latest_equity_ratio: Optional[float] = None
    try:
        bs = ticker.balance_sheet
        if bs is not None and not bs.empty:
            eq_row, _ = _extract_statement_row(
                bs,
                [
                    "Stockholders Equity",
                    "Common Stock Equity",
                    "Total Equity Gross Minority Interest",
                ],
            )
            assets_row, _ = _extract_statement_row(bs, ["Total Assets"])
            for col in sorted(bs.columns):
                year_str = str(col)[:4]
                eq_val = _safe_float(eq_row.get(col)) if eq_row is not None else None
                assets_val = _safe_float(assets_row.get(col)) if assets_row is not None else None
                if eq_val is not None and assets_val is not None and assets_val > 0:
                    balance_history.append(
                        {
                            "year": year_str,
                            "stockholders_equity": eq_val,
                            "total_assets": assets_val,
                        }
                    )
                    latest_equity_ratio = eq_val / assets_val
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise

    # 3) Annual Cash Flow Statement
    cashflow_history: List[Dict[str, Any]] = []
    latest_cash_div_paid: Optional[float] = None
    try:
        cf = ticker.cashflow
        if cf is not None and not cf.empty:
            ocf_row, _ = _extract_statement_row(
                cf,
                [
                    "Operating Cash Flow",
                    "Cash Flow From Continuing Operating Activities",
                    "Total Cash From Operating Activities",
                ],
            )
            fcf_row, _ = _extract_statement_row(cf, ["Free Cash Flow"])
            capex_row, _ = _extract_statement_row(cf, ["Capital Expenditure", "Purchase Of PPE"])
            div_paid_row, _ = _extract_statement_row(cf, ["Cash Dividends Paid", "Common Stock Dividend Paid"])

            for col in sorted(cf.columns):
                year_str = str(col)[:4]
                ocf_val = _safe_float(ocf_row.get(col)) if ocf_row is not None else None
                fcf_val = _safe_float(fcf_row.get(col)) if fcf_row is not None else None
                if fcf_val is None and ocf_val is not None and capex_row is not None:
                    capex = _safe_float(capex_row.get(col))
                    if capex is not None:
                        fcf_val = ocf_val + capex if capex < 0 else ocf_val - capex
                div_paid = _safe_float(div_paid_row.get(col)) if div_paid_row is not None else None
                if div_paid is not None:
                    latest_cash_div_paid = abs(div_paid)
                if ocf_val is not None:
                    cashflow_history.append(
                        {
                            "year": year_str,
                            "operating_cf": ocf_val,
                            "free_cf": fcf_val,
                        }
                    )
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise

    payout_ratio = _safe_float(info.get("payoutRatio"))
    if payout_ratio is not None and (payout_ratio < 0 or payout_ratio > 5.0):
        payout_ratio = None
    if payout_ratio is None and latest_cash_div_paid and latest_net_income and latest_net_income > 0:
        payout_ratio = latest_cash_div_paid / latest_net_income

    forward_eps = _safe_float(info.get("forwardEps"))
    trailing_eps = _safe_float(info.get("trailingEps"))
    if trailing_eps is None and eps_history:
        trailing_eps = eps_history[-1]
    avg_eps = round(sum(eps_history) / len(eps_history), 2) if eps_history else None
    eps = forward_eps if forward_eps is not None else trailing_eps
    forward_pe = _safe_float(info.get("forwardPE"))
    trailing_pe = _safe_float(info.get("trailingPE"))

    now = time.time()
    return {
        "schema_version": SCHEMA_VERSION,
        "code": code,
        "name": name,
        "sector": sector_jp,
        "sector_en": sector_en,
        "market": jpx_meta.get("market") or "",
        "scale": jpx_meta.get("scale") or "",
        "is_financial_sector": is_financial,
        "data_source": "yahoo_finance",
        "fetched_ts": now,
        "fetched_at": datetime.fromtimestamp(now, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M"),
        "current_price": price,
        "dividend_rate": _safe_float(info.get("dividendRate")),
        "market_cap": _safe_float(info.get("marketCap")),
        "per": forward_pe or trailing_pe,
        "forward_pe": forward_pe,
        "trailing_pe": trailing_pe,
        "pbr": _safe_float(info.get("priceToBook")),
        "roe": _safe_float(info.get("returnOnEquity")),
        "eps": eps,
        "forward_eps": forward_eps,
        "trailing_eps": trailing_eps,
        "avg_eps": avg_eps,
        "equity_ratio": latest_equity_ratio,
        "payout_ratio": payout_ratio,
        "annual_volatility": annual_volatility,
        "volatility_days": volatility_days,
        "operating_margin_info": _safe_float(info.get("operatingMargins")),
        "annual_dividends": annual_dividends,
        "financial_history": financial_history,
        "balance_history": balance_history,
        "cashflow_history": cashflow_history,
    }


def _translate_sector(sector_en: str) -> str:
    mapping = {
        "Technology": "情報・通信／ハイテク",
        "Communication Services": "情報・通信業",
        "Financial Services": "金融業",
        "Consumer Cyclical": "一般消費財",
        "Consumer Defensive": "生活必需品",
        "Healthcare": "医薬品・ヘルスケア",
        "Industrials": "資本財・機械",
        "Basic Materials": "素材・化学",
        "Energy": "エネルギー",
        "Utilities": "電気・ガス",
        "Real Estate": "不動産業",
    }
    return mapping.get(sector_en, sector_en or "その他")


class _SharedRateLimiter:
    """Spaces out requests across parallel workers and coordinates shared 429 cooldowns."""

    def __init__(self, delay_sec: float, cooldown_every: int = 50, cooldown_sec: float = 5.0) -> None:
        self.delay_sec = max(0.25, float(delay_sec))
        self.cooldown_every = cooldown_every
        self.cooldown_sec = cooldown_sec
        self._lock = threading.Lock()
        self._next_allowed_ts = 0.0
        self._dispatched = 0

    def wait_slot(self, stop_ev: threading.Event) -> bool:
        """Reserve the next polite request slot. Returns True if interrupted by stop_ev."""
        with self._lock:
            now = time.time()
            self._dispatched += 1
            jitter = random.uniform(-0.2, 0.2) * self.delay_sec
            step = max(0.2, self.delay_sec + jitter)
            extra = self.cooldown_sec if (self.cooldown_every > 0 and self._dispatched > 1 and self._dispatched % self.cooldown_every == 0) else 0.0
            scheduled = max(now, self._next_allowed_ts)
            self._next_allowed_ts = scheduled + step + extra
            wait_for = max(0.0, scheduled - now)

        if wait_for > 0:
            return stop_ev.wait(timeout=wait_for)
        return stop_ev.is_set()

    def apply_backoff(self, seconds: float) -> None:
        with self._lock:
            target = time.time() + seconds
            if target > self._next_allowed_ts:
                self._next_allowed_ts = target


class FetchJobManager:
    """Rate-limit-safe, controlled-parallel, pausable, resumable Yahoo Finance batch scanner."""

    def __init__(self, storage: StorageManager) -> None:
        self.storage = storage
        self._lock = threading.Lock()
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._stop_events: Dict[str, threading.Event] = {}
        self._active_job_id: Optional[str] = None

    def get_active_job(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self._active_job_id:
                return None
            job = self._jobs.get(self._active_job_id)
            if job and not job["done"]:
                return dict(job)
            return None

    def start_job(
        self,
        codes: List[str],
        force_refresh: bool = False,
        delay_sec: float = 0.9,
        concurrency: int = 2,
        cache_ttl_days: float = DEFAULT_CACHE_TTL_DAYS,
        batch_limit: int = 0,
        cooldown_every: int = 50,
        cooldown_sec: float = 4.5,
    ) -> Dict[str, Any]:
        active = self.get_active_job()
        if active:
            return active

        unique_codes: List[str] = []
        seen = set()
        for c in codes:
            if c not in seen:
                seen.add(c)
                unique_codes.append(c)

        fresh_set = (
            set()
            if force_refresh
            else self.storage.get_fresh_codes(unique_codes, ttl_days=cache_ttl_days)
        )
        pending = [c for c in unique_codes if c not in fresh_set]
        total_unfetched_before = len(pending)

        if batch_limit and batch_limit > 0 and len(pending) > batch_limit:
            to_fetch = pending[:batch_limit]
            remaining_after_batch = len(pending) - batch_limit
        else:
            to_fetch = pending
            remaining_after_batch = 0

        delay_sec = max(0.3, min(10.0, float(delay_sec)))
        concurrency = max(1, min(3, int(concurrency)))
        job_id = uuid.uuid4().hex[:10]
        stop_ev = threading.Event()

        est_per_item = max(delay_sec, 1.3 / concurrency)
        job: Dict[str, Any] = {
            "job_id": job_id,
            "total": len(to_fetch),
            "universe_total": len(unique_codes),
            "skipped_cached": len(unique_codes) - total_unfetched_before,
            "remaining_after_batch": remaining_after_batch,
            "completed": 0,
            "succeeded": 0,
            "failed": 0,
            "rate_limit_hits": 0,
            "concurrency": concurrency,
            "current_code": None,
            "current_name": None,
            "status_message": "取得準備中..." if to_fetch else "すべてキャッシュ最新済み",
            "delay_sec": delay_sec,
            "eta_seconds": round(len(to_fetch) * est_per_item) if to_fetch else 0,
            "errors": [],
            "paused": False,
            "stopped_by_user": False,
            "done": len(to_fetch) == 0,
            "started_at": time.time(),
        }

        with self._lock:
            self._jobs[job_id] = job
            self._stop_events[job_id] = stop_ev
            self._active_job_id = None if job["done"] else job_id

        if to_fetch:
            t = threading.Thread(
                target=self._run_parallel_throttled_job,
                args=(job_id, to_fetch, delay_sec, concurrency, cooldown_every, cooldown_sec, stop_ev),
                daemon=True,
            )
            t.start()

        return dict(job)

    def stop_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            ev = self._stop_events.get(job_id)
            job = self._jobs.get(job_id)
            if not job:
                return None
            if ev:
                ev.set()
            job["stopped_by_user"] = True
            job["status_message"] = "一時停止をリクエストしました（取得済み銘柄はすべてSQLite保存済み）"
            return dict(job)

    def _run_parallel_throttled_job(
        self,
        job_id: str,
        codes: List[str],
        delay_sec: float,
        concurrency: int,
        cooldown_every: int,
        cooldown_sec: float,
        stop_ev: threading.Event,
    ) -> None:
        watchlist_names = {w["code"]: w["name"] for w in self.storage.get_watchlist()}
        limiter = _SharedRateLimiter(delay_sec=delay_sec, cooldown_every=cooldown_every, cooldown_sec=cooldown_sec)
        work_q: "queue.Queue[str]" = queue.Queue()
        for c in codes:
            work_q.put(c)

        start_ts = time.time()
        rl_state = {"consecutive": 0}

        def _worker() -> None:
            while not stop_ev.is_set():
                try:
                    code = work_q.get_nowait()
                except queue.Empty:
                    return

                if limiter.wait_slot(stop_ev):
                    work_q.task_done()
                    return

                jpx_meta = self.storage.jpx.get_stock_info(code)
                display_name = (jpx_meta or {}).get("name") or watchlist_names.get(code) or code
                with self._lock:
                    job = self._jobs[job_id]
                    job["current_code"] = code
                    job["current_name"] = display_name
                    job["status_message"] = f"取得中({concurrency}並列): {code.replace('.T', '')} {display_name}"

                rec: Optional[Dict[str, Any]] = None
                err_msg: Optional[str] = None
                hit_rl = False

                for attempt in range(3):
                    if stop_ev.is_set():
                        break
                    try:
                        rec = fetch_single_ticker_yfinance(
                            code,
                            custom_name=watchlist_names.get(code),
                            jpx_meta=jpx_meta,
                        )
                        if (
                            rec.get("current_price") is None
                            and not rec.get("annual_dividends")
                            and not rec.get("financial_history")
                        ):
                            rec = None
                            err_msg = "有効データなし"
                        else:
                            err_msg = None
                        break
                    except Exception as exc:
                        if _is_rate_limit_error(exc):
                            hit_rl = True
                            wait_s = 15.0 * (2**attempt)
                            limiter.apply_backoff(wait_s)
                            with self._lock:
                                job = self._jobs[job_id]
                                job["rate_limit_hits"] += 1
                                job["status_message"] = (
                                    f"Yahoo Finance制限検知 → 全ワーカー {int(wait_s)}秒待機後に再試行 ({attempt + 1}/3)..."
                                )
                            if stop_ev.wait(timeout=wait_s):
                                err_msg = "待機中に一時停止"
                                break
                            err_msg = f"レート制限(429): {exc}"
                        else:
                            err_msg = str(exc)
                            break

                if rec is not None:
                    self.storage.set_cached(code, rec)

                with self._lock:
                    job = self._jobs[job_id]
                    if stop_ev.is_set() and rec is None:
                        work_q.task_done()
                        return

                    job["completed"] += 1
                    elapsed = max(0.1, time.time() - start_ts)
                    avg_per = elapsed / job["completed"]
                    rem = max(0, job["total"] - job["completed"])
                    job["eta_seconds"] = round(rem * avg_per)

                    if err_msg:
                        job["failed"] += 1
                        if len(job["errors"]) < 50:
                            job["errors"].append({"code": code, "name": display_name, "error": err_msg})
                        if hit_rl:
                            rl_state["consecutive"] += 1
                    else:
                        job["succeeded"] += 1
                        rl_state["consecutive"] = 0

                    if rl_state["consecutive"] >= 5:
                        stop_ev.set()
                        job["paused"] = True
                        job["status_message"] = (
                            "連続レート制限を検知したため安全のため自動一時停止しました。数分後に「続きから再開」してください。"
                        )

                work_q.task_done()

        threads = [threading.Thread(target=_worker, daemon=True) for _ in range(concurrency)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        with self._lock:
            job = self._jobs[job_id]
            if stop_ev.is_set() and not job["paused"]:
                job["paused"] = True
                job["status_message"] = (
                    f"一時停止しました（{job['succeeded']}銘柄をキャッシュ保存済。続きから再開できます）"
                )
            job["done"] = True
            job["current_code"] = None
            job["current_name"] = None
            job["eta_seconds"] = 0
            if not job["paused"]:
                rem_note = (
                    f"（未取得残り {job['remaining_after_batch']}銘柄）"
                    if job["remaining_after_batch"] > 0
                    else ""
                )
                job["status_message"] = (
                    f"スキャン完了: 成功 {job['succeeded']}銘柄 / 失敗 {job['failed']}銘柄 {rem_note}"
                )
            if self._active_job_id == job_id:
                self._active_job_id = None

    def get_status(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None
