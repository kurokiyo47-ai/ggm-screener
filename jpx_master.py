"""Official JPX (Japan Exchange Group) TSE listed stocks master loader and cache."""

from __future__ import annotations

import io
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import pandas as pd
import requests
from bs4 import BeautifulSoup

from presets import PRESET_BY_CODE, PRESET_STOCKS, normalize_jp_ticker

BUNDLED_DATA_DIR = Path(__file__).parent / "data"
DATA_DIR = Path(os.environ.get("DATA_DIR") or BUNDLED_DATA_DIR)
JPX_MASTER_PATH = DATA_DIR / "jpx_master.json"
BUNDLED_JPX_MASTER_PATH = BUNDLED_DATA_DIR / "jpx_master.json"

JPX_PAGE_URL = "https://www.jpx.co.jp/markets/statistics-equities/misc/01.html"
JPX_FALLBACK_URLS = [
    "https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xls",
    "https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xlsx",
]

# Domestic common stock markets (excludes ETF/ETN, REIT, PRO Market, Venture Fund, Foreign stocks)
MARKET_ID_MAP = {
    "プライム（内国株式）": "tse_prime",
    "スタンダード（内国株式）": "tse_standard",
    "グロース（内国株式）": "tse_growth",
}

LARGE_MID_SCALES = {"TOPIX Core30", "TOPIX Large70", "TOPIX Mid400"}

SCALE_PRIORITY = {
    "TOPIX Core30": 1,
    "TOPIX Large70": 2,
    "TOPIX Mid400": 3,
    "TOPIX Small 1": 4,
    "TOPIX Small 2": 5,
}

MARKET_PRIORITY = {
    "tse_prime": 0,
    "tse_standard": 10,
    "tse_growth": 20,
}


def liquidity_priority_key(stock: Dict[str, str]) -> Tuple[int, int, str]:
    """Sort high-liquidity flagship & large/mid-cap TSE stocks ahead of micro-caps for fast first-batch hits."""
    code = stock.get("code", "")
    is_flagship = 0 if code in PRESET_BY_CODE else 1
    m_prio = MARKET_PRIORITY.get(stock.get("market_id", ""), 30)
    s_prio = SCALE_PRIORITY.get(stock.get("scale", ""), 8)
    return (is_flagship, m_prio + s_prio, stock.get("short_code", code))

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}


def discover_jpx_excel_url(timeout: int = 15) -> str:
    """Scrape the official JPX page to find the latest data_j.xls / data_j.xlsx download link."""
    try:
        resp = requests.get(JPX_PAGE_URL, headers=HTTP_HEADERS, timeout=timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = str(a["href"])
            lower = href.lower()
            if "data_j" in lower and (lower.endswith(".xls") or lower.endswith(".xlsx")):
                return urljoin(JPX_PAGE_URL, href)
        for a in soup.find_all("a", href=True):
            href = str(a["href"])
            lower = href.lower()
            if lower.endswith(".xls") or lower.endswith(".xlsx"):
                return urljoin(JPX_PAGE_URL, href)
    except Exception:
        pass
    return JPX_FALLBACK_URLS[0]


def parse_jpx_excel_bytes(content: bytes, filename_hint: str = "data_j.xls") -> Tuple[List[Dict[str, str]], Optional[str]]:
    """Parse JPX official TSE listed stocks Excel bytes into normalized domestic equity records."""
    buf = io.BytesIO(content)
    df: Optional[pd.DataFrame] = None
    engines = ["openpyxl", "xlrd"] if filename_hint.lower().endswith(".xlsx") else ["xlrd", "openpyxl"]
    last_err: Optional[Exception] = None
    for eng in engines:
        try:
            buf.seek(0)
            df = pd.read_excel(buf, engine=eng, dtype=str)
            break
        except Exception as exc:
            last_err = exc
    if df is None:
        raise RuntimeError(f"JPX Excelファイルの解析に失敗しました: {last_err}")

    # Normalize column names
    cols = {str(c).strip(): c for c in df.columns}
    code_col = _find_col(cols, ["コード"])
    name_col = _find_col(cols, ["銘柄名"])
    market_col = _find_col(cols, ["市場・商品区分"])
    sector33_col = _find_col(cols, ["33業種区分"])
    scale_col = _find_col(cols, ["規模区分"])
    date_col = _find_col(cols, ["日付"])

    if not code_col or not name_col or not market_col:
        raise RuntimeError(f"JPXファイルの必須列が見つかりません: {list(df.columns)}")

    as_of_date: Optional[str] = None
    if date_col and not df[date_col].dropna().empty:
        raw_d = str(df[date_col].dropna().iloc[0]).strip()
        if re.fullmatch(r"\d{8}", raw_d):
            as_of_date = f"{raw_d[:4]}-{raw_d[4:6]}-{raw_d[6:8]}"
        else:
            as_of_date = raw_d

    records: List[Dict[str, str]] = []
    seen = set()
    for _, row in df.iterrows():
        market_raw = str(row.get(market_col, "")).strip()
        market_id = MARKET_ID_MAP.get(market_raw)
        if not market_id:
            continue
        raw_code = str(row.get(code_col, "")).strip()
        # Handle float-formatted codes like '7203.0'
        if raw_code.endswith(".0"):
            raw_code = raw_code[:-2]
        ticker = normalize_jp_ticker(raw_code)
        if not ticker or ticker in seen:
            continue
        seen.add(ticker)

        name = str(row.get(name_col, "")).strip()
        sector = str(row.get(sector33_col, "")).strip() if sector33_col else ""
        if not sector or sector == "-" or sector.lower() == "nan":
            sector = "その他"
        scale = str(row.get(scale_col, "")).strip() if scale_col else ""
        if scale == "-" or scale.lower() == "nan":
            scale = ""

        records.append(
            {
                "code": ticker,
                "short_code": ticker.replace(".T", ""),
                "name": name,
                "market": market_raw,
                "market_id": market_id,
                "sector": sector,
                "scale": scale,
            }
        )

    records.sort(key=lambda x: x["short_code"])
    return records, as_of_date


def _find_col(cols: Dict[str, Any], candidates: List[str]) -> Optional[Any]:
    for c in candidates:
        if c in cols:
            return cols[c]
    for k, orig in cols.items():
        for c in candidates:
            if c in k:
                return orig
    return None


class JPXMasterManager:
    """Manages the local persisted JPX TSE all-listed stocks master table."""

    def __init__(self, path: Path = JPX_MASTER_PATH) -> None:
        self.path = path
        self._stocks: List[Dict[str, str]] = []
        self._by_code: Dict[str, Dict[str, str]] = {}
        self._meta: Dict[str, Any] = {
            "loaded": False,
            "source_url": None,
            "as_of_date": None,
            "updated_at": None,
            "counts": {"tse_all": 0, "tse_prime": 0, "tse_prime_large_mid": 0, "tse_standard": 0, "tse_growth": 0},
            "sectors": [],
        }
        self._load_from_disk()

    def _load_from_disk(self) -> None:
        source_path = self.path if self.path.exists() else BUNDLED_JPX_MASTER_PATH
        if not source_path.exists():
            return
        try:
            payload = json.loads(source_path.read_text(encoding="utf-8"))
            stocks = payload.get("stocks") or []
            if stocks:
                self._apply_stocks(
                    stocks,
                    source_url=payload.get("source_url"),
                    as_of_date=payload.get("as_of_date"),
                    updated_at=payload.get("updated_at"),
                )
        except Exception:
            pass

    def _apply_stocks(
        self,
        stocks: List[Dict[str, str]],
        source_url: Optional[str],
        as_of_date: Optional[str],
        updated_at: Optional[str],
    ) -> None:
        self._stocks = stocks
        self._by_code = {s["code"]: s for s in stocks}
        prime = [s for s in stocks if s["market_id"] == "tse_prime"]
        prime_lm = [s for s in prime if s.get("scale") in LARGE_MID_SCALES]
        std = [s for s in stocks if s["market_id"] == "tse_standard"]
        growth = [s for s in stocks if s["market_id"] == "tse_growth"]
        sectors = sorted({s["sector"] for s in stocks if s.get("sector")})
        self._meta = {
            "loaded": True,
            "source_url": source_url,
            "as_of_date": as_of_date,
            "updated_at": updated_at,
            "counts": {
                "tse_all": len(stocks),
                "tse_prime": len(prime),
                "tse_prime_large_mid": len(prime_lm),
                "tse_standard": len(std),
                "tse_growth": len(growth),
            },
            "sectors": sectors,
        }

    def sync_from_jpx(self, timeout: int = 25) -> Dict[str, Any]:
        """Download the latest official TSE stock list from JPX and persist to disk."""
        urls = [discover_jpx_excel_url(timeout=12)]
        for fb in JPX_FALLBACK_URLS:
            if fb not in urls:
                urls.append(fb)

        last_err: Optional[Exception] = None
        for url in urls:
            try:
                resp = requests.get(url, headers=HTTP_HEADERS, timeout=timeout)
                resp.raise_for_status()
                stocks, as_of_date = parse_jpx_excel_bytes(resp.content, filename_hint=url)
                if len(stocks) < 100:
                    raise RuntimeError(f"取得銘柄数が少なすぎます ({len(stocks)}件)")
                updated_at = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(
                    json.dumps(
                        {
                            "source_url": url,
                            "as_of_date": as_of_date,
                            "updated_at": updated_at,
                            "stocks": stocks,
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                tmp.replace(self.path)
                self._apply_stocks(stocks, source_url=url, as_of_date=as_of_date, updated_at=updated_at)
                return self.get_meta()
            except Exception as exc:
                last_err = exc
        raise RuntimeError(f"JPX東証銘柄一覧のダウンロードに失敗しました: {last_err}")

    def get_meta(self) -> Dict[str, Any]:
        return dict(self._meta)

    def get_stock_info(self, code: str) -> Optional[Dict[str, str]]:
        return self._by_code.get(code)

    def get_codes_for_universe(self, group_id: str, sector_filter: Optional[str] = None) -> List[str]:
        """Return ticker codes for JPX market-wide groups, optionally filtered by 33-sector."""
        if not self._stocks:
            return []
        if group_id == "tse_all":
            rows = self._stocks
        elif group_id == "tse_prime":
            rows = [s for s in self._stocks if s["market_id"] == "tse_prime"]
        elif group_id == "tse_prime_large_mid":
            rows = [
                s
                for s in self._stocks
                if s["market_id"] == "tse_prime" and s.get("scale") in LARGE_MID_SCALES
            ]
        elif group_id == "tse_standard":
            rows = [s for s in self._stocks if s["market_id"] == "tse_standard"]
        elif group_id == "tse_growth":
            rows = [s for s in self._stocks if s["market_id"] == "tse_growth"]
        else:
            return []

        if sector_filter and sector_filter != "ALL":
            rows = [s for s in rows if s.get("sector") == sector_filter]
        rows = sorted(rows, key=liquidity_priority_key)
        return [s["code"] for s in rows]

    def sort_codes_by_priority(self, codes: List[str]) -> List[str]:
        """Order arbitrary ticker codes so high-liquidity Prime/TOPIX Core/Large/Mid stocks scan first."""
        def _key(code: str) -> Tuple[int, int, str]:
            info = self._by_code.get(code)
            if info:
                return liquidity_priority_key(info)
            is_flagship = 0 if code in PRESET_BY_CODE else 1
            return (is_flagship, 25, code)

        return sorted(codes, key=_key)

    def get_all_sectors(self) -> List[str]:
        if self._meta["sectors"]:
            return list(self._meta["sectors"])
        return sorted({s["sector"] for s in PRESET_STOCKS})
