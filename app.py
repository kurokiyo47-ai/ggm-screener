"""Tornado web server for Gordon Growth Model JP Screener (Mobile PWA + Render Cloud ready)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import threading
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

import tornado.ioloop
import tornado.web

from advisor import GEMINI_MODEL, generate_chat_reply
from fetcher import (
    DEFAULT_CACHE_TTL_DAYS,
    JPX_UNIVERSE_IDS,
    SCHEMA_VERSION,
    FetchJobManager,
    StorageManager,
    fetch_single_ticker_yfinance,
)
from gordon_model import YOICHI_HOLDING_PRESETS, ScreeningParams, evaluate_stock, screen_stocks
from presets import PRESET_BY_CODE, PRESET_GROUPS, PRESET_STOCKS, get_preset_codes, normalize_jp_ticker

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"


class BaseAPIHandler(tornado.web.RequestHandler):
    storage: StorageManager
    fetch_manager: FetchJobManager

    def set_default_headers(self) -> None:
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.set_header("Cache-Control", "no-store")

    def parse_json_body(self) -> Dict[str, Any]:
        if not self.request.body:
            return {}
        try:
            return json.loads(self.request.body.decode("utf-8"))
        except Exception:
            return {}

    def write_json(self, payload: Any, status: int = 200) -> None:
        self.set_status(status)
        self.write(json.dumps(payload, ensure_ascii=False))


class HealthHandler(BaseAPIHandler):
    def get(self) -> None:
        self.write_json({"status": "ok", "cache": self.storage.cache_stats()})


class IndexHandler(tornado.web.RequestHandler):
    def get(self) -> None:
        index_path = STATIC_DIR / "index.html"
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.set_header("Cache-Control", "no-cache")
        self.write(index_path.read_text(encoding="utf-8"))


class ManifestHandler(tornado.web.RequestHandler):
    def get(self) -> None:
        path = STATIC_DIR / "manifest.json"
        self.set_header("Content-Type", "application/manifest+json; charset=utf-8")
        self.write(path.read_text(encoding="utf-8"))


class ServiceWorkerHandler(tornado.web.RequestHandler):
    def get(self) -> None:
        path = STATIC_DIR / "sw.js"
        self.set_header("Content-Type", "application/javascript; charset=utf-8")
        self.set_header("Cache-Control", "no-cache")
        self.set_header("Service-Worker-Allowed", "/")
        self.write(path.read_text(encoding="utf-8"))


class AppleTouchIconHandler(tornado.web.RequestHandler):
    def get(self) -> None:
        path = STATIC_DIR / "icons" / "icon-180.png"
        self.set_header("Content-Type", "image/png")
        self.set_header("Cache-Control", "public, max-age=86400")
        self.write(path.read_bytes())


def _build_universe_groups(storage: StorageManager) -> List[Dict[str, Any]]:
    jpx_meta = storage.jpx.get_meta()
    counts = jpx_meta.get("counts", {})
    loaded = bool(jpx_meta.get("loaded"))

    return [
        {
            "id": "all",
            "label": f"東証プライム厳選50銘柄（高速実データ抽出）",
            "description": "主力高配当・高収益の代表50銘柄（並列取得で約25〜40秒）",
            "is_market_wide": False,
        },
        {
            "id": "tse_prime_large_mid",
            "label": (
                f"東証プライム大型・中型（TOPIX500: {counts.get('tse_prime_large_mid', 0):,}銘柄）"
                if loaded
                else "東証プライム大型・中型（TOPIX500）"
            ),
            "description": "TOPIX Core30 / Large70 / Mid400 対象の主力約500社",
            "is_market_wide": True,
        },
        {
            "id": "tse_prime",
            "label": (
                f"東証プライム全銘柄（{counts.get('tse_prime', 0):,}銘柄）"
                if loaded
                else "東証プライム全銘柄（JPX公式一覧）"
            ),
            "description": "JPX公式 東証プライム（内国株式）の全上場企業",
            "is_market_wide": True,
        },
        {
            "id": "tse_all",
            "label": (
                f"東証 全上場銘柄（{counts.get('tse_all', 0):,}銘柄）"
                if loaded
                else "東証 全上場銘柄（プライム+スタンダード+グロース）"
            ),
            "description": "東証プライム・スタンダード・グロース（内国株式）全銘柄",
            "is_market_wide": True,
        },
        {
            "id": "tse_standard",
            "label": (
                f"東証スタンダード全銘柄（{counts.get('tse_standard', 0):,}銘柄）"
                if loaded
                else "東証スタンダード全銘柄"
            ),
            "description": "東証スタンダード（内国株式）全銘柄",
            "is_market_wide": True,
        },
        {
            "id": "tse_growth",
            "label": (
                f"東証グロース全銘柄（{counts.get('tse_growth', 0):,}銘柄）"
                if loaded
                else "東証グロース全銘柄"
            ),
            "description": "東証グロース（内国株式）全銘柄",
            "is_market_wide": True,
        },
        {
            "id": "core_dividend",
            "label": "主力・高配当コア（30銘柄）",
            "description": PRESET_GROUPS["core_dividend"]["description"],
            "is_market_wide": False,
        },
        {
            "id": "quality_growth",
            "label": "連続増配・高収益（20銘柄）",
            "description": PRESET_GROUPS["quality_growth"]["description"],
            "is_market_wide": False,
        },
        {
            "id": "watchlist",
            "label": "マイウォッチリストのみ",
            "description": PRESET_GROUPS["watchlist"]["description"],
            "is_market_wide": False,
        },
    ]


def _get_app_passcode() -> str:
    return (os.environ.get("APP_PASSCODE") or "0000").strip() or "0000"


def _passcode_signature() -> str:
    return hashlib.sha256(f"ggm-passcode-v1:{_get_app_passcode()}".encode("utf-8")).hexdigest()[:16]


class PasscodeVerifyHandler(BaseAPIHandler):
    """Verify 4-digit app passcode against APP_PASSCODE env var (default 0000)."""

    def post(self) -> None:
        body = self.parse_json_body()
        entered = str(body.get("passcode") or "").strip()
        if entered == _get_app_passcode():
            self.write_json({"ok": True, "sig": _passcode_signature()})
        else:
            self.write_json({"ok": False, "error": "パスコードが正しくありません"}, status=401)


class PresetsHandler(BaseAPIHandler):
    def get(self) -> None:
        self.write_json(
            {
                "groups": _build_universe_groups(self.storage),
                "preset_count": len(PRESET_STOCKS),
                "jpx": self.storage.jpx.get_meta(),
                "sectors": self.storage.jpx.get_all_sectors(),
                "watchlist": self.storage.get_watchlist(),
                "cache": self.storage.cache_stats(),
                "active_job": self.fetch_manager.get_active_job(),
                "passcode_sig": _passcode_signature(),
                "yoichi_presets": YOICHI_HOLDING_PRESETS,
                "ai_engine": {
                    "gemini_enabled": bool((os.environ.get("GEMINI_API_KEY") or "").strip()),
                    "model": GEMINI_MODEL if (os.environ.get("GEMINI_API_KEY") or "").strip() else "ローカル分析エンジン",
                },
            }
        )


class JPXSyncHandler(BaseAPIHandler):
    def post(self) -> None:
        try:
            meta = self.storage.jpx.sync_from_jpx()
            self.write_json(
                {
                    "ok": True,
                    "jpx": meta,
                    "groups": _build_universe_groups(self.storage),
                    "sectors": self.storage.jpx.get_all_sectors(),
                }
            )
        except Exception as exc:
            self.write_json({"ok": False, "error": str(exc)}, status=502)


class WatchlistHandler(BaseAPIHandler):
    def post(self) -> None:
        body = self.parse_json_body()
        raw_text = str(body.get("tickers", ""))
        tokens: List[str] = []
        for line in raw_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if "," in stripped:
                parts = [p.strip() for p in stripped.split(",")]
                if len(parts) == 2 and normalize_jp_ticker(parts[0]) and not normalize_jp_ticker(parts[1]):
                    tokens.append(stripped)
                    continue
                for p in parts:
                    if p:
                        tokens.append(p)
            else:
                for p in stripped.replace(";", " ").replace("、", " ").split():
                    if p:
                        tokens.append(p)

        res = self.storage.add_watchlist_tickers(tokens)
        self.write_json(res)

    def delete(self) -> None:
        code = self.get_argument("code", "")
        if not code:
            self.write_json({"error": "code is required"}, status=400)
            return
        updated = self.storage.remove_watchlist_ticker(code)
        self.write_json({"watchlist": updated})


def _resolve_universe_codes(
    storage: StorageManager,
    group_id: str,
    include_watchlist: bool,
    sector_filter: Optional[str] = None,
) -> List[str]:
    codes: List[str] = []
    if group_id in JPX_UNIVERSE_IDS:
        codes.extend(storage.jpx.get_codes_for_universe(group_id, sector_filter=sector_filter))
    elif group_id != "watchlist":
        preset_codes = get_preset_codes(group_id)
        if sector_filter and sector_filter != "ALL":
            preset_codes = [
                c for c in preset_codes if PRESET_BY_CODE.get(c, {}).get("sector") == sector_filter
            ]
        codes.extend(preset_codes)

    if include_watchlist or group_id == "watchlist":
        codes.extend(w["code"] for w in storage.get_watchlist())

    seen = set()
    ordered: List[str] = []
    for c in codes:
        if c not in seen:
            seen.add(c)
            ordered.append(c)
    # Prioritize liquid flagship & large/mid-cap stocks so first 30s batch extracts strong candidates immediately
    if group_id != "watchlist":
        ordered = storage.jpx.sort_codes_by_priority(ordered)
    return ordered


class ScreenHandler(BaseAPIHandler):
    def post(self) -> None:
        body = self.parse_json_body()
        group_id = str(body.get("group_id", "all"))
        include_watchlist = bool(body.get("include_watchlist", True))
        sector_filter = str(body.get("sector_filter", "ALL"))
        params = ScreeningParams.from_dict(body.get("params") or {})
        is_market_wide = group_id in JPX_UNIVERSE_IDS

        codes = _resolve_universe_codes(self.storage, group_id, include_watchlist, sector_filter)
        raw_stocks, coverage = self.storage.get_stocks_for_screening(codes)
        result = screen_stocks(raw_stocks, params)
        result["cache"] = self.storage.cache_stats()
        result["coverage"] = coverage
        result["is_market_wide"] = is_market_wide
        result["jpx"] = self.storage.jpx.get_meta()
        self.write_json(result)


class FetchStartHandler(BaseAPIHandler):
    def post(self) -> None:
        body = self.parse_json_body()
        group_id = str(body.get("group_id", "all"))
        include_watchlist = bool(body.get("include_watchlist", True))
        sector_filter = str(body.get("sector_filter", "ALL"))
        force_refresh = bool(body.get("force_refresh", False))
        delay_sec = float(body.get("delay_sec", 0.9))
        concurrency = int(body.get("concurrency", 2) or 2)
        cache_ttl_days = float(body.get("cache_ttl_days", DEFAULT_CACHE_TTL_DAYS))
        batch_limit = int(body.get("batch_limit", 0) or 0)
        explicit_codes = body.get("codes")

        if isinstance(explicit_codes, list) and explicit_codes:
            codes = [c for c in (normalize_jp_ticker(str(x)) for x in explicit_codes) if c]
        else:
            if group_id in JPX_UNIVERSE_IDS and not self.storage.jpx.get_meta().get("loaded"):
                try:
                    self.storage.jpx.sync_from_jpx()
                except Exception as exc:
                    self.write_json({"error": f"JPX銘柄一覧の取得に失敗しました: {exc}"}, status=502)
                    return
            codes = _resolve_universe_codes(self.storage, group_id, include_watchlist, sector_filter)

        job = self.fetch_manager.start_job(
            codes,
            force_refresh=force_refresh,
            delay_sec=delay_sec,
            concurrency=concurrency,
            cache_ttl_days=cache_ttl_days,
            batch_limit=batch_limit,
        )
        self.write_json(job)


class MorningScanHandler(BaseAPIHandler):
    """Endpoint for GitHub Actions morning warmup: scans Prime 50 -> TOPIX500 -> TSE Prime in safe batches."""

    def _trigger(self) -> None:
        body = self.parse_json_body()
        batch_limit = int(body.get("batch_limit", self.get_argument("batch_limit", "60")) or 60)
        concurrency = int(body.get("concurrency", self.get_argument("concurrency", "2")) or 2)
        delay_sec = float(body.get("delay_sec", self.get_argument("delay_sec", "0.8")) or 0.8)
        cache_ttl_days = float(body.get("cache_ttl_days", self.get_argument("cache_ttl_days", "1")) or 1.0)

        if not self.storage.jpx.get_meta().get("loaded"):
            try:
                self.storage.jpx.sync_from_jpx()
            except Exception:
                pass

        # Prioritize curated Prime 50 -> TOPIX500 -> full TSE Prime (deduplicated)
        ordered: List[str] = []
        seen = set()
        for code in (
            get_preset_codes("all")
            + self.storage.jpx.get_codes_for_universe("tse_prime_large_mid")
            + self.storage.jpx.get_codes_for_universe("tse_prime")
        ):
            if code not in seen:
                seen.add(code)
                ordered.append(code)

        job = self.fetch_manager.start_job(
            ordered,
            force_refresh=False,
            delay_sec=delay_sec,
            concurrency=concurrency,
            cache_ttl_days=cache_ttl_days,
            batch_limit=batch_limit,
        )
        job["cache"] = self.storage.cache_stats()
        self.write_json(job)

    def post(self) -> None:
        self._trigger()

    def get(self) -> None:
        self._trigger()


class FetchStatusHandler(BaseAPIHandler):
    def get(self, job_id: str) -> None:
        status = self.fetch_manager.get_status(job_id)
        if not status:
            self.write_json({"error": "job not found"}, status=404)
            return
        status["cache"] = self.storage.cache_stats()
        self.write_json(status)


class FetchStopHandler(BaseAPIHandler):
    def post(self, job_id: str) -> None:
        status = self.fetch_manager.stop_job(job_id)
        if not status:
            self.write_json({"error": "job not found"}, status=404)
            return
        self.write_json(status)


class StockFetchNowHandler(BaseAPIHandler):
    """Synchronously fetch (or load from fresh cache) 1..5 user-specified TSE codes for direct favorites addition."""

    def post(self) -> None:
        body = self.parse_json_body()
        raw_input = body.get("codes") or body.get("tickers") or ""
        force_refresh = bool(body.get("force_refresh", False))
        params = ScreeningParams.from_dict(body.get("params") or {})

        tokens: List[str] = []
        if isinstance(raw_input, list):
            tokens = [str(x).strip() for x in raw_input if str(x).strip()]
        else:
            cleaned = str(raw_input).replace("、", ",").replace(";", ",").replace("\n", ",")
            for part in cleaned.split(","):
                for sub in part.strip().split():
                    if sub:
                        tokens.append(sub)

        valid_codes: List[str] = []
        invalid: List[str] = []
        seen = set()
        for t in tokens:
            norm = normalize_jp_ticker(t)
            if not norm:
                invalid.append(t)
            elif norm not in seen:
                seen.add(norm)
                valid_codes.append(norm)

        if not valid_codes:
            self.write_json({"ok": False, "error": "有効な4桁の証券コードを入力してください（例: 2502）", "invalid": invalid}, status=400)
            return

        # Keep direct fetch snappy (max 5 codes per call)
        valid_codes = valid_codes[:5]
        fresh_set = set() if force_refresh else self.storage.get_fresh_codes(valid_codes, ttl_days=DEFAULT_CACHE_TTL_DAYS)
        stocks_out: List[Dict[str, Any]] = []
        errors: List[Dict[str, str]] = []

        for code in valid_codes:
            rec: Optional[Dict[str, Any]] = None
            if code in fresh_set:
                rec = self.storage.get_cached(code)
            if rec is None or rec.get("schema_version", 1) < SCHEMA_VERSION:
                try:
                    jpx_meta = self.storage.jpx.get_stock_info(code)
                    fetched = fetch_single_ticker_yfinance(code, jpx_meta=jpx_meta)
                    if (
                        fetched.get("current_price") is None
                        and not fetched.get("annual_dividends")
                        and not fetched.get("financial_history")
                    ):
                        errors.append({"code": code, "error": "Yahoo Financeで該当データが見つかりませんでした"})
                        continue
                    self.storage.set_cached(code, fetched)
                    rec = fetched
                except Exception as exc:
                    errors.append({"code": code, "error": str(exc)})
                    continue
            if rec is not None:
                jpx_meta = self.storage.jpx.get_stock_info(code)
                if jpx_meta:
                    rec = dict(rec)
                    rec["name"] = jpx_meta.get("name") or rec.get("name")
                    rec["sector"] = jpx_meta.get("sector") or rec.get("sector")
                stocks_out.append(evaluate_stock(rec, params))

        self.write_json(
            {
                "ok": len(stocks_out) > 0,
                "stocks": stocks_out,
                "invalid": invalid,
                "errors": errors,
                "cache": self.storage.cache_stats(),
            }
        )


class ChatAdvisorHandler(BaseAPIHandler):
    """Investment consultation chat endpoint (local SQLite analyzer + optional Gemini 2.5 Flash)."""

    def post(self) -> None:
        body = self.parse_json_body()
        message = str(body.get("message") or "").strip()
        if not message:
            self.write_json({"error": "質問を入力してください"}, status=400)
            return

        history = body.get("history") if isinstance(body.get("history"), list) else []
        group_id = str(body.get("group_id", "all"))
        include_watchlist = bool(body.get("include_watchlist", True))
        sector_filter = str(body.get("sector_filter", "ALL"))
        params = ScreeningParams.from_dict(body.get("params") or {})

        codes = _resolve_universe_codes(self.storage, group_id, include_watchlist, sector_filter)
        # Also pull any explicitly mentioned 4-char TSE code from SQLite cache even if outside current universe
        import re as _re
        for tok in _re.findall(r"(?<![0-9A-Za-z])([0-9][0-9A-Za-z]{3})(?![0-9A-Za-z年])", message):
            norm = normalize_jp_ticker(tok)
            if norm and norm not in codes:
                codes.append(norm)
        raw_stocks, coverage = self.storage.get_stocks_for_screening(codes)
        screened = screen_stocks(raw_stocks, params)

        out = generate_chat_reply(
            message=message,
            history=history,
            results=screened["results"],
            summary=screened["summary"],
            coverage=coverage,
            params=screened["params"],
        )
        self.write_json(out)


class ExportCSVHandler(BaseAPIHandler):
    def post(self) -> None:
        body = self.parse_json_body()
        group_id = str(body.get("group_id", "all"))
        include_watchlist = bool(body.get("include_watchlist", True))
        sector_filter = str(body.get("sector_filter", "ALL"))
        passed_only = bool(body.get("passed_only", True))
        params = ScreeningParams.from_dict(body.get("params") or {})

        codes = _resolve_universe_codes(self.storage, group_id, include_watchlist, sector_filter)
        raw_stocks, _ = self.storage.get_stocks_for_screening(codes)
        screened = screen_stocks(raw_stocks, params)["results"]
        if passed_only:
            screened = [r for r in screened if r["is_undervalued"]]

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "証券コード",
                "銘柄名",
                "業種",
                "判定",
                "現在株価(円)",
                "利益モデル理論株価(円)",
                "理論PER(倍)",
                "利益モデル割安度(%)",
                "配当モデル理論株価(円)",
                "配当モデル割安度(%)",
                "年間配当D0(円)",
                "配当利回り(%)",
                "対国債配当スプレッド(%)",
                "対国債益利回りスプレッド(%)",
                "配当成長率g実績(%)",
                "配当成長率g適用(%)",
                "営業利益(億円)",
                "営業利益率(%)",
                "連続営業黒字(期)",
                "自己資本比率(%)",
                "配当性向(%)",
                "営業CF(億円)",
                "非減配年数(最大10年)",
                "過去5年配当推移",
                "年率標準偏差(%)",
                "時価総額(億円)",
                "注意バッジ",
                "総合スコア",
            ]
        )

        def _pct(v: Any) -> str:
            return f"{v * 100:.2f}" if v is not None else ""

        def _num(v: Any) -> str:
            return f"{v}" if v is not None else ""

        for r in screened:
            warns = []
            if r["yoichi_deficit"]:
                warns.append("赤字(算出対象外)")
            if r["special_profit_low_roe_warn"]:
                warns.append("特益・低ROE注意")
            if r["weak_vs_jgb_warn"]:
                warns.append("国債対比妙味薄")
            if r["high_payout_risk"]:
                warns.append("高配当性向注意")
            if r["low_equity_risk"]:
                warns.append("低自己資本比率注意")
            if r["small_cap_risk"]:
                warns.append("超小型株注意")
            if r["china_risk"]:
                warns.append("外需・中国注意")
            if r["high_volatility"]:
                warns.append("値動き荒い注意")
            writer.writerow(
                [
                    r["short_code"],
                    r["name"],
                    r["sector"],
                    "割安" if r["is_undervalued"] else "対象外",
                    _num(r["current_price"]),
                    "赤字" if r["yoichi_deficit"] else _num(r["yoichi_intrinsic_price"]),
                    _num(r["yoichi_theoretical_per"]),
                    _pct(r["yoichi_margin_of_safety"]),
                    _num(r["dividend_intrinsic_price"]),
                    _pct(r["dividend_margin_of_safety"]),
                    _num(r["d0"]),
                    _pct(r["dividend_yield"]),
                    _pct(r["div_spread_jgb"]),
                    _pct(r["earnings_spread_jgb"]),
                    _pct(r["g_raw"]),
                    _pct(r["g_used"]),
                    _num(r["op_income_oku"]),
                    _pct(r["op_margin"]),
                    r["consecutive_profitable_years"],
                    _pct(r["equity_ratio"]),
                    _pct(r["payout_ratio"]),
                    _num(r["ocf_oku"]),
                    r["consecutive_non_cut_years"],
                    r["div_trend_5y_str"],
                    _pct(r["annual_volatility"]),
                    _num(r["market_cap_oku"]),
                    " / ".join(warns),
                    r["score"],
                ]
            )

        csv_bytes = buf.getvalue().encode("utf-8-sig")
        self.set_header("Content-Type", "text/csv; charset=utf-8")
        self.set_header("Content-Disposition", 'attachment; filename="gordon_screener_jp.csv"')
        self.write(csv_bytes)


def make_app(storage: Optional[StorageManager] = None, auto_sync_jpx: bool = False) -> tornado.web.Application:
    storage = storage or StorageManager()
    fetch_manager = FetchJobManager(storage)

    if auto_sync_jpx and not storage.jpx.get_meta().get("loaded"):
        def _bg_sync() -> None:
            try:
                storage.jpx.sync_from_jpx()
                print("Auto-synced JPX TSE master list on startup.", flush=True)
            except Exception as exc:
                print(f"Background JPX sync skipped: {exc}", flush=True)

        threading.Thread(target=_bg_sync, daemon=True).start()

    class _Health(HealthHandler):
        pass

    class _Presets(PresetsHandler):
        pass

    class _JPXSync(JPXSyncHandler):
        pass

    class _Watchlist(WatchlistHandler):
        pass

    class _Screen(ScreenHandler):
        pass

    class _FetchStart(FetchStartHandler):
        pass

    class _MorningScan(MorningScanHandler):
        pass

    class _FetchStatus(FetchStatusHandler):
        pass

    class _FetchStop(FetchStopHandler):
        pass

    class _PasscodeVerify(PasscodeVerifyHandler):
        pass

    class _ChatAdvisor(ChatAdvisorHandler):
        pass

    class _StockFetchNow(StockFetchNowHandler):
        pass

    class _ExportCSV(ExportCSVHandler):
        pass

    for cls in (
        _Health,
        _Presets,
        _PasscodeVerify,
        _JPXSync,
        _Watchlist,
        _Screen,
        _FetchStart,
        _MorningScan,
        _FetchStatus,
        _FetchStop,
        _StockFetchNow,
        _ChatAdvisor,
        _ExportCSV,
    ):
        cls.storage = storage
        cls.fetch_manager = fetch_manager

    return tornado.web.Application(
        [
            (r"/", IndexHandler),
            (r"/healthz", _Health),
            (r"/manifest.json", ManifestHandler),
            (r"/sw.js", ServiceWorkerHandler),
            (r"/apple-touch-icon\.png", AppleTouchIconHandler),
            (r"/api/presets", _Presets),
            (r"/api/passcode/verify", _PasscodeVerify),
            (r"/api/jpx/sync", _JPXSync),
            (r"/api/watchlist", _Watchlist),
            (r"/api/screen", _Screen),
            (r"/api/fetch", _FetchStart),
            (r"/api/stock/fetch-now", _StockFetchNow),
            (r"/api/morning-scan", _MorningScan),
            (r"/api/fetch/status/([a-zA-Z0-9]+)", _FetchStatus),
            (r"/api/fetch/stop/([a-zA-Z0-9]+)", _FetchStop),
            (r"/api/chat", _ChatAdvisor),
            (r"/api/export/csv", _ExportCSV),
            (r"/static/(.*)", tornado.web.StaticFileHandler, {"path": str(STATIC_DIR)}),
        ],
        debug=False,
    )


def main() -> None:
    env_port = os.environ.get("PORT")
    default_port = int(env_port) if env_port and env_port.isdigit() else 8080
    default_host = os.environ.get("HOST") or ("0.0.0.0" if (env_port or os.environ.get("RENDER")) else "127.0.0.1")

    parser = argparse.ArgumentParser(description="Gordon Growth Model JP Stock Screener")
    parser.add_argument("--host", default=default_host, help="Host to bind")
    parser.add_argument("--port", type=int, default=default_port, help="Port to bind")
    parser.add_argument("--open", action="store_true", help="Open browser automatically")
    args = parser.parse_args()

    app = make_app(auto_sync_jpx=True)
    app.listen(args.port, address=args.host)
    url = f"http://{args.host}:{args.port}"
    print(f"Gordon Growth Screener JP running at {url}", flush=True)
    if args.open:
        webbrowser.open(url)
    tornado.ioloop.IOLoop.current().start()


if __name__ == "__main__":
    main()
