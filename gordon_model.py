"""Gordon Growth Model (DDM), operating profit, financial health, dividend stability, and China-risk screening engine."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from presets import FINANCIAL_SECTORS_EN, FINANCIAL_SECTORS_JP, PRESET_BY_CODE

# Foreign-demand / China-sensitive TSE 33-sectors
CHINA_RISK_SECTORS_JP = {
    "機械",
    "電気機器",
    "化学",
    "鉄鋼",
    "非鉄金属",
    "精密機器",
    "輸送用機器",
}

# Representative China-exposed flagship TSE stocks (including non-manufacturing / consumer / shipping)
CHINA_RISK_FLAGSHIP_CODES = {
    "6954.T",  # ファナック
    "6506.T",  # 安川電機
    "6273.T",  # SMC
    "6861.T",  # キーエンス
    "8035.T",  # 東京エレクトロン
    "6981.T",  # 村田製作所
    "6762.T",  # TDK
    "6367.T",  # ダイキン工業
    "6301.T",  # 小松製作所
    "6305.T",  # 日立建機
    "6920.T",  # レーザーテック
    "6146.T",  # ディスコ
    "6857.T",  # アドバンテスト
    "6645.T",  # オムロン
    "7701.T",  # 島津製作所
    "7203.T",  # トヨタ自動車
    "7267.T",  # 本田技研工業
    "7201.T",  # 日産自動車
    "5401.T",  # 日本製鉄
    "4063.T",  # 信越化学工業
    "4911.T",  # 資生堂
    "9983.T",  # ファーストリテイリング
    "7453.T",  # 良品計画
    "8113.T",  # ユニ・チャーム
    "2267.T",  # ヤクルト本社
    "7956.T",  # ピジョン
    "9101.T",  # 日本郵船
    "9104.T",  # 商船三井
    "9107.T",  # 川崎汽船
    "4543.T",  # テルモ
}


def detect_china_risk(code: str, sector: str) -> Tuple[bool, Optional[str]]:
    """Return (is_china_risk, reason) based on TSE 33-sector and flagship China-exposed stocks."""
    if code in CHINA_RISK_FLAGSHIP_CODES:
        if sector in CHINA_RISK_SECTORS_JP:
            return True, f"外需・中国主力({sector})"
        return True, "中国関連主力株"
    if sector in CHINA_RISK_SECTORS_JP:
        return True, f"外需業種({sector})"
    return False, None


# Yoichi Mode Holding Period Presets (based on 70-year market return/std references)
YOICHI_HOLDING_PRESETS: Dict[int, Dict[str, Any]] = {
    5: {
        "years": 5,
        "label": "5年（ハイリスク・ハイリターン）",
        "r": 0.080,
        "g_cap": 0.020,
        "ref_std_70y": 0.113,
        "max_per": round(1.0 / (0.080 - 0.020), 1),  # 16.7x
    },
    10: {
        "years": 10,
        "label": "10年（標準）",
        "r": 0.072,
        "g_cap": 0.020,
        "ref_std_70y": 0.082,
        "max_per": round(1.0 / (0.072 - 0.020), 1),  # 19.2x
    },
    20: {
        "years": 20,
        "label": "20年（ローリスク・ローリターン）",
        "r": 0.063,
        "g_cap": 0.018,
        "ref_std_70y": 0.063,
        "max_per": round(1.0 / (0.063 - 0.018), 1),  # 22.2x
    },
}


@dataclass
class ScreeningParams:
    """User-configurable parameters for Yoichi Mode (Earnings Model) + Dividend Model (GGM) + Financial Badges."""

    # Valuation Mode: "yoichi" (default) | "dividend"
    valuation_mode: str = "yoichi"
    holding_period: int = 10  # 5 | 10 | 20 years
    yoichi_r: float = 0.072  # Required return for Yoichi earnings model (10Y default: 7.2%)
    yoichi_g_cap: float = 0.020  # Growth cap for Yoichi earnings model (10Y default: 2.0%)
    yoichi_min_spread: float = 0.035  # Hard lower-bound guard on (r - g) >= 3.5%
    jgb_10y_yield: float = 0.0266  # 10Y JGB benchmark yield (default 2.66%)
    deposit_rate: float = 0.003  # Time deposit reference rate (default 0.30%)

    # Traditional Dividend Model (GGM) — preserved alongside Yoichi Mode
    discount_rate: float = 0.052  # r = 5.2%
    g_cap: float = 0.02  # Base upper cap for historical dividend trend g = 2.0%
    g_cap_bonus: float = 0.028  # Bonus upper cap = 2.8% for 5Y+ non-cut or upward dividend-growth stocks
    g_years: int = 5  # Historical lookback window in years (3, 4, or 5)
    min_spread: float = 0.005  # Minimum r - g spread (0.5%) to avoid divergence
    min_margin_of_safety: float = 0.05  # Minimum (P* - P) / P* = 5.0%
    exclude_dividend_cut: bool = False  # Exclude stocks with negative latest YoY dividend change
    clamp_negative_g_zero: bool = False  # Optional: floor negative g at 0% instead of using negative g

    # Operating Profit Quality (used for traditional mode & scoring/badges)
    min_operating_margin: float = 0.07  # Minimum operating margin = 7.0%
    min_operating_income_oku: float = 100.0  # Minimum latest operating income in 億円 (100M JPY)
    min_profitable_years: int = 3  # Minimum consecutive profitable fiscal years
    require_op_growth: bool = False  # Require positive latest YoY operating income growth
    include_financials: bool = True  # Include banks/insurers (using pretax income fallback)

    # Financial Health & Cash Flow
    min_equity_ratio: float = 0.35  # Reference equity ratio = 35.0%
    exempt_financials_equity: bool = False
    enable_payout_limit: bool = True
    max_payout_ratio: float = 0.65
    require_positive_ocf: bool = True
    min_positive_ocf_years: int = 3
    require_ocf_ge_op: bool = False

    # Top-Bar Filters — ALL OFF by default so candidates like 2502 & 5857 are never silently dropped
    exclude_china_risk: bool = False  # 内需中心のみ表示（初期OFF）
    require_5y_non_cut: bool = False  # 過去5年減配なしのみ表示（初期OFF）
    exclude_high_payout_70: bool = False  # 配当性向70%以上を除外（初期OFF・バッジ表示）
    exclude_small_cap_100: bool = False  # 時価総額100億円未満を除外（初期OFF・バッジ表示）
    require_low_volatility_22: bool = False  # 年率標準偏差22%以下のみ（初期OFF・バッジ表示）

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScreeningParams":
        def _f(key: str, default: float) -> float:
            try:
                val = data.get(key, default)
                return float(val) if val is not None else default
            except (TypeError, ValueError):
                return default

        def _i(key: str, default: int) -> int:
            try:
                val = data.get(key, default)
                return int(val) if val is not None else default
            except (TypeError, ValueError):
                return default

        def _b(key: str, default: bool) -> bool:
            val = data.get(key, default)
            if isinstance(val, bool):
                return val
            if isinstance(val, str):
                return val.lower() in ("true", "1", "yes", "on")
            return bool(val) if val is not None else default

        mode = str(data.get("valuation_mode") or "yoichi").strip().lower()
        if mode not in ("yoichi", "dividend"):
            mode = "yoichi"

        hp = _i("holding_period", 10)
        if hp not in YOICHI_HOLDING_PRESETS:
            hp = 10
        hp_preset = YOICHI_HOLDING_PRESETS[hp]

        return cls(
            valuation_mode=mode,
            holding_period=hp,
            yoichi_r=max(0.035, min(0.25, _f("yoichi_r", hp_preset["r"]))),
            yoichi_g_cap=max(0.0, min(0.10, _f("yoichi_g_cap", hp_preset["g_cap"]))),
            yoichi_min_spread=max(0.035, min(0.10, _f("yoichi_min_spread", 0.035))),
            jgb_10y_yield=max(0.0, min(0.15, _f("jgb_10y_yield", 0.0266))),
            deposit_rate=max(0.0, min(0.10, _f("deposit_rate", 0.003))),
            discount_rate=max(0.01, min(0.30, _f("discount_rate", 0.052))),
            g_cap=max(0.0, min(0.15, _f("g_cap", 0.02))),
            g_cap_bonus=max(0.0, min(0.15, _f("g_cap_bonus", 0.028))),
            g_years=max(2, min(10, _i("g_years", 5))),
            min_spread=max(0.0025, min(0.05, _f("min_spread", 0.005))),
            min_margin_of_safety=max(-1.0, min(0.95, _f("min_margin_of_safety", 0.05))),
            exclude_dividend_cut=_b("exclude_dividend_cut", False),
            clamp_negative_g_zero=_b("clamp_negative_g_zero", False),
            min_operating_margin=max(0.0, min(0.80, _f("min_operating_margin", 0.07))),
            min_operating_income_oku=max(0.0, _f("min_operating_income_oku", 100.0)),
            min_profitable_years=max(1, min(5, _i("min_profitable_years", 3))),
            require_op_growth=_b("require_op_growth", False),
            include_financials=_b("include_financials", True),
            min_equity_ratio=max(0.0, min(0.95, _f("min_equity_ratio", 0.35))),
            exempt_financials_equity=_b("exempt_financials_equity", False),
            enable_payout_limit=_b("enable_payout_limit", True),
            max_payout_ratio=max(0.10, min(2.00, _f("max_payout_ratio", 0.65))),
            require_positive_ocf=_b("require_positive_ocf", True),
            min_positive_ocf_years=max(1, min(5, _i("min_positive_ocf_years", 3))),
            require_ocf_ge_op=_b("require_ocf_ge_op", False),
            exclude_china_risk=_b("exclude_china_risk", False),
            require_5y_non_cut=_b("require_5y_non_cut", False),
            exclude_high_payout_70=_b("exclude_high_payout_70", False),
            exclude_small_cap_100=_b("exclude_small_cap_100", False),
            require_low_volatility_22=_b("require_low_volatility_22", False),
        )


def compute_annual_dividends_from_events(
    events: List[Dict[str, Any]],
    current_year: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Aggregate split-adjusted dividend payment events into completed annual sums."""
    if not events:
        return []

    by_year: Dict[int, List[float]] = {}
    for ev in events:
        date_str = str(ev.get("date", ""))
        amt = ev.get("amount")
        if len(date_str) < 4 or amt is None:
            continue
        try:
            year = int(date_str[:4])
            val = float(amt)
        except (TypeError, ValueError):
            continue
        if val <= 0 or math.isnan(val) or math.isinf(val):
            continue
        by_year.setdefault(year, []).append(val)

    if not by_year:
        return []

    sorted_years = sorted(by_year.keys())
    ref_years = sorted_years[:-1] if len(sorted_years) >= 3 else sorted_years
    counts = sorted(len(by_year[y]) for y in ref_years)
    median_count = counts[len(counts) // 2] if counts else 1

    latest_year = sorted_years[-1]
    result: List[Dict[str, Any]] = []
    for y in sorted_years:
        payments = by_year[y]
        if current_year is not None and y >= current_year and len(payments) < median_count:
            continue
        if current_year is None and y == latest_year and median_count >= 2 and len(payments) < median_count:
            continue
        result.append(
            {
                "year": y,
                "amount": round(sum(payments), 4),
                "payments": len(payments),
            }
        )
    return result


def _fmt_div_val(v: float) -> str:
    if v >= 10 and abs(v - round(v)) < 0.05:
        return str(int(round(v)))
    if abs(v - round(v)) < 0.01:
        return str(int(round(v)))
    return f"{v:.1f}"


def _log_linear_trend_growth(points: List[Dict[str, Any]]) -> Optional[float]:
    """Compute smoothed annual exponential growth rate via log-linear OLS over (year, amount).

    Naturally dampens one-off special/commemorative dividend spikes compared to naive 2-point CAGR.
    """
    valid = [(float(p["year"]), float(p["amount"])) for p in points if p["amount"] > 0]
    if len(valid) < 2:
        return None
    if len(valid) == 2:
        span = valid[1][0] - valid[0][0]
        if span <= 0:
            return None
        return (valid[1][1] / valid[0][1]) ** (1.0 / span) - 1.0

    xs = [p[0] for p in valid]
    ys = [math.log(p[1]) for p in valid]
    x_mean = sum(xs) / len(xs)
    y_mean = sum(ys) / len(ys)
    num = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys))
    den = sum((x - x_mean) ** 2 for x in xs)
    if den <= 1e-12:
        return None
    slope = num / den
    return math.exp(slope) - 1.0


def compute_dividend_metrics(
    annual_dividends: List[Dict[str, Any]],
    lookback_years: int = 5,
) -> Dict[str, Any]:
    """Compute smoothed dividend trend g, 10-year non-cut streak, 5-year trend string, and single-year spike flag."""
    clean = [
        {"year": int(d["year"]), "amount": float(d["amount"])}
        for d in annual_dividends
        if d.get("amount") is not None and float(d["amount"]) > 0
    ]
    clean.sort(key=lambda x: x["year"])

    if not clean:
        return {
            "g_raw": None,
            "cagr_span_years": 0,
            "cagr_start_year": None,
            "cagr_end_year": None,
            "latest_annual_div": None,
            "prev_annual_div": None,
            "latest_div_yoy": None,
            "dividend_cut": False,
            "consecutive_non_cut_years": 0,
            "no_cut_5y": False,
            "div_trend_5y_str": "",
            "single_year_div_spike": False,
            "single_year_div_spike_pct": None,
            "div_history_years": 0,
        }

    latest = clean[-1]
    prev_div: Optional[float] = clean[-2]["amount"] if len(clean) >= 2 else None
    latest_yoy: Optional[float] = None
    dividend_cut = False
    if prev_div and prev_div > 0:
        latest_yoy = (latest["amount"] - prev_div) / prev_div
        dividend_cut = latest_yoy < -0.01

    # Consecutive non-cut years (up to 10 years). If latest year cut, streak is 0.
    if dividend_cut:
        non_cut = 0
    else:
        non_cut = 1
        for i in range(len(clean) - 1, 0, -1):
            if clean[i]["amount"] >= clean[i - 1]["amount"] * 0.99:
                non_cut += 1
            else:
                break
        non_cut = min(10, non_cut)

    no_cut_5y = len(clean) >= 5 and non_cut >= 5

    # Last 5 completed years formatted string e.g. "50→55→60→60→65円"
    last_5 = clean[-5:]
    div_trend_5y_str = "→".join(_fmt_div_val(d["amount"]) for d in last_5) + "円" if last_5 else ""

    # Single-year special/commemorative dividend spike flag (>= +30% YoY in latest year)
    single_year_div_spike = bool(latest_yoy is not None and latest_yoy >= 0.30)

    # Select window up to lookback_years (e.g., last 5–6 completed annual points) for smoothed trend g
    target_start_year = latest["year"] - lookback_years
    window = [d for d in clean if d["year"] >= target_start_year]
    if len(window) < 2 and len(clean) >= 2:
        window = clean[-2:]

    g_raw: Optional[float] = _log_linear_trend_growth(window)
    start_year = window[0]["year"] if len(window) >= 2 else None
    span = (latest["year"] - start_year) if start_year is not None else 0

    return {
        "g_raw": g_raw,
        "cagr_span_years": span,
        "cagr_start_year": start_year,
        "cagr_end_year": latest["year"],
        "latest_annual_div": latest["amount"],
        "prev_annual_div": prev_div,
        "latest_div_yoy": latest_yoy,
        "dividend_cut": dividend_cut,
        "consecutive_non_cut_years": non_cut,
        "no_cut_5y": no_cut_5y,
        "div_trend_5y_str": div_trend_5y_str,
        "single_year_div_spike": single_year_div_spike,
        "single_year_div_spike_pct": latest_yoy if single_year_div_spike else None,
        "div_history_years": len(clean),
    }


def compute_operating_profit_metrics(
    financial_history: List[Dict[str, Any]],
    fallback_margin: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute operating income quality metrics from annual financial history."""
    valid = [
        row
        for row in financial_history
        if row.get("operating_income") is not None
        and not math.isnan(float(row["operating_income"]))
    ]
    valid.sort(key=lambda x: str(x["year"]))

    if not valid:
        return {
            "latest_op_income_jpy": None,
            "latest_op_income_oku": None,
            "latest_revenue_oku": None,
            "latest_op_margin": fallback_margin,
            "avg_op_margin": fallback_margin,
            "consecutive_profitable_years": 0,
            "total_financial_years": 0,
            "op_yoy_growth": None,
            "op_cagr": None,
            "metric_label": "営業利益",
        }

    latest = valid[-1]
    latest_op = float(latest["operating_income"])
    latest_rev = float(latest["revenue"]) if latest.get("revenue") else None
    metric_label = str(latest.get("metric_label") or "営業利益")

    latest_margin: Optional[float] = None
    if latest_rev and latest_rev > 0:
        latest_margin = latest_op / latest_rev
    elif fallback_margin is not None:
        latest_margin = fallback_margin

    margins: List[float] = []
    for row in valid:
        rev = row.get("revenue")
        op = row.get("operating_income")
        if rev and float(rev) > 0 and op is not None:
            margins.append(float(op) / float(rev))
    avg_margin = sum(margins) / len(margins) if margins else latest_margin

    consec_profit = 0
    for row in reversed(valid):
        if float(row["operating_income"]) > 0:
            consec_profit += 1
        else:
            break

    op_yoy: Optional[float] = None
    if len(valid) >= 2:
        prev_op = float(valid[-2]["operating_income"])
        if prev_op > 0:
            op_yoy = (latest_op - prev_op) / prev_op

    op_cagr: Optional[float] = None
    if len(valid) >= 2:
        first_op = float(valid[0]["operating_income"])
        periods = len(valid) - 1
        if first_op > 0 and latest_op > 0 and periods >= 1:
            op_cagr = (latest_op / first_op) ** (1.0 / periods) - 1.0

    return {
        "latest_op_income_jpy": latest_op,
        "latest_op_income_oku": latest_op / 1e8,
        "latest_revenue_oku": (latest_rev / 1e8) if latest_rev is not None else None,
        "latest_op_margin": latest_margin,
        "avg_op_margin": avg_margin,
        "consecutive_profitable_years": consec_profit,
        "total_financial_years": len(valid),
        "op_yoy_growth": op_yoy,
        "op_cagr": op_cagr,
        "metric_label": metric_label,
    }


def compute_cashflow_metrics(
    cashflow_history: List[Dict[str, Any]],
    latest_op_income_jpy: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute Operating Cash Flow and Free Cash Flow quality metrics."""
    valid = [
        row
        for row in cashflow_history
        if row.get("operating_cf") is not None
        and not math.isnan(float(row["operating_cf"]))
    ]
    valid.sort(key=lambda x: str(x["year"]))

    if not valid:
        return {
            "latest_ocf_jpy": None,
            "latest_ocf_oku": None,
            "latest_fcf_oku": None,
            "consecutive_positive_ocf_years": 0,
            "total_ocf_years": 0,
            "ocf_to_op_ratio": None,
        }

    latest = valid[-1]
    latest_ocf = float(latest["operating_cf"])
    latest_fcf = float(latest["free_cf"]) if latest.get("free_cf") is not None else None

    consec_pos = 0
    for row in reversed(valid):
        if float(row["operating_cf"]) > 0:
            consec_pos += 1
        else:
            break

    ocf_to_op: Optional[float] = None
    if latest_op_income_jpy and latest_op_income_jpy > 0:
        ocf_to_op = latest_ocf / latest_op_income_jpy

    return {
        "latest_ocf_jpy": latest_ocf,
        "latest_ocf_oku": latest_ocf / 1e8,
        "latest_fcf_oku": (latest_fcf / 1e8) if latest_fcf is not None else None,
        "consecutive_positive_ocf_years": consec_pos,
        "total_ocf_years": len(valid),
        "ocf_to_op_ratio": ocf_to_op,
    }


def compute_equity_metrics(
    balance_history: List[Dict[str, Any]],
    fallback_equity_ratio: Optional[float] = None,
) -> Dict[str, Any]:
    """Extract latest equity ratio, equity amount, and total assets from annual balance sheet history."""
    valid = [
        row
        for row in balance_history
        if row.get("stockholders_equity") is not None
        and row.get("total_assets") is not None
        and float(row["total_assets"]) > 0
    ]
    valid.sort(key=lambda x: str(x["year"]))

    if not valid:
        return {
            "equity_ratio": fallback_equity_ratio,
            "equity_oku": None,
            "total_assets_oku": None,
            "equity_ratio_yoy_diff": None,
        }

    latest = valid[-1]
    eq = float(latest["stockholders_equity"])
    assets = float(latest["total_assets"])
    ratio = eq / assets

    yoy_diff: Optional[float] = None
    if len(valid) >= 2:
        prev = valid[-2]
        prev_ratio = float(prev["stockholders_equity"]) / float(prev["total_assets"])
        yoy_diff = ratio - prev_ratio

    return {
        "equity_ratio": ratio,
        "equity_oku": eq / 1e8,
        "total_assets_oku": assets / 1e8,
        "equity_ratio_yoy_diff": yoy_diff,
    }


def build_sensitivity_matrix(
    d0: Optional[float],
    base_r: float,
    base_g: Optional[float],
    current_price: Optional[float],
    min_spread: float = 0.005,
) -> Dict[str, Any]:
    """Generate a 5x5 sensitivity matrix of Gordon intrinsic prices across r and g."""
    if not d0 or d0 <= 0 or base_g is None:
        return {"r_values": [], "g_values": [], "rows": []}

    r_offsets = [-0.015, -0.0075, 0.0, 0.0075, 0.015]
    g_offsets = [-0.015, -0.0075, 0.0, 0.0075, 0.015]

    r_values = [round(max(0.02, base_r + dr), 4) for dr in r_offsets]
    g_values = [round(base_g + dg, 4) for dg in g_offsets]

    rows = []
    for r in r_values:
        cells = []
        for g in g_values:
            if r - g < min_spread:
                cells.append({"price": None, "mos": None})
            else:
                p_star = d0 * (1.0 + g) / (r - g)
                mos = (p_star - current_price) / p_star if (current_price and p_star > 0) else None
                cells.append({"price": round(p_star, 1), "mos": round(mos, 4) if mos is not None else None})
        rows.append({"r": r, "cells": cells})

    return {"r_values": r_values, "g_values": g_values, "rows": rows}


def evaluate_stock(stock: Dict[str, Any], params: ScreeningParams) -> Dict[str, Any]:
    """Evaluate a single stock record with stabilized Gordon Growth, operating profit, financial health, and China risk."""
    code = stock["code"]
    preset_meta = PRESET_BY_CODE.get(code, {})
    name = stock.get("name") or preset_meta.get("name") or code
    sector = stock.get("sector") or preset_meta.get("sector") or "その他"
    sector_en = stock.get("sector_en") or ""
    is_financial = (
        sector in FINANCIAL_SECTORS_JP
        or sector_en in FINANCIAL_SECTORS_EN
        or bool(stock.get("is_financial_sector"))
    )
    china_risk, china_risk_reason = detect_china_risk(code, sector)

    price = stock.get("current_price")
    price = float(price) if price is not None and float(price) > 0 else None

    annual_divs = stock.get("annual_dividends") or []
    div_metrics = compute_dividend_metrics(annual_divs, lookback_years=params.g_years)

    # Select raw D0 (current annual dividend per share)
    forward_div = stock.get("dividend_rate")
    latest_hist_div = div_metrics["latest_annual_div"]
    prev_hist_div = div_metrics["prev_annual_div"]
    d0_raw: Optional[float] = None
    d0_source = "実績年間配当"
    if forward_div is not None and float(forward_div) > 0:
        f_div = float(forward_div)
        if latest_hist_div and latest_hist_div > 0:
            ratio = f_div / latest_hist_div
            if 0.25 <= ratio <= 4.0:
                d0_raw = f_div
                d0_source = "予想/直近年間配当"
            else:
                d0_raw = latest_hist_div
        else:
            d0_raw = f_div
            d0_source = "予想/直近年間配当"
    elif latest_hist_div and latest_hist_div > 0:
        d0_raw = latest_hist_div

    # Also detect single-year spike if forward D0 jumped >= +30% above latest completed year
    single_year_div_spike = div_metrics["single_year_div_spike"]
    spike_pct = div_metrics["single_year_div_spike_pct"]
    spike_baseline: Optional[float] = prev_hist_div
    if not single_year_div_spike and d0_raw and latest_hist_div and latest_hist_div > 0:
        fwd_jump = (d0_raw - latest_hist_div) / latest_hist_div
        if fwd_jump >= 0.30:
            single_year_div_spike = True
            spike_pct = fwd_jump
            spike_baseline = latest_hist_div

    # Stabilize D0 for theoretical price when a single-year >=30% special/commemorative dividend spike occurs
    d0_for_ggm = d0_raw
    d0_stabilized = False
    if single_year_div_spike and d0_raw and spike_baseline and spike_baseline > 0:
        capped_base = spike_baseline * 1.15
        if d0_raw > capped_base:
            d0_for_ggm = capped_base
            d0_stabilized = True

    # Historical smoothed dividend trend g with growth-bonus upper cap
    # Stocks with 5Y+ non-cut OR steady upward dividend growth (3Y+ non-cut & trend >= +2%/yr) earn the 2.8% bonus cap
    g_raw = div_metrics["g_raw"]
    g_used: Optional[float] = None
    g_capped = False
    g_cap_reason: Optional[str] = None
    g_growth_bonus_applied = False

    qualifies_growth_bonus = bool(
        div_metrics["no_cut_5y"]
        or (
            not div_metrics["dividend_cut"]
            and div_metrics["consecutive_non_cut_years"] >= 3
            and g_raw is not None
            and g_raw >= 0.02
        )
    )
    effective_g_cap = max(params.g_cap, params.g_cap_bonus) if qualifies_growth_bonus else params.g_cap

    if g_raw is not None:
        g_candidate = g_raw
        if params.clamp_negative_g_zero and g_candidate < 0:
            g_candidate = 0.0
            g_cap_reason = "マイナス成長を0%補正"
        max_allowed_g = min(effective_g_cap, params.discount_rate - params.min_spread)
        if g_candidate > max_allowed_g:
            g_used = max_allowed_g
            g_capped = True
            if effective_g_cap <= params.discount_rate - params.min_spread:
                if qualifies_growth_bonus and effective_g_cap > params.g_cap:
                    g_growth_bonus_applied = True
                    g_cap_reason = f"連続増配ボーナス上限({effective_g_cap * 100:.1f}%)適用"
                else:
                    g_cap_reason = f"上限キャップ({effective_g_cap * 100:.1f}%)適用"
            else:
                g_cap_reason = f"r-g下限({params.min_spread * 100:.1f}%)適用"
        else:
            g_used = g_candidate
            if qualifies_growth_bonus and g_used > params.g_cap:
                g_growth_bonus_applied = True
                g_cap_reason = f"連続増配ボーナス枠({effective_g_cap * 100:.1f}%)内"

    # =====================================================================
    # 1) Traditional Dividend Model (GGM): D0 * (1 + g) / (r - g)
    # =====================================================================
    dividend_intrinsic_price: Optional[float] = None
    dividend_margin_of_safety: Optional[float] = None
    dividend_upside_pct: Optional[float] = None
    dividend_yield: Optional[float] = None
    implied_g: Optional[float] = None

    if price and d0_raw:
        dividend_yield = d0_raw / price
    if price and d0_for_ggm:
        implied_g = (params.discount_rate * price - d0_for_ggm) / (price + d0_for_ggm)

    if d0_for_ggm and d0_for_ggm > 0 and g_used is not None and (params.discount_rate - g_used) >= params.min_spread:
        dividend_intrinsic_price = d0_for_ggm * (1.0 + g_used) / (params.discount_rate - g_used)
        if price and dividend_intrinsic_price > 0:
            dividend_margin_of_safety = (dividend_intrinsic_price - price) / dividend_intrinsic_price
            dividend_upside_pct = (dividend_intrinsic_price - price) / price

    # =====================================================================
    # 2) Yoichi Mode Earnings Model (動画953回): EPS / (r - g) & 理論PER = 1 / (r - g)
    # =====================================================================
    def _clean_num(val: Any) -> Optional[float]:
        if val is None:
            return None
        try:
            f = float(val)
            return None if (math.isnan(f) or math.isinf(f)) else f
        except (TypeError, ValueError):
            return None

    forward_eps = _clean_num(stock.get("forward_eps"))
    trailing_eps = _clean_num(stock.get("trailing_eps"))
    avg_eps = _clean_num(stock.get("avg_eps"))
    legacy_eps = _clean_num(stock.get("eps"))
    if trailing_eps is None and legacy_eps is not None:
        trailing_eps = legacy_eps

    # Fallback EPS from price / per if neither forwardEps nor trailingEps was present in legacy cache
    raw_per = _clean_num(stock.get("per"))
    derived_eps: Optional[float] = None
    if price and raw_per and raw_per > 0:
        derived_eps = price / raw_per

    eps_used: Optional[float] = None
    eps_source = "EPSなし"
    yoichi_deficit = False

    if forward_eps is not None:
        if forward_eps > 0:
            eps_used = forward_eps
            eps_source = "予想EPS"
        else:
            yoichi_deficit = True
            eps_source = "予想EPS赤字"
    elif trailing_eps is not None:
        if trailing_eps > 0:
            eps_used = trailing_eps
            eps_source = "実績EPS"
        else:
            yoichi_deficit = True
            eps_source = "実績EPS赤字"
    elif avg_eps is not None:
        if avg_eps > 0:
            eps_used = avg_eps
            eps_source = "複数年平均EPS"
        else:
            yoichi_deficit = True
            eps_source = "平均EPS赤字"
    elif derived_eps is not None and derived_eps > 0:
        eps_used = derived_eps
        eps_source = "PER逆算EPS"

    # Growth rate g for Yoichi earnings model (bounded cleanly by yoichi_g_cap and floored at 0%)
    if g_raw is not None:
        yoichi_g_used = max(0.0, min(params.yoichi_g_cap, g_raw))
    else:
        yoichi_g_used = 0.0

    # Strict lower-bound guard: denominator (r - g) MUST NOT fall below 3.5% (0.035)
    yoichi_denom = max(params.yoichi_min_spread, params.yoichi_r - yoichi_g_used)
    yoichi_theoretical_per: Optional[float] = round(1.0 / yoichi_denom, 2) if yoichi_denom > 0 else None
    yoichi_intrinsic_price: Optional[float] = None
    yoichi_margin_of_safety: Optional[float] = None
    yoichi_upside_pct: Optional[float] = None
    earnings_yield: Optional[float] = None

    if eps_used is not None and eps_used > 0 and not yoichi_deficit and yoichi_denom > 0:
        yoichi_intrinsic_price = eps_used / yoichi_denom
        if price and price > 0:
            earnings_yield = eps_used / price
            if yoichi_intrinsic_price > 0:
                yoichi_margin_of_safety = (yoichi_intrinsic_price - price) / yoichi_intrinsic_price
                yoichi_upside_pct = (yoichi_intrinsic_price - price) / price

    # Special profit / Low ROE warning (extremely low PER < 6x, EPS > 2.2x multi-year avg, or ROE < 8%)
    roe_val = _clean_num(stock.get("roe"))
    fwd_pe_val = _clean_num(stock.get("forward_pe")) or raw_per
    special_profit_low_roe_warn = False
    special_profit_low_roe_reasons: List[str] = []
    if fwd_pe_val is not None and 0 < fwd_pe_val < 6.0:
        special_profit_low_roe_warn = True
        special_profit_low_roe_reasons.append(f"極低PER({fwd_pe_val:.1f}倍)")
    if eps_used and avg_eps and avg_eps > 0 and eps_used > avg_eps * 2.2:
        special_profit_low_roe_warn = True
        special_profit_low_roe_reasons.append("一時的特益疑い(EPS急増)")
    if roe_val is not None and roe_val < 0.08:
        special_profit_low_roe_warn = True
        special_profit_low_roe_reasons.append(f"低ROE({roe_val * 100:.1f}%)")

    # =====================================================================
    # 3) JGB (10Y) & Time Deposit Spread Comparison (動画『NISAの嘘』)
    # =====================================================================
    div_spread_jgb: Optional[float] = (
        dividend_yield - params.jgb_10y_yield if dividend_yield is not None else None
    )
    earnings_spread_jgb: Optional[float] = (
        earnings_yield - params.jgb_10y_yield if earnings_yield is not None else None
    )
    div_spread_deposit: Optional[float] = (
        dividend_yield - params.deposit_rate if dividend_yield is not None else None
    )
    weak_vs_jgb_warn = bool(div_spread_jgb is not None and div_spread_jgb < 0.015)

    # Select active primary valuation outputs based on valuation_mode ("yoichi" vs "dividend")
    if params.valuation_mode == "yoichi":
        intrinsic_price = yoichi_intrinsic_price
        margin_of_safety = yoichi_margin_of_safety
        upside_pct = yoichi_upside_pct
    else:
        intrinsic_price = dividend_intrinsic_price
        margin_of_safety = dividend_margin_of_safety
        upside_pct = dividend_upside_pct

    is_undervalued = bool(price is not None and intrinsic_price is not None and intrinsic_price > price)

    # Operating profit metrics
    fin_history = stock.get("financial_history") or []
    op_metrics = compute_operating_profit_metrics(
        fin_history,
        fallback_margin=stock.get("operating_margin_info"),
    )

    # Financial Health: Equity Ratio, Payout Ratio, Operating Cash Flow
    balance_history = stock.get("balance_history") or []
    eq_metrics = compute_equity_metrics(
        balance_history,
        fallback_equity_ratio=stock.get("equity_ratio"),
    )
    equity_ratio = eq_metrics["equity_ratio"]

    payout_ratio: Optional[float] = None
    raw_payout = stock.get("payout_ratio")
    eps = stock.get("eps")
    if raw_payout is not None:
        try:
            pr = float(raw_payout)
            if not math.isnan(pr) and not math.isinf(pr) and pr >= 0:
                payout_ratio = pr
        except (TypeError, ValueError):
            pass
    if payout_ratio is None and d0_raw and eps and float(eps) > 0:
        payout_ratio = d0_raw / float(eps)

    cf_history = stock.get("cashflow_history") or []
    cf_metrics = compute_cashflow_metrics(
        cf_history,
        latest_op_income_jpy=op_metrics["latest_op_income_jpy"],
    )

    # Market Cap (億円) & Annualized Volatility (1-year daily returns std * sqrt(245))
    market_cap_oku: Optional[float] = (
        round(float(stock["market_cap"]) / 1e8, 1) if stock.get("market_cap") else None
    )
    annual_volatility: Optional[float] = None
    raw_vol = stock.get("annual_volatility")
    if raw_vol is not None:
        try:
            vf = float(raw_vol)
            if not math.isnan(vf) and not math.isinf(vf) and vf >= 0:
                annual_volatility = round(vf, 4)
        except (TypeError, ValueError):
            pass

    low_volatility = bool(annual_volatility is not None and annual_volatility <= 0.18)
    high_volatility = bool(annual_volatility is not None and annual_volatility > 0.25)
    high_payout_risk = bool(payout_ratio is not None and payout_ratio >= 0.70)
    small_cap_risk = bool(market_cap_oku is not None and market_cap_oku < 100.0)
    low_equity_risk = bool(equity_ratio is not None and equity_ratio < 0.35)
    had_cut_5y = bool(div_metrics["div_history_years"] >= 2 and not div_metrics["no_cut_5y"] and (div_metrics["dividend_cut"] or div_metrics["consecutive_non_cut_years"] < min(5, div_metrics["div_history_years"])))
    ocf_positive = bool(cf_metrics["latest_ocf_oku"] is not None and cf_metrics["latest_ocf_oku"] > 0)

    # Screening checks with explicit fail reasons
    valuation_fails: List[str] = []
    op_fails: List[str] = []
    health_fails: List[str] = []
    other_fails: List[str] = []

    if not params.include_financials and is_financial:
        other_fails.append("金融セクター除外設定")
    if params.exclude_china_risk and china_risk:
        other_fails.append(f"中国関連除外({china_risk_reason})")

    # 1) Valuation Check (mode-aware: Yoichi earnings model vs Dividend GGM)
    if price is None:
        valuation_fails.append("株価データなし")
    if params.valuation_mode == "yoichi":
        if yoichi_deficit:
            valuation_fails.append("赤字（算出対象外）")
        elif eps_used is None or eps_used <= 0:
            valuation_fails.append("EPSデータなし")
        elif intrinsic_price is None:
            valuation_fails.append("理論株価算出不可")
        elif margin_of_safety is None or margin_of_safety < params.min_margin_of_safety:
            req = params.min_margin_of_safety * 100
            cur = margin_of_safety * 100 if margin_of_safety is not None else -999
            valuation_fails.append(f"割安度不足({cur:.1f}% < {req:.0f}%)")
    else:
        if d0_raw is None or d0_raw <= 0:
            valuation_fails.append("無配または配当データなし")
        if g_used is None:
            valuation_fails.append("過去配当実績不足でg算出不可")
        elif intrinsic_price is None:
            valuation_fails.append("r <= g のため理論株価算出不可")
        elif margin_of_safety is None or margin_of_safety < params.min_margin_of_safety:
            req = params.min_margin_of_safety * 100
            cur = margin_of_safety * 100 if margin_of_safety is not None else -999
            valuation_fails.append(f"割安度不足({cur:.1f}% < {req:.0f}%)")

    if params.exclude_dividend_cut and div_metrics["dividend_cut"]:
        valuation_fails.append("直近減配あり")

    if params.require_5y_non_cut and not div_metrics["no_cut_5y"]:
        valuation_fails.append(f"過去5年減配なし未達(連続{div_metrics['consecutive_non_cut_years']}年)")

    # 2) Operating Profit Quality
    op_margin = op_metrics["latest_op_margin"]
    op_oku = op_metrics["latest_op_income_oku"]
    consec_years = op_metrics["consecutive_profitable_years"]
    op_yoy = op_metrics["op_yoy_growth"]

    if op_oku is None:
        op_fails.append("営業利益データなし")
    elif op_oku < params.min_operating_income_oku:
        op_fails.append(f"営業利益額不足({op_oku:,.0f}億円 < {params.min_operating_income_oku:,.0f}億円)")

    if op_margin is None:
        op_fails.append("営業利益率データなし")
    elif op_margin < params.min_operating_margin:
        op_fails.append(
            f"営業利益率不足({op_margin * 100:.1f}% < {params.min_operating_margin * 100:.1f}%)"
        )

    if consec_years < params.min_profitable_years:
        op_fails.append(f"連続営業黒字不足({consec_years}期 < {params.min_profitable_years}期)")

    if params.require_op_growth:
        if op_yoy is None or op_yoy <= 0:
            op_fails.append("直近営業増益でない")

    # 3) Financial Health & Cash Flow
    equity_exempted = params.exempt_financials_equity and is_financial
    if params.min_equity_ratio > 0 and not equity_exempted:
        if equity_ratio is None:
            health_fails.append("自己資本比率データなし")
        elif equity_ratio < params.min_equity_ratio:
            health_fails.append(
                f"自己資本比率不足({equity_ratio * 100:.1f}% < {params.min_equity_ratio * 100:.0f}%)"
            )

    if params.enable_payout_limit:
        if payout_ratio is None:
            health_fails.append("配当性向データなし")
        elif payout_ratio > params.max_payout_ratio:
            health_fails.append(
                f"配当性向過大({payout_ratio * 100:.1f}% > {params.max_payout_ratio * 100:.0f}%)"
            )

    if params.exclude_high_payout_70 and high_payout_risk:
        msg_hp = f"減配リスク(配当性向{payout_ratio * 100:.1f}% >= 70%)"
        if not any("配当性向" in f for f in health_fails):
            health_fails.append(msg_hp)

    if params.exclude_small_cap_100 and small_cap_risk:
        other_fails.append(f"超小型・低流動性(時価総額{market_cap_oku:,.0f}億円 < 100億円)")

    if params.require_low_volatility_22 and annual_volatility is not None and annual_volatility > 0.22:
        other_fails.append(f"標準偏差過大({annual_volatility * 100:.1f}% > 22%)")

    latest_ocf_oku = cf_metrics["latest_ocf_oku"]
    consec_ocf = cf_metrics["consecutive_positive_ocf_years"]
    if params.require_positive_ocf:
        if latest_ocf_oku is None:
            health_fails.append("営業CFデータなし")
        elif latest_ocf_oku <= 0:
            health_fails.append(f"直近営業CFマイナス({latest_ocf_oku:,.0f}億円)")
        elif consec_ocf < params.min_positive_ocf_years:
            health_fails.append(f"連続営業CF黒字不足({consec_ocf}期 < {params.min_positive_ocf_years}期)")

    if params.require_ocf_ge_op:
        ratio_cf_op = cf_metrics["ocf_to_op_ratio"]
        if ratio_cf_op is None or ratio_cf_op < 1.0:
            cur_r = f"{ratio_cf_op:.2f}倍" if ratio_cf_op is not None else "算出不可"
            health_fails.append(f"営業CF < 営業利益({cur_r})")

    passes_valuation = len(valuation_fails) == 0
    passes_op = len(op_fails) == 0
    passes_health = len(health_fails) == 0
    passes_all = passes_valuation and passes_op and passes_health and len(other_fails) == 0
    fail_reasons = other_fails + health_fails + valuation_fails + op_fails

    # Composite attractiveness score (0 - 100)
    score = 0.0
    if margin_of_safety is not None:
        score += max(0.0, min(35.0, (margin_of_safety / 0.40) * 35.0))
    if op_margin is not None:
        score += max(0.0, min(17.0, (op_margin / 0.25) * 17.0))
    score += min(8.0, consec_years * 2.0)
    if equity_ratio is not None:
        score += max(0.0, min(18.0, (equity_ratio / 0.60) * 18.0))
    if latest_ocf_oku is not None and latest_ocf_oku > 0:
        score += min(9.0, consec_ocf * 2.25)
        if cf_metrics["ocf_to_op_ratio"] is not None and cf_metrics["ocf_to_op_ratio"] >= 1.0:
            score += 3.0
    if d0_raw and d0_raw > 0:
        score += min(6.0, div_metrics["consecutive_non_cut_years"] * 0.75)
        if payout_ratio is not None and 0 < payout_ratio <= 0.60:
            score += 4.0
        if div_metrics["dividend_cut"]:
            score = max(0.0, score - 6.0)
        if single_year_div_spike:
            score = max(0.0, score - 3.0)
        if high_payout_risk:
            score = max(0.0, score - 5.0)

    # Volatility stability bonus / penalty: <=18% rewards stability (+8..+10), >25% penalizes (-8..-14)
    if annual_volatility is not None:
        if annual_volatility <= 0.18:
            bonus = 8.0 + min(2.0, max(0.0, (0.18 - annual_volatility) / 0.04 * 2.0))
            score += bonus
        elif annual_volatility > 0.25:
            penalty = 8.0 + min(6.0, (annual_volatility - 0.25) / 0.10 * 6.0)
            score -= penalty
    score = max(0.0, min(100.0, score))

    sensitivity = build_sensitivity_matrix(
        d0=d0_for_ggm,
        base_r=params.discount_rate,
        base_g=g_used,
        current_price=price,
        min_spread=params.min_spread,
    )

    # Notable / Near-Pass ("注目株・総合スコア上位"): high score OR undervalued solid company
    is_notable = bool(
        passes_all
        or (
            score >= 52.0
            and not yoichi_deficit
            and len(other_fails) == 0
            and (op_oku is not None and op_oku > 0)
        )
    )

    return {
        "code": code,
        "short_code": code.replace(".T", ""),
        "name": name,
        "sector": sector,
        "is_financial": is_financial,
        "china_risk": china_risk,
        "china_risk_reason": china_risk_reason,
        "data_source": stock.get("data_source", "yahoo_finance"),
        "fetched_at": stock.get("fetched_at"),
        "current_price": round(price, 1) if price is not None else None,
        "market_cap_oku": round(market_cap_oku, 0) if market_cap_oku is not None else None,
        "small_cap_risk": small_cap_risk,
        "high_payout_risk": high_payout_risk,
        "low_equity_risk": low_equity_risk,
        "had_cut_5y": had_cut_5y,
        "ocf_positive": ocf_positive,
        "annual_volatility": annual_volatility,
        "volatility_days": int(stock.get("volatility_days") or 0),
        "low_volatility": low_volatility,
        "high_volatility": high_volatility,
        "per": round(float(stock["per"]), 2) if stock.get("per") else None,
        "pbr": round(float(stock["pbr"]), 2) if stock.get("pbr") else None,
        "roe": round(roe_val, 4) if roe_val is not None else None,
        "eps": round(eps_used, 2) if eps_used is not None else (round(float(eps), 2) if eps is not None else None),
        "eps_used": round(eps_used, 2) if eps_used is not None else None,
        "eps_source": eps_source,
        "forward_eps": round(forward_eps, 2) if forward_eps is not None else None,
        "trailing_eps": round(trailing_eps, 2) if trailing_eps is not None else None,
        "avg_eps": round(avg_eps, 2) if avg_eps is not None else None,
        # Active valuation mode outputs
        "valuation_mode": params.valuation_mode,
        "holding_period": params.holding_period,
        "is_undervalued": is_undervalued,
        # Yoichi Mode (Earnings Model: EPS / (r - g))
        "yoichi_r": params.yoichi_r,
        "yoichi_g_cap": params.yoichi_g_cap,
        "yoichi_g_used": round(yoichi_g_used, 4),
        "yoichi_denom": round(yoichi_denom, 4),
        "yoichi_theoretical_per": yoichi_theoretical_per,
        "yoichi_intrinsic_price": round(yoichi_intrinsic_price, 1) if yoichi_intrinsic_price is not None else None,
        "yoichi_margin_of_safety": round(yoichi_margin_of_safety, 4) if yoichi_margin_of_safety is not None else None,
        "yoichi_upside_pct": round(yoichi_upside_pct, 4) if yoichi_upside_pct is not None else None,
        "yoichi_deficit": yoichi_deficit,
        "earnings_yield": round(earnings_yield, 4) if earnings_yield is not None else None,
        "special_profit_low_roe_warn": special_profit_low_roe_warn,
        "special_profit_low_roe_reasons": special_profit_low_roe_reasons,
        # JGB & Deposit Spreads
        "jgb_10y_yield": params.jgb_10y_yield,
        "deposit_rate": params.deposit_rate,
        "div_spread_jgb": round(div_spread_jgb, 4) if div_spread_jgb is not None else None,
        "earnings_spread_jgb": round(earnings_spread_jgb, 4) if earnings_spread_jgb is not None else None,
        "div_spread_deposit": round(div_spread_deposit, 4) if div_spread_deposit is not None else None,
        "weak_vs_jgb_warn": weak_vs_jgb_warn,
        # Traditional Dividend Model (GGM) always preserved side-by-side
        "dividend_intrinsic_price": round(dividend_intrinsic_price, 1) if dividend_intrinsic_price is not None else None,
        "dividend_margin_of_safety": round(dividend_margin_of_safety, 4) if dividend_margin_of_safety is not None else None,
        "dividend_upside_pct": round(dividend_upside_pct, 4) if dividend_upside_pct is not None else None,
        # Gordon Growth & Dividend stability outputs
        "d0": round(d0_raw, 2) if d0_raw is not None else None,
        "d0_effective": round(d0_for_ggm, 2) if d0_for_ggm is not None else None,
        "d0_stabilized": d0_stabilized,
        "d0_source": d0_source,
        "dividend_yield": round(dividend_yield, 4) if dividend_yield is not None else None,
        "g_raw": round(g_raw, 4) if g_raw is not None else None,
        "g_used": round(g_used, 4) if g_used is not None else None,
        "g_capped": g_capped,
        "g_growth_bonus_applied": g_growth_bonus_applied,
        "g_cap_reason": g_cap_reason,
        "cagr_span_years": div_metrics["cagr_span_years"],
        "cagr_start_year": div_metrics["cagr_start_year"],
        "cagr_end_year": div_metrics["cagr_end_year"],
        "latest_div_yoy": round(div_metrics["latest_div_yoy"], 4)
        if div_metrics["latest_div_yoy"] is not None
        else None,
        "dividend_cut": div_metrics["dividend_cut"],
        "consecutive_non_cut_years": div_metrics["consecutive_non_cut_years"],
        "no_cut_5y": div_metrics["no_cut_5y"],
        "div_trend_5y_str": div_metrics["div_trend_5y_str"],
        "div_history_years": div_metrics["div_history_years"],
        "single_year_div_spike": single_year_div_spike,
        "single_year_div_spike_pct": round(spike_pct, 4) if spike_pct is not None else None,
        "intrinsic_price": round(intrinsic_price, 1) if intrinsic_price is not None else None,
        "margin_of_safety": round(margin_of_safety, 4) if margin_of_safety is not None else None,
        "upside_pct": round(upside_pct, 4) if upside_pct is not None else None,
        "implied_g": round(implied_g, 4) if implied_g is not None else None,
        "discount_rate": params.discount_rate,
        # Operating profit outputs
        "op_income_oku": round(op_oku, 1) if op_oku is not None else None,
        "revenue_oku": round(op_metrics["latest_revenue_oku"], 1)
        if op_metrics["latest_revenue_oku"] is not None
        else None,
        "op_margin": round(op_margin, 4) if op_margin is not None else None,
        "avg_op_margin": round(op_metrics["avg_op_margin"], 4)
        if op_metrics["avg_op_margin"] is not None
        else None,
        "consecutive_profitable_years": consec_years,
        "total_financial_years": op_metrics["total_financial_years"],
        "op_yoy_growth": round(op_yoy, 4) if op_yoy is not None else None,
        "op_cagr": round(op_metrics["op_cagr"], 4) if op_metrics["op_cagr"] is not None else None,
        "op_metric_label": op_metrics["metric_label"],
        # Financial health & Cash flow outputs
        "equity_ratio": round(equity_ratio, 4) if equity_ratio is not None else None,
        "equity_oku": round(eq_metrics["equity_oku"], 1) if eq_metrics["equity_oku"] is not None else None,
        "total_assets_oku": round(eq_metrics["total_assets_oku"], 1)
        if eq_metrics["total_assets_oku"] is not None
        else None,
        "equity_ratio_yoy_diff": round(eq_metrics["equity_ratio_yoy_diff"], 4)
        if eq_metrics["equity_ratio_yoy_diff"] is not None
        else None,
        "equity_exempted": equity_exempted,
        "payout_ratio": round(payout_ratio, 4) if payout_ratio is not None else None,
        "ocf_oku": round(latest_ocf_oku, 1) if latest_ocf_oku is not None else None,
        "fcf_oku": round(cf_metrics["latest_fcf_oku"], 1)
        if cf_metrics["latest_fcf_oku"] is not None
        else None,
        "consecutive_positive_ocf_years": consec_ocf,
        "total_ocf_years": cf_metrics["total_ocf_years"],
        "ocf_to_op_ratio": round(cf_metrics["ocf_to_op_ratio"], 2)
        if cf_metrics["ocf_to_op_ratio"] is not None
        else None,
        # Historical series for charts
        "annual_dividends": annual_divs,
        "financial_history": fin_history,
        "cashflow_history": cf_history,
        "balance_history": balance_history,
        "sensitivity": sensitivity,
        # Screening status
        "passes_valuation": passes_valuation,
        "passes_op": passes_op,
        "passes_health": passes_health,
        "passes_all": passes_all,
        "is_notable": is_notable,
        "fail_reasons": fail_reasons,
        "score": round(score, 1),
    }


def screen_stocks(
    stocks: List[Dict[str, Any]],
    params: ScreeningParams,
) -> Dict[str, Any]:
    """Evaluate all stocks and return sorted results plus summary KPIs."""
    evaluated = [evaluate_stock(s, params) for s in stocks]
    def _stability_adjusted_rank(x: Dict[str, Any]) -> Tuple[int, float, float]:
        mos = x["margin_of_safety"] if x["margin_of_safety"] is not None else -999.0
        vol = x.get("annual_volatility")
        # Prefer low-volatility stocks when valuation is comparable
        vol_adj = 0.0
        if vol is not None:
            if vol <= 0.18:
                vol_adj = 0.04
            elif vol > 0.25:
                vol_adj = -0.05
        return (1 if x["is_undervalued"] else 0, round(mos + vol_adj, 4), x["score"])

    evaluated.sort(key=_stability_adjusted_rank, reverse=True)

    passed = [x for x in evaluated if x["passes_all"]]
    undervalued = [x for x in evaluated if x["is_undervalued"]]
    notable = [x for x in evaluated if x["is_notable"]]
    val_only = [x for x in evaluated if x["passes_valuation"] and not x["passes_all"]]
    op_only = [x for x in evaluated if x["passes_op"] and x["passes_health"] and not x["passes_valuation"]]

    def _avg(items: List[Dict[str, Any]], key: str) -> Optional[float]:
        vals = [x[key] for x in items if x.get(key) is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    target_for_avg = undervalued if undervalued else (notable if notable else evaluated)
    summary = {
        "total_count": len(evaluated),
        "passed_count": len(passed),
        "undervalued_count": len(undervalued),
        "notable_count": len(notable),
        "valuation_only_count": len(val_only),
        "op_only_count": len(op_only),
        "avg_margin_of_safety": _avg(target_for_avg, "margin_of_safety"),
        "avg_dividend_yield": _avg(target_for_avg, "dividend_yield"),
        "avg_op_margin": _avg(target_for_avg, "op_margin"),
        "avg_equity_ratio": _avg(target_for_avg, "equity_ratio"),
        "avg_payout_ratio": _avg(target_for_avg, "payout_ratio"),
        "avg_g_used": _avg(target_for_avg, "g_used"),
        "live_count": sum(1 for x in evaluated if x["data_source"] == "yahoo_finance"),
        "sample_count": sum(1 for x in evaluated if x["data_source"] != "yahoo_finance"),
        "china_risk_count": sum(1 for x in evaluated if x["china_risk"]),
        "no_cut_5y_count": sum(1 for x in evaluated if x["no_cut_5y"]),
    }

    return {
        "params": params.__dict__,
        "summary": summary,
        "results": evaluated,
    }
