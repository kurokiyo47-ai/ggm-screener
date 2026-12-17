"""Unit and API tests for Gordon Growth Model + Operating Profit + Financial Health Stock Screener."""

from __future__ import annotations

import io
import json
import math
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
from tornado.testing import AsyncHTTPTestCase

from app import make_app
from cache_db import SQLiteCache
from jpx_master import liquidity_priority_key, parse_jpx_excel_bytes
from gordon_model import (
    YOICHI_HOLDING_PRESETS,
    ScreeningParams,
    compute_annual_dividends_from_events,
    evaluate_stock,
    screen_stocks,
)
from presets import normalize_jp_ticker
from sample_data import SAMPLE_STOCKS


def _healthy_stock(**overrides):
    base = {
        "code": "9999.T",
        "name": "テスト優良株",
        "sector": "機械",
        "current_price": 1200.0,
        "dividend_rate": 100.0,
        "payout_ratio": 0.40,
        "eps": 120.0,
        "forward_eps": 125.0,
        "trailing_eps": 120.0,
        "avg_eps": 115.0,
        "roe": 0.125,
        "forward_pe": 9.6,
        "trailing_pe": 10.0,
        "market_cap": 5000e8,
        "annual_volatility": 0.165,
        "volatility_days": 244,
        "annual_dividends": [
            {"year": 2020, "amount": 50.0},
            {"year": 2021, "amount": 60.0},
            {"year": 2022, "amount": 75.0},
            {"year": 2023, "amount": 85.0},
            {"year": 2024, "amount": 100.0},
        ],
        "financial_history": [
            {"year": "2022", "revenue": 1000e8, "operating_income": 150e8, "metric_label": "営業利益"},
            {"year": "2023", "revenue": 1100e8, "operating_income": 170e8, "metric_label": "営業利益"},
            {"year": "2024", "revenue": 1200e8, "operating_income": 200e8, "metric_label": "営業利益"},
        ],
        "balance_history": [
            {"year": "2023", "stockholders_equity": 1100e8, "total_assets": 2000e8},
            {"year": "2024", "stockholders_equity": 1250e8, "total_assets": 2100e8},
        ],
        "cashflow_history": [
            {"year": "2022", "operating_cf": 160e8, "free_cf": 90e8},
            {"year": "2023", "operating_cf": 185e8, "free_cf": 110e8},
            {"year": "2024", "operating_cf": 220e8, "free_cf": 135e8},
        ],
    }
    base.update(overrides)
    return base


class TestGordonModelLogic(unittest.TestCase):
    def test_normalize_jp_ticker(self) -> None:
        self.assertEqual(normalize_jp_ticker("7203"), "7203.T")
        self.assertEqual(normalize_jp_ticker("7203.t"), "7203.T")
        self.assertEqual(normalize_jp_ticker("130a"), "130A.T")
        self.assertIsNone(normalize_jp_ticker("INVALID"))
        self.assertIsNone(normalize_jp_ticker(""))

    def test_partial_year_dividend_excluded(self) -> None:
        events = [
            {"date": "2022-03-30", "amount": 50},
            {"date": "2022-09-29", "amount": 50},
            {"date": "2023-03-30", "amount": 55},
            {"date": "2023-09-28", "amount": 55},
            {"date": "2024-03-28", "amount": 60},
            {"date": "2024-09-27", "amount": 60},
            {"date": "2025-03-28", "amount": 65},
        ]
        annual = compute_annual_dividends_from_events(events, current_year=2025)
        self.assertEqual([a["year"] for a in annual], [2022, 2023, 2024])
        self.assertEqual([a["amount"] for a in annual], [100.0, 110.0, 120.0])

    def test_dividend_cagr_cap_and_full_pass(self) -> None:
        stock = _healthy_stock()
        params = ScreeningParams(valuation_mode="dividend")
        res = evaluate_stock(stock, params)
        self.assertTrue(res["g_capped"])
        # 5-year consecutive non-cut qualifies for the 2.8% dividend-growth bonus cap
        self.assertTrue(res["g_growth_bonus_applied"])
        self.assertAlmostEqual(res["g_used"], 0.028, places=4)
        expected_p = 100.0 * 1.028 / (0.052 - 0.028)
        self.assertAlmostEqual(res["dividend_intrinsic_price"], expected_p, places=0)
        self.assertAlmostEqual(res["intrinsic_price"], expected_p, places=0)
        self.assertAlmostEqual(res["implied_g"], (0.052 * 1200.0 - 100.0) / 1300.0, places=4)
        self.assertAlmostEqual(res["equity_ratio"], 1250.0 / 2100.0, places=4)
        self.assertAlmostEqual(res["ocf_to_op_ratio"], 220.0 / 200.0, places=2)
        self.assertEqual(res["consecutive_non_cut_years"], 5)
        self.assertTrue(res["no_cut_5y"])
        self.assertEqual(res["div_trend_5y_str"], "50→60→75→85→100円")
        self.assertFalse(res["single_year_div_spike"])
        self.assertTrue(res["china_risk"])  # 機械 sector
        self.assertTrue(res["passes_valuation"])
        self.assertTrue(res["passes_op"])
        self.assertTrue(res["passes_health"])
        self.assertTrue(res["passes_all"])
        self.assertTrue(res["is_undervalued"])

    def test_asahi_style_3pct_dividend_growth_and_35pct_equity(self) -> None:
        # 3.0% yield (48 JPY on 1600 JPY price), 5Y non-cut dividend growth, 36% equity ratio (M&A blue chip)
        asahi = _healthy_stock(
            code="2502.T",
            name="アサヒグループホールディングス",
            sector="食料品",
            current_price=1600.0,
            dividend_rate=48.0,
            forward_eps=130.0,
            annual_dividends=[
                {"year": 2020, "amount": 35.0},
                {"year": 2021, "amount": 37.0},
                {"year": 2022, "amount": 39.0},
                {"year": 2023, "amount": 43.0},
                {"year": 2024, "amount": 48.0},
            ],
            balance_history=[
                {"year": "2024", "stockholders_equity": 18000e8, "total_assets": 50000e8},  # 36.0% >= 35%
            ],
        )
        res = evaluate_stock(asahi, ScreeningParams(valuation_mode="dividend"))
        self.assertTrue(res["g_growth_bonus_applied"])
        self.assertAlmostEqual(res["g_used"], 0.028, places=4)
        # P* = 48 * 1.028 / (0.052 - 0.028) = 2056.0 -> clearly undervalued vs 1600
        self.assertAlmostEqual(res["dividend_intrinsic_price"], 2056.0, places=0)
        self.assertTrue(res["passes_health"])
        self.assertTrue(res["passes_all"])

        # Also in default Yoichi mode: 130 / (0.072 - 0.020) = 2500.0 -> undervalued, dual-model populated
        res_y = evaluate_stock(asahi, ScreeningParams())
        self.assertEqual(res_y["valuation_mode"], "yoichi")
        self.assertAlmostEqual(res_y["yoichi_intrinsic_price"], 2500.0, places=0)
        self.assertAlmostEqual(res_y["dividend_intrinsic_price"], 2056.0, places=0)
        self.assertTrue(res_y["is_undervalued"])
        # 3.0% - 2.66% = +0.34% < +1.5% -> JGB warning badge ON, but NOT excluded
        self.assertTrue(res_y["weak_vs_jgb_warn"])
        self.assertTrue(res_y["is_undervalued"])

        # Stock with recent dividend cut does NOT get 2.8% bonus (capped at normal 2.0%)
        cut_div = _healthy_stock(
            annual_dividends=[
                {"year": 2020, "amount": 40.0},
                {"year": 2021, "amount": 50.0},
                {"year": 2022, "amount": 60.0},
                {"year": 2023, "amount": 80.0},
                {"year": 2024, "amount": 75.0},  # cut
            ],
            dividend_rate=75.0,
        )
        res_cut = evaluate_stock(cut_div, ScreeningParams(valuation_mode="dividend"))
        self.assertFalse(res_cut["g_growth_bonus_applied"])
        self.assertLessEqual(res_cut["g_used"], 0.02)
        self.assertTrue(res_cut["had_cut_5y"])

    def test_single_year_dividend_spike_stabilizes_intrinsic_price(self) -> None:
        # Commemorative dividend jumps from 60 -> 120 (+100%) in the final year
        stock = _healthy_stock(
            sector="情報・通信業",
            dividend_rate=120.0,
            annual_dividends=[
                {"year": 2020, "amount": 50.0},
                {"year": 2021, "amount": 55.0},
                {"year": 2022, "amount": 58.0},
                {"year": 2023, "amount": 60.0},
                {"year": 2024, "amount": 120.0},
            ],
        )
        res = evaluate_stock(stock, ScreeningParams(valuation_mode="dividend"))
        self.assertTrue(res["single_year_div_spike"])
        self.assertTrue(res["d0_stabilized"])
        # D0 for GGM should be stabilized at 60 * 1.15 = 69.0 instead of raw 120.0
        self.assertAlmostEqual(res["d0_effective"], 69.0, places=1)
        naive_price = 120.0 * 1.028 / (0.052 - 0.028)
        self.assertLess(res["dividend_intrinsic_price"], naive_price * 0.65)
        self.assertFalse(res["china_risk"])

    def test_china_risk_and_5y_non_cut_filters(self) -> None:
        export_stock = _healthy_stock(code="6301.T", sector="機械")
        res_ex = evaluate_stock(export_stock, ScreeningParams(exclude_china_risk=True))
        self.assertFalse(res_ex["passes_all"])
        self.assertTrue(any("中国関連除外" in r for r in res_ex["fail_reasons"]))

        cut_stock = _healthy_stock(
            sector="情報・通信業",
            dividend_rate=55.0,
            annual_dividends=[
                {"year": 2020, "amount": 50.0},
                {"year": 2021, "amount": 60.0},
                {"year": 2022, "amount": 50.0},  # cut 3 years ago
                {"year": 2023, "amount": 52.0},
                {"year": 2024, "amount": 55.0},
            ],
        )
        res_cut = evaluate_stock(cut_stock, ScreeningParams(require_5y_non_cut=True))
        self.assertFalse(res_cut["no_cut_5y"])
        self.assertEqual(res_cut["consecutive_non_cut_years"], 3)
        self.assertFalse(res_cut["passes_all"])

    def test_volatility_scoring_and_risk_filters(self) -> None:
        low_vol = _healthy_stock(code="9433.T", sector="情報・通信業", annual_volatility=0.15)
        high_vol = _healthy_stock(code="9998.T", sector="情報・通信業", annual_volatility=0.31)
        res_low = evaluate_stock(low_vol, ScreeningParams())
        res_high_default = evaluate_stock(high_vol, ScreeningParams())
        res_high_filtered = evaluate_stock(high_vol, ScreeningParams(require_low_volatility_22=True))

        self.assertTrue(res_low["low_volatility"])
        self.assertFalse(res_low["high_volatility"])
        self.assertTrue(res_high_default["high_volatility"])
        self.assertGreater(res_low["score"], res_high_default["score"])
        self.assertTrue(res_low["passes_all"])
        # Default require_low_volatility_22 is False; turning it ON excludes > 22%
        self.assertTrue(res_high_default["passes_all"])
        self.assertFalse(res_high_filtered["passes_all"])

        # Default: ALL top-bar exclusion filters are OFF (badge-only, never silently drop candidates)
        default_p = ScreeningParams()
        self.assertFalse(default_p.exclude_high_payout_70)
        self.assertFalse(default_p.exclude_small_cap_100)
        self.assertFalse(default_p.require_low_volatility_22)
        self.assertFalse(default_p.require_5y_non_cut)
        self.assertFalse(default_p.exclude_china_risk)

        # High payout >= 70% gets badge without auto-exclusion when filter OFF, excluded when filter ON
        high_pay = _healthy_stock(payout_ratio=0.75)
        res_hp_badge = evaluate_stock(high_pay, ScreeningParams(enable_payout_limit=False))
        self.assertTrue(res_hp_badge["high_payout_risk"])
        self.assertTrue(res_hp_badge["is_undervalued"])
        res_hp_ex = evaluate_stock(high_pay, ScreeningParams(enable_payout_limit=False, exclude_high_payout_70=True))
        self.assertFalse(res_hp_ex["passes_all"])

        # Micro-cap < 100億円 gets badge without auto-exclusion when filter OFF, excluded when filter ON
        micro_cap = _healthy_stock(market_cap=60e8)  # 60億円 < 100億円
        res_mc_badge = evaluate_stock(micro_cap, ScreeningParams())
        self.assertTrue(res_mc_badge["small_cap_risk"])
        self.assertTrue(res_mc_badge["is_undervalued"])
        res_mc_ex = evaluate_stock(micro_cap, ScreeningParams(exclude_small_cap_100=True))
        self.assertFalse(res_mc_ex["passes_all"])

    def test_yoichi_holding_presets_and_denominator_guard(self) -> None:
        stock = _healthy_stock(forward_eps=100.0, current_price=1500.0)
        # 5Y: r=8.0%, g_cap=2.0% -> denom=6.0% -> PER=16.7x -> P*=1667
        r5 = evaluate_stock(stock, ScreeningParams.from_dict({"valuation_mode": "yoichi", "holding_period": 5}))
        self.assertAlmostEqual(r5["yoichi_r"], 0.080, places=4)
        self.assertAlmostEqual(r5["yoichi_theoretical_per"], 16.7, places=1)
        self.assertAlmostEqual(r5["yoichi_intrinsic_price"], 100.0 / 0.06, places=0)

        # 10Y (default): r=7.2%, g_cap=2.0% -> denom=5.2% -> PER=19.2x -> P*=1923
        r10 = evaluate_stock(stock, ScreeningParams.from_dict({"valuation_mode": "yoichi", "holding_period": 10}))
        self.assertAlmostEqual(r10["yoichi_r"], 0.072, places=4)
        self.assertAlmostEqual(r10["yoichi_theoretical_per"], 19.2, places=1)
        self.assertAlmostEqual(r10["yoichi_intrinsic_price"], 100.0 / 0.052, places=0)

        # 20Y: r=6.3%, g_cap=1.8% -> denom=4.5% -> PER=22.2x -> P*=2222
        r20 = evaluate_stock(stock, ScreeningParams.from_dict({"valuation_mode": "yoichi", "holding_period": 20}))
        self.assertAlmostEqual(r20["yoichi_r"], 0.063, places=4)
        self.assertAlmostEqual(r20["yoichi_theoretical_per"], 22.2, places=1)
        self.assertAlmostEqual(r20["yoichi_intrinsic_price"], 100.0 / 0.045, places=0)

        # Hard denominator floor guard: even if r=0.04 and g_cap=0.03 (raw spread 0.01 < 0.035), clamp to 0.035
        r_guard = evaluate_stock(
            stock,
            ScreeningParams(valuation_mode="yoichi", yoichi_r=0.04, yoichi_g_cap=0.03, yoichi_min_spread=0.035),
        )
        self.assertGreaterEqual(r_guard["yoichi_denom"], 0.035)
        self.assertAlmostEqual(r_guard["yoichi_intrinsic_price"], 100.0 / 0.035, places=0)

    def test_yoichi_deficit_eps_zero_and_all_none_safety(self) -> None:
        # Negative EPS -> Deficit, excluded from Yoichi P* cleanly with no exception or negative price
        deficit = _healthy_stock(forward_eps=-45.0, trailing_eps=-30.0, eps=-45.0)
        res_def = evaluate_stock(deficit, ScreeningParams())
        self.assertTrue(res_def["yoichi_deficit"])
        self.assertIsNone(res_def["yoichi_intrinsic_price"])
        self.assertFalse(res_def["is_undervalued"])

        # Zero EPS -> Deficit / non-calculable cleanly
        zero_eps = _healthy_stock(forward_eps=0.0, trailing_eps=0.0, eps=0.0)
        res_zero = evaluate_stock(zero_eps, ScreeningParams())
        self.assertTrue(res_zero["yoichi_deficit"])
        self.assertIsNone(res_zero["yoichi_intrinsic_price"])

        # Completely sparse / None-filled record -> zero exceptions, no NaN/Inf anywhere
        sparse = {
            "code": "0000.T",
            "name": None,
            "sector": None,
            "current_price": None,
            "dividend_rate": None,
            "forward_eps": None,
            "trailing_eps": None,
            "eps": None,
            "avg_eps": None,
            "roe": None,
            "payout_ratio": None,
            "market_cap": None,
            "annual_volatility": None,
            "annual_dividends": None,
            "financial_history": None,
            "balance_history": None,
            "cashflow_history": None,
        }
        res_sparse = evaluate_stock(sparse, ScreeningParams())
        self.assertIsNone(res_sparse["yoichi_intrinsic_price"])
        self.assertIsNone(res_sparse["dividend_intrinsic_price"])
        self.assertFalse(res_sparse["is_undervalued"])
        for k, v in res_sparse.items():
            if isinstance(v, float):
                self.assertFalse(math.isnan(v) or math.isinf(v), f"NaN/Inf in {k}")

    def test_yoichi_special_profit_low_roe_and_jgb_spreads(self) -> None:
        # Low ROE (<8%) & special profit spike (forward_eps >> avg_eps) & very low PER (<6x)
        trap = _healthy_stock(
            current_price=1000.0,
            dividend_rate=30.0,  # 3.0% yield -> spread vs 2.66% JGB = +0.34% < +1.5%
            forward_eps=250.0,  # PER = 4.0x, > 2.2x avg_eps(80)
            avg_eps=80.0,
            forward_pe=4.0,
            roe=0.055,  # 5.5% < 8%
        )
        res = evaluate_stock(trap, ScreeningParams(jgb_10y_yield=0.0266, deposit_rate=0.003))
        self.assertTrue(res["special_profit_low_roe_warn"])
        self.assertTrue(len(res["special_profit_low_roe_reasons"]) >= 2)
        self.assertAlmostEqual(res["div_spread_jgb"], 0.03 - 0.0266, places=4)
        self.assertAlmostEqual(res["earnings_spread_jgb"], 0.25 - 0.0266, places=4)
        self.assertAlmostEqual(res["div_spread_deposit"], 0.03 - 0.003, places=4)
        self.assertTrue(res["weak_vs_jgb_warn"])
        # Still NOT auto-excluded from undervalued list
        self.assertTrue(res["is_undervalued"])

    def test_static_dom_ids_and_preserved_localstorage_keys(self) -> None:
        static_dir = Path(__file__).resolve().parent.parent / "static"
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        js = (static_dir / "app.js").read_text(encoding="utf-8")

        # Mandatory localStorage keys must remain unchanged
        self.assertIn("ggm_favorites_v1", js)
        self.assertIn("ggm_passcode_verified_sig", js)
        self.assertIn("ggm_sound_enabled", js)

        # Every static el("...") lookup in app.js must exist in index.html or be created dynamically in app.js
        html_ids = set(re.findall(r'id="([^"]+)"', html))
        dyn_ids = set(re.findall(r'id="([^"]+)"', js))
        js_refs = set(re.findall(r'\bel\("([^"]+)"\)', js))
        missing = sorted(js_refs - html_ids - dyn_ids)
        self.assertEqual(missing, [], f"Missing DOM IDs referenced by app.js: {missing}")

    def test_liquidity_priority_ordering(self) -> None:
        items = [
            {"code": "9999.T", "short_code": "9999", "market_id": "tse_growth", "scale": ""},
            {"code": "3001.T", "short_code": "3001", "market_id": "tse_standard", "scale": ""},
            {"code": "6098.T", "short_code": "6098", "market_id": "tse_prime", "scale": "TOPIX Core30"},
            {"code": "7203.T", "short_code": "7203", "market_id": "tse_prime", "scale": "TOPIX Core30"},
        ]
        ordered = [s["code"] for s in sorted(items, key=liquidity_priority_key)]
        self.assertEqual(ordered[0], "7203.T")  # Flagship Prime
        self.assertEqual(ordered[1], "6098.T")  # TOPIX Core30
        self.assertEqual(ordered[2], "3001.T")  # Standard
        self.assertEqual(ordered[3], "9999.T")  # Growth

    def test_equity_ratio_must_filter(self) -> None:
        low_eq = _healthy_stock(
            balance_history=[
                {"year": "2024", "stockholders_equity": 300e8, "total_assets": 1000e8},  # 30%
            ]
        )
        res = evaluate_stock(low_eq, ScreeningParams(min_equity_ratio=0.40))
        self.assertFalse(res["passes_health"])
        self.assertFalse(res["passes_all"])
        self.assertTrue(any("自己資本比率不足" in r for r in res["fail_reasons"]))

        # Bank exemption toggle
        bank = _healthy_stock(
            sector="銀行業",
            balance_history=[{"year": "2024", "stockholders_equity": 50e8, "total_assets": 1000e8}],
        )
        res_strict = evaluate_stock(bank, ScreeningParams(min_equity_ratio=0.40, exempt_financials_equity=False))
        self.assertFalse(res_strict["passes_health"])
        res_exempt = evaluate_stock(bank, ScreeningParams(min_equity_ratio=0.40, exempt_financials_equity=True))
        self.assertTrue(res_exempt["passes_health"])

    def test_payout_ratio_and_ocf_filters(self) -> None:
        high_payout = _healthy_stock(payout_ratio=0.85)
        res_p = evaluate_stock(high_payout, ScreeningParams(enable_payout_limit=True, max_payout_ratio=0.65))
        self.assertFalse(res_p["passes_health"])
        self.assertTrue(any("配当性向過大" in r for r in res_p["fail_reasons"]))

        neg_ocf = _healthy_stock(
            cashflow_history=[
                {"year": "2022", "operating_cf": 120e8, "free_cf": 50e8},
                {"year": "2023", "operating_cf": 130e8, "free_cf": 60e8},
                {"year": "2024", "operating_cf": -40e8, "free_cf": -90e8},
            ]
        )
        res_c = evaluate_stock(neg_ocf, ScreeningParams(require_positive_ocf=True))
        self.assertFalse(res_c["passes_health"])
        self.assertTrue(any("営業CFマイナス" in r for r in res_c["fail_reasons"]))

        weak_cf = _healthy_stock(
            cashflow_history=[
                {"year": "2022", "operating_cf": 100e8, "free_cf": 50e8},
                {"year": "2023", "operating_cf": 110e8, "free_cf": 55e8},
                {"year": "2024", "operating_cf": 120e8, "free_cf": 60e8},  # < 200e8 op income
            ]
        )
        res_w = evaluate_stock(weak_cf, ScreeningParams(require_ocf_ge_op=True))
        self.assertFalse(res_w["passes_health"])
        self.assertTrue(any("営業CF < 営業利益" in r for r in res_w["fail_reasons"]))

    def test_screen_sample_dataset(self) -> None:
        params = ScreeningParams()
        out = screen_stocks(list(SAMPLE_STOCKS.values()), params)
        self.assertEqual(out["summary"]["total_count"], len(SAMPLE_STOCKS))
        self.assertIsNotNone(out["summary"]["avg_equity_ratio"])
        self.assertIn("undervalued_count", out["summary"])
        undervalued_flags = [r["is_undervalued"] for r in out["results"]]
        first_false = undervalued_flags.index(False) if False in undervalued_flags else len(undervalued_flags)
        self.assertTrue(all(undervalued_flags[:first_false]))


class TestWebAPI(AsyncHTTPTestCase):
    def get_app(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        db = SQLiteCache(Path(self._tmpdir.name) / "api_test.db")
        # Seed one real-schema stock into temp SQLite cache
        rec = _healthy_stock(
            code="7203.T",
            schema_version=4,
            data_source="yahoo_finance",
            fetched_ts=time.time(),
            fetched_at="2026-12-16 02:00",
        )
        db.set("7203.T", rec)
        from fetcher import StorageManager

        self._db = db
        return make_app(storage=StorageManager(cache_db=db), auto_sync_jpx=False)

    def tearDown(self) -> None:
        super().tearDown()
        self._db.close()
        self._tmpdir.cleanup()

    def test_index_pwa_and_health_endpoints(self) -> None:
        resp = self.fetch("/")
        self.assertEqual(resp.code, 200)
        html = resp.body.decode("utf-8")
        self.assertIn("viewport-fit=cover", html)
        self.assertIn("apple-touch-icon", html)
        self.assertIn("apple-touch-startup-image", html)
        self.assertIn('apple-mobile-web-app-status-bar-style" content="default"', html)
        self.assertIn("splashOverlay", html)
        self.assertIn("GGM SCREENER", html)
        self.assertIn("割安 × 高収益株を瞬時に発掘", html)
        self.assertIn("btnSoundToggle", html)
        self.assertIn("excludeChinaRisk", html)
        self.assertIn("require5yNonCut", html)
        self.assertIn("鉄壁高配当", html)
        self.assertIn("キャッシュ創出力重視", html)
        self.assertIn("mobileCardList", html)
        self.assertIn("skeletonList", html)
        self.assertIn("chatModal", html)
        self.assertIn("btnModeYoichi", html)
        self.assertIn("btnModeDividend", html)
        self.assertIn("yoichiChalkboardBar", html)
        self.assertIn("jgb10yYield", html)
        self.assertIn("depositRate", html)
        self.assertIn("tabUndervalued", html)
        self.assertIn("洋一モードで割安TOP3", html)
        self.assertIn("国債よりお得な株は？", html)
        self.assertIn("10年保有のおすすめは？", html)
        self.assertIn("2502を両モデル比較", html)
        self.assertIn("低ボラ安定株は？", html)
        self.assertIn("desktopScanLabel", html)
        self.assertIn("passcodeOverlay", html)
        self.assertIn("requireLowVol22", html)
        self.assertIn("excludeHighPayout70", html)
        self.assertIn("excludeSmallCap100", html)
        self.assertIn("tabFavorites", html)
        self.assertIn("favDirectAddPanel", html)
        self.assertIn("tabNotable", html)
        self.assertIn("annual_volatility:asc", html)
        self.assertIn("1990年以降の10年保有参考", html)
        self.assertIn("動画内の厳密な金利・成長率の原数値は非公開のため", html)

        health = self.fetch("/healthz")
        self.assertEqual(health.code, 200)
        self.assertEqual(json.loads(health.body.decode("utf-8"))["status"], "ok")

        manifest = self.fetch("/manifest.json")
        self.assertEqual(manifest.code, 200)
        m_data = json.loads(manifest.body.decode("utf-8"))
        self.assertEqual(m_data["display"], "standalone")
        self.assertEqual(m_data["background_color"], "#ffffff")
        self.assertTrue(any(i["sizes"] == "512x512" for i in m_data["icons"]))

        sw = self.fetch("/sw.js")
        self.assertEqual(sw.code, 200)
        self.assertIn("ggm-screener", sw.body.decode("utf-8"))

        apple_icon = self.fetch("/apple-touch-icon.png")
        self.assertEqual(apple_icon.code, 200)
        self.assertTrue(apple_icon.body.startswith(b"\x89PNG"))

        splash_img = self.fetch("/static/icons/splash-1170x2532.png")
        self.assertEqual(splash_img.code, 200)
        self.assertTrue(splash_img.body.startswith(b"\x89PNG"))

        icon512 = self.fetch("/static/icons/icon-512.png")
        self.assertEqual(icon512.code, 200)
        self.assertTrue(icon512.body.startswith(b"\x89PNG"))

    def test_presets_and_screen_and_csv(self) -> None:
        screen_resp = self.fetch(
            "/api/screen",
            method="POST",
            body=json.dumps(
                {
                    "group_id": "core_dividend",
                    "params": {"discount_rate": 0.062, "g_cap": 0.022, "min_equity_ratio": 0.40},
                }
            ),
        )
        self.assertEqual(screen_resp.code, 200)
        screen_data = json.loads(screen_resp.body.decode("utf-8"))
        self.assertEqual(screen_data["summary"]["total_count"], 1)
        self.assertEqual(screen_data["coverage"]["cached_live_in_universe"], 1)
        first = screen_data["results"][0]
        self.assertEqual(first["short_code"], "7203")
        self.assertTrue(first["passes_all"])
        self.assertIn("equity_ratio", first)
        self.assertIn("payout_ratio", first)
        self.assertIn("ocf_oku", first)

        presets_resp = self.fetch("/api/presets")
        self.assertEqual(presets_resp.code, 200)
        presets_data = json.loads(presets_resp.body.decode("utf-8"))
        self.assertIn("yoichi_presets", presets_data)
        self.assertIn("10", presets_data["yoichi_presets"])

        csv_resp = self.fetch(
            "/api/export/csv",
            method="POST",
            body=json.dumps({"group_id": "core_dividend", "passed_only": False, "params": {}}),
        )
        self.assertEqual(csv_resp.code, 200)
        text = csv_resp.body.decode("utf-8-sig")
        self.assertIn("利益モデル理論株価(円)", text)
        self.assertIn("理論PER(倍)", text)
        self.assertIn("配当モデル理論株価(円)", text)
        self.assertIn("対国債配当スプレッド(%)", text)
        self.assertIn("自己資本比率(%)", text)
        self.assertIn("配当性向(%)", text)
        self.assertIn("営業CF(億円)", text)
        self.assertIn("非減配年数(最大10年)", text)
        self.assertIn("過去5年配当推移", text)
        self.assertIn("外需・中国注意", text)

    def test_chat_advisor_local_responses(self) -> None:
        # 1) Yoichi mode TOP3
        r1 = self.fetch(
            "/api/chat",
            method="POST",
            body=json.dumps(
                {
                    "message": "洋一モードで割安TOP3",
                    "group_id": "core_dividend",
                    "params": {"valuation_mode": "yoichi", "holding_period": 10, "jgb_10y_yield": 0.0266},
                }
            ),
        )
        self.assertEqual(r1.code, 200)
        d1 = json.loads(r1.body.decode("utf-8"))
        self.assertEqual(d1["engine"], "local")
        self.assertIn("7203", d1["reply"])
        self.assertIn("利益モデル", d1["reply"])
        self.assertIn("配当モデル", d1["reply"])
        self.assertIn("7203", d1["matched_codes"])

        # 2) Specific stock dual-model comparison by code
        r2 = self.fetch(
            "/api/chat",
            method="POST",
            body=json.dumps({"message": "7203を両モデル比較して", "group_id": "core_dividend"}),
        )
        self.assertEqual(r2.code, 200)
        d2 = json.loads(r2.body.decode("utf-8"))
        self.assertIn("両モデル比較診断", d2["reply"])
        self.assertIn("利益モデル", d2["reply"])
        self.assertIn("配当モデル", d2["reply"])
        self.assertIn("対10年国債", d2["reply"])

        # 3) JGB spread comparison query
        r3 = self.fetch(
            "/api/chat",
            method="POST",
            body=json.dumps({"message": "国債よりお得な株は？", "group_id": "core_dividend"}),
        )
        self.assertEqual(r3.code, 200)
        d3 = json.loads(r3.body.decode("utf-8"))
        self.assertIn("国債", d3["reply"])
        self.assertIn("7203", d3["matched_codes"])

        # 4) Low-volatility query
        r4 = self.fetch(
            "/api/chat",
            method="POST",
            body=json.dumps({"message": "標準偏差が低いおすすめは？", "group_id": "core_dividend"}),
        )
        self.assertEqual(r4.code, 200)
        d4 = json.loads(r4.body.decode("utf-8"))
        self.assertIn("標準偏差", d4["reply"])
        self.assertIn("7203", d4["matched_codes"])

    def test_passcode_verify_endpoint(self) -> None:
        ok_resp = self.fetch(
            "/api/passcode/verify",
            method="POST",
            body=json.dumps({"passcode": "0000"}),
        )
        self.assertEqual(ok_resp.code, 200)
        ok_data = json.loads(ok_resp.body.decode("utf-8"))
        self.assertTrue(ok_data["ok"])
        self.assertTrue(len(ok_data["sig"]) > 0)

        bad_resp = self.fetch(
            "/api/passcode/verify",
            method="POST",
            body=json.dumps({"passcode": "9999"}),
        )
        self.assertEqual(bad_resp.code, 401)
        self.assertFalse(json.loads(bad_resp.body.decode("utf-8"))["ok"])

    def test_direct_favorite_fetch_now_endpoint(self) -> None:
        # Cached 7203.T should return immediately without network call
        resp = self.fetch(
            "/api/stock/fetch-now",
            method="POST",
            body=json.dumps({"tickers": "7203"}),
        )
        self.assertEqual(resp.code, 200)
        data = json.loads(resp.body.decode("utf-8"))
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["stocks"]), 1)
        self.assertEqual(data["stocks"][0]["short_code"], "7203")

        bad = self.fetch(
            "/api/stock/fetch-now",
            method="POST",
            body=json.dumps({"tickers": "INVALID"}),
        )
        self.assertEqual(bad.code, 400)


class TestJPXAndSQLiteCache(unittest.TestCase):
    def test_parse_jpx_excel_filters_domestic_equities(self) -> None:
        df = pd.DataFrame(
            [
                {
                    "日付": "20261130",
                    "コード": "7203",
                    "銘柄名": "トヨタ自動車",
                    "市場・商品区分": "プライム（内国株式）",
                    "33業種区分": "輸送用機器",
                    "規模区分": "TOPIX Core30",
                },
                {
                    "日付": "20261130",
                    "コード": "1306",
                    "銘柄名": "NEXT FUNDS TOPIX ETF",
                    "市場・商品区分": "ETF・ETN",
                    "33業種区分": "-",
                    "規模区分": "-",
                },
                {
                    "日付": "20261130",
                    "コード": "130A",
                    "銘柄名": "テストグロース企業",
                    "市場・商品区分": "グロース（内国株式）",
                    "33業種区分": "情報・通信業",
                    "規模区分": "-",
                },
            ]
        )
        buf = io.BytesIO()
        df.to_excel(buf, index=False, engine="openpyxl")
        records, as_of = parse_jpx_excel_bytes(buf.getvalue(), filename_hint="data_j.xlsx")
        self.assertEqual(as_of, "2026-11-30")
        self.assertEqual(len(records), 2)
        codes = [r["code"] for r in records]
        self.assertIn("7203.T", codes)
        self.assertIn("130A.T", codes)
        self.assertNotIn("1306.T", codes)

    def test_sqlite_cache_ttl_and_batch_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db = SQLiteCache(Path(tmpdir) / "test.db")
            try:
                now = time.time()
                db.set(
                    "7203.T",
                    {
                        "code": "7203.T",
                        "schema_version": 2,
                        "data_source": "yahoo_finance",
                        "fetched_ts": now,
                        "current_price": 3000.0,
                    },
                )
                db.set(
                    "8058.T",
                    {
                        "code": "8058.T",
                        "schema_version": 2,
                        "data_source": "yahoo_finance",
                        "fetched_ts": now - 10 * 86400,  # 10 days old
                        "current_price": 2500.0,
                    },
                )
                fresh = db.get_fresh_codes(["7203.T", "8058.T"], ttl_seconds=7 * 86400)
                self.assertEqual(fresh, {"7203.T"})
                many = db.get_many(["7203.T", "8058.T"])
                self.assertEqual(len(many), 2)
                self.assertEqual(db.stats()["cached_live_count"], 2)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
