"""Investment consultation chat advisor: Yoichi Mode (Earnings) + Dividend Model local analyzer & Gemini 2.5 Flash."""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

import requests

GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"


def _fmt_yen(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return f"¥{v:,.0f}" if abs(v) >= 100 else f"¥{v:,.1f}"


def _fmt_pct(v: Optional[float], digits: int = 1, signed: bool = False) -> str:
    if v is None:
        return "—"
    p = v * 100.0
    sign = "+" if signed and p > 0 else ""
    return f"{sign}{p:.{digits}f}%"


def _fmt_oku(v: Optional[float]) -> str:
    if v is None:
        return "—"
    if abs(v) >= 10000:
        return f"{v / 10000:.2f}兆円"
    return f"{round(v):,}億円"


def _risk_tags(r: Dict[str, Any]) -> str:
    tags: List[str] = []
    if r.get("yoichi_deficit"):
        tags.append("⚠赤字(算出対象外)")
    if r.get("special_profit_low_roe_warn"):
        tags.append("⚠特益・低ROE注意")
    if r.get("weak_vs_jgb_warn"):
        tags.append("⚠国債対比で妙味薄い注意")
    if r.get("low_volatility"):
        tags.append("★低ボラ安定")
    if r.get("high_volatility"):
        tags.append("⚠値動き荒い注意")
    if r.get("high_payout_risk"):
        tags.append("⚠高配当性向注意")
    if r.get("low_equity_risk"):
        tags.append("⚠低自己資本比率注意")
    if r.get("small_cap_risk"):
        tags.append("⚠超小型株注意")
    if r.get("china_risk"):
        tags.append("⚠外需・中国注意")
    if r.get("single_year_div_spike"):
        tags.append("⚠単年配当急増注意")
    if r.get("no_cut_5y"):
        tags.append("★5年非減配")
    if r.get("ocf_positive"):
        tags.append("★営業CFプラス")
    return " / ".join(tags) if tags else "特段の警告なし"


def _format_stock_card_text(idx: int, r: Dict[str, Any]) -> str:
    y_price = "赤字(算出対象外)" if r.get("yoichi_deficit") else _fmt_yen(r.get("yoichi_intrinsic_price"))
    y_per = f"理論PER {r['yoichi_theoretical_per']:.1f}倍" if r.get("yoichi_theoretical_per") else ""
    d_price = _fmt_yen(r.get("dividend_intrinsic_price"))
    lines = [
        f"{idx}. 【{r['short_code']}】{r['name']}（{r['sector']}・スコア {r['score']:.0f}）",
        f"   現在株価 {_fmt_yen(r.get('current_price'))} ｜ 利益モデル {y_price}（{y_per}・割安度 {_fmt_pct(r.get('yoichi_margin_of_safety'), 1, True)}）",
        f"   配当モデル理論株価 {d_price}（割安度 {_fmt_pct(r.get('dividend_margin_of_safety'), 1, True)}）",
        f"   配当利回り {_fmt_pct(r.get('dividend_yield'), 2)}（対国債 {_fmt_pct(r.get('div_spread_jgb'), 2, True)}） / 益利回り対国債 {_fmt_pct(r.get('earnings_spread_jgb'), 2, True)}",
        f"   標準偏差(年率) {_fmt_pct(r.get('annual_volatility'), 1)} / 自己資本比率 {_fmt_pct(r.get('equity_ratio'), 1)} / 配当性向 {_fmt_pct(r.get('payout_ratio'), 1)}",
        f"   評価・注意: {_risk_tags(r)}",
    ]
    return "\n".join(lines)


def _format_single_diagnosis(r: Dict[str, Any], params: Dict[str, Any]) -> str:
    hp = params.get("holding_period", 10)
    jgb = params.get("jgb_10y_yield", 0.0266)
    dep = params.get("deposit_rate", 0.003)
    y_price = "赤字（算出対象外）" if r.get("yoichi_deficit") else _fmt_yen(r.get("yoichi_intrinsic_price"))
    y_per = f"{r['yoichi_theoretical_per']:.1f}倍" if r.get("yoichi_theoretical_per") else "—"

    lines = [
        f"【{r['short_code']} {r['name']}（{r['sector']}）の両モデル比較診断】",
        f"現在前提: 洋一モード {hp}年保有（r={_fmt_pct(r.get('yoichi_r'), 1)} / g上限={_fmt_pct(r.get('yoichi_g_cap'), 1)} / 10年国債={_fmt_pct(jgb, 2)}）",
        "",
        "■ ① 洋一モード（利益還元モデル: EPS ÷ (r - g)）",
        f"・使用EPS（{r.get('eps_source', '-')}）: {_fmt_yen(r.get('eps_used'))}（複数年平均EPS: {_fmt_yen(r.get('avg_eps'))}）",
        f"・利益モデル理論株価: {y_price}（理論PER {y_per}）",
        f"・現在株価 {_fmt_yen(r.get('current_price'))} との割安度: {_fmt_pct(r.get('yoichi_margin_of_safety'), 1, True)}（上昇余地 {_fmt_pct(r.get('yoichi_upside_pct'), 1, True)}）",
        "",
        "■ ② 従来（配当モデル: D0 × (1 + g) ÷ (r - g)）",
        f"・年間配当 D0: {_fmt_yen(r.get('d0'))}（利回り {_fmt_pct(r.get('dividend_yield'), 2)}）",
        f"・配当モデル理論株価: {_fmt_yen(r.get('dividend_intrinsic_price'))}（割安度 {_fmt_pct(r.get('dividend_margin_of_safety'), 1, True)}）",
        f"・連続非減配: {r.get('consecutive_non_cut_years', 0)}年（過去5年: {r.get('div_trend_5y_str') or '—'}）",
        "",
        "■ 対国債・対預金スプレッド比較",
        f"・対10年国債 配当スプレッド: {_fmt_pct(r.get('div_spread_jgb'), 2, True)}（国債 {_fmt_pct(jgb, 2)}）",
        f"・対10年国債 益利回りスプレッド: {_fmt_pct(r.get('earnings_spread_jgb'), 2, True)}（益利回り {_fmt_pct(r.get('earnings_yield'), 2)}）",
        f"・対定期預金 配当スプレッド: {_fmt_pct(r.get('div_spread_deposit'), 2, True)}（預金 {_fmt_pct(dep, 2)}）",
        "",
        "■ 財務・ボラティリティ",
        f"・標準偏差（年率）: {_fmt_pct(r.get('annual_volatility'), 1)} / 営業利益率: {_fmt_pct(r.get('op_margin'), 1)}",
        f"・自己資本比率: {_fmt_pct(r.get('equity_ratio'), 1)} / 配当性向: {_fmt_pct(r.get('payout_ratio'), 1)} / 営業CF: {_fmt_oku(r.get('ocf_oku'))}",
        f"・評価・注意: {_risk_tags(r)}",
        f"・総合スコア: {r.get('score', 0):.1f} / 100",
    ]
    return "\n".join(lines)


def _find_mentioned_stocks(message: str, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    matched: List[Dict[str, Any]] = []
    seen = set()

    for token in re.findall(r"(?<![0-9A-Za-z])([0-9][0-9A-Za-z]{3})(?![0-9A-Za-z年])", message):
        code_upper = token.upper()
        for r in results:
            if r["short_code"].upper() == code_upper and r["code"] not in seen:
                matched.append(r)
                seen.add(r["code"])

    msg_norm = message.lower().replace("　", " ")
    by_name_len = sorted(results, key=lambda x: len(x.get("name", "")), reverse=True)
    for r in by_name_len:
        if r["code"] in seen:
            continue
        name = str(r.get("name") or "")
        aliases = [name]
        for suffix in ("グループホールディングス", "ホールディングス", "フィナンシャルG", "株式会社", "工業", "製作所", "自動車"):
            if name.endswith(suffix) and len(name) - len(suffix) >= 2:
                aliases.append(name[: -len(suffix)])
        for m in re.findall(r"\(([^)]+)\)", name):
            if len(m) >= 2:
                aliases.append(m)

        for alias in aliases:
            a = alias.strip().lower()
            if len(a) >= 2 and a in msg_norm:
                matched.append(r)
                seen.add(r["code"])
                break
        if len(matched) >= 4:
            break

    return matched


def _extract_top_n(message: str, default: int = 3) -> int:
    m = re.search(r"(?:トップ|TOP|top)\s*(\d+)|(\d+)\s*(?:銘柄|社|選|つ)", message)
    if m:
        val = int(m.group(1) or m.group(2))
        return max(1, min(10, val))
    return default


def _mode_header(params: Dict[str, Any]) -> str:
    hp = params.get("holding_period", 10)
    yr = params.get("yoichi_r", 0.072) * 100
    yg = params.get("yoichi_g_cap", 0.02) * 100
    jgb = params.get("jgb_10y_yield", 0.0266) * 100
    mode = "洋一モード" if params.get("valuation_mode", "yoichi") == "yoichi" else "従来（配当モデル）"
    return f"前提: {mode}（{hp}年保有 r={yr:.1f}% / g上限={yg:.1f}% / 10年国債={jgb:.2f}%）"


def answer_locally(
    message: str,
    results: List[Dict[str, Any]],
    summary: Dict[str, Any],
    coverage: Dict[str, Any],
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Analyze scanned SQLite stock data locally without any external API key."""
    params = params or {}
    if not results:
        total = coverage.get("universe_total", 0)
        return {
            "reply": (
                f"まだスキャン済みデータがありません（対象ユニバース: {total:,}社）。\n"
                "現在バックグラウンドで自動スキャンが進行中ですので、数十秒ほど待ってからもう一度タップしてみてください！\n"
                "※特定の銘柄（例: 2502）をすぐ見たい場合は「★ お気に入り」タブの直接追加欄から1タップで取得できます。"
            ),
            "engine": "local",
            "model": "GGMローカル分析エンジン",
            "matched_codes": [],
        }

    msg = message.strip()
    mentioned = _find_mentioned_stocks(msg, results)

    # Check if user typed a 4-digit code not yet in scanned results
    raw_codes = re.findall(r"(?<![0-9A-Za-z])([0-9][0-9A-Za-z]{3})(?![0-9A-Za-z年])", msg)
    if raw_codes and not mentioned:
        missing = ", ".join(raw_codes[:3])
        return {
            "reply": (
                f"証券コード【{missing}】はまだ現在のスキャン済みキャッシュに含まれていません。\n"
                f"「★ お気に入り」タブの入力欄に `{raw_codes[0]}` を入力して「★ 追加＆データ取得」を押すと、数秒で両モデル比較が可能になります！"
            ),
            "engine": "local",
            "model": "GGMローカル分析エンジン",
            "matched_codes": [],
        }

    # 1) Specific stock diagnosis or dual-model comparison
    if mentioned:
        if len(mentioned) == 1:
            r = mentioned[0]
            return {
                "reply": _format_single_diagnosis(r, params),
                "engine": "local",
                "model": "GGMローカル分析エンジン",
                "matched_codes": [r["short_code"]],
            }
        header = f"ご指定の {len(mentioned)}銘柄を両モデルで比較しました（{_mode_header(params)}）：\n\n"
        body = "\n\n".join(_format_stock_card_text(i + 1, r) for i, r in enumerate(mentioned))
        best = max(mentioned, key=lambda x: (1 if x.get("is_undervalued") else 0, x.get("score") or 0))
        footer = f"\n\n▶ 総合バランス最上位: 【{best['short_code']}】{best['name']}（スコア {best['score']:.0f}）"
        return {
            "reply": header + body + footer,
            "engine": "local",
            "model": "GGMローカル分析エンジン",
            "matched_codes": [r["short_code"] for r in mentioned],
        }

    undervalued = [r for r in results if r.get("is_undervalued") and not r.get("yoichi_deficit")]
    pool = undervalued if undervalued else [r for r in results if not r.get("yoichi_deficit")] or results
    hdr = _mode_header(params)

    # 2) JGB / Deposit comparison ("国債よりお得" / "国債")
    if any(k in msg for k in ("国債", "預金", "スプレッド")):
        n = _extract_top_n(msg, 5)
        jgb_beats = [
            r
            for r in results
            if not r.get("yoichi_deficit")
            and r.get("div_spread_jgb") is not None
            and r["div_spread_jgb"] >= 0.015
        ]
        target = jgb_beats if jgb_beats else [r for r in results if r.get("div_spread_jgb") is not None]
        target.sort(
            key=lambda x: (
                x.get("div_spread_jgb") or -9,
                x.get("earnings_spread_jgb") or -9,
                x.get("score") or 0,
            ),
            reverse=True,
        )
        top = target[:n]
        note = "（対10年国債 配当スプレッド +1.5%以上を中心に抽出）" if jgb_beats else "（スキャン済み銘柄から対国債スプレッド上位を抽出）"
        text = f"【国債対比でお得な銘柄 トップ{len(top)}】\n{hdr}\n{note}\n\n" + "\n\n".join(
            _format_stock_card_text(i + 1, r) for i, r in enumerate(top)
        )
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 3) Yoichi Mode / Holding Period recommendations ("洋一モード" / "10年保有" / "5年保有" / "20年保有")
    if any(k in msg for k in ("洋一", "保有", "利益モデル")):
        n = _extract_top_n(msg, 3)
        y_pool = [r for r in results if r.get("yoichi_margin_of_safety") is not None and not r.get("yoichi_deficit")]
        y_pool.sort(
            key=lambda x: (
                0 if x.get("special_profit_low_roe_warn") else 1,
                x.get("yoichi_margin_of_safety") or -9,
                x.get("score") or 0,
            ),
            reverse=True,
        )
        top = y_pool[:n]
        text = (
            f"【洋一モード（利益還元モデル）割安おすすめ TOP{len(top)}】\n{hdr}\n"
            "※特益・低ROE懸念の少ない銘柄を優先表示しています。\n\n"
            + "\n\n".join(_format_stock_card_text(i + 1, r) for i, r in enumerate(top))
        )
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 4) Low Volatility / Stable Price Movement
    if any(k in msg for k in ("標準偏差", "低ボラ", "ボラティリティ", "値動きが安定", "値動き安定", "安定株")):
        n = _extract_top_n(msg, 5)
        wants_high_div = any(k in msg for k in ("高配当", "利回り", "配当"))
        vol_pool = [r for r in pool if r.get("annual_volatility") is not None] or [
            r for r in results if r.get("annual_volatility") is not None
        ]
        if not vol_pool:
            return {
                "reply": "年率標準偏差データが含まれる銘柄を現在スキャン中です。数十秒ほど待ってから再度お試しください。",
                "engine": "local",
                "model": "GGMローカル分析エンジン",
                "matched_codes": [],
            }
        if wants_high_div:
            stable = [r for r in vol_pool if r["annual_volatility"] <= 0.22] or vol_pool
            stable.sort(
                key=lambda x: (1 if x.get("low_volatility") else 0, x.get("dividend_yield") or 0, -(x.get("annual_volatility") or 9.0)),
                reverse=True,
            )
            title = f"【値動き安定 × 高配当 トップ{min(n, len(stable))}】"
            top = stable[:n]
        else:
            vol_pool.sort(key=lambda x: (x.get("annual_volatility") if x.get("annual_volatility") is not None else 9.0, -(x.get("score") or 0)))
            title = f"【低ボラティリティ（年率標準偏差が低い安定株）トップ{min(n, len(vol_pool))}】"
            top = vol_pool[:n]
        text = f"{title}\n{hdr}\n\n" + "\n\n".join(_format_stock_card_text(i + 1, r) for i, r in enumerate(top))
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 5) Domestic-only / No China Risk
    if any(k in msg for k in ("内需", "中国", "チャイナ", "外需除外")):
        n = _extract_top_n(msg, 5)
        dom = [r for r in pool if not r.get("china_risk")] or [r for r in results if not r.get("china_risk")]
        dom.sort(key=lambda x: (1 if x.get("is_undervalued") else 0, x.get("score") or 0, x.get("margin_of_safety") or -9), reverse=True)
        top = dom[:n]
        if not top:
            return {
                "reply": "現在スキャン済みのデータ内に内需株がまだ見つかっていません。自動スキャンが進むのを待って再度お試しください。",
                "engine": "local",
                "model": "GGMローカル分析エンジン",
                "matched_codes": [],
            }
        text = f"【内需中心・中国リスク低減 トップ{len(top)}】\n{hdr}\n\n" + "\n\n".join(
            _format_stock_card_text(i + 1, r) for i, r in enumerate(top)
        )
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 6) High dividend & safe
    if any(k in msg for k in ("高配当", "利回り", "配当")):
        n = _extract_top_n(msg, 5)
        safe_div = [
            r
            for r in results
            if (r.get("dividend_yield") or 0) > 0
            and not r.get("high_payout_risk")
            and not r.get("low_equity_risk")
            and r.get("ocf_positive")
        ]
        target = safe_div if safe_div else pool
        target.sort(key=lambda x: (x.get("dividend_yield") or 0, x.get("score") or 0), reverse=True)
        top = target[:n]
        text = f"【高配当＆財務安全ランキング トップ{len(top)}】\n{hdr}\n\n" + "\n\n".join(
            _format_stock_card_text(i + 1, r) for i, r in enumerate(top)
        )
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 7) Undervalued ranking (active mode)
    if any(k in msg for k in ("割安", "乖離", "理論株価")):
        n = _extract_top_n(msg, 5)
        val_stocks = [r for r in pool if r.get("margin_of_safety") is not None]
        val_stocks.sort(key=lambda x: (x.get("margin_of_safety") or -9, x.get("score") or 0), reverse=True)
        top = val_stocks[:n]
        text = f"【割安度 トップ{len(top)}】\n{hdr}\n\n" + "\n\n".join(
            _format_stock_card_text(i + 1, r) for i, r in enumerate(top)
        )
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 8) Default top picks
    n = _extract_top_n(msg, 3)
    ranked = sorted(pool, key=lambda x: (1 if x.get("is_undervalued") else 0, x.get("score") or 0, x.get("margin_of_safety") or -9), reverse=True)
    top = ranked[:n]
    text = (
        f"【総合おすすめ トップ{len(top)}】\n{hdr}\n"
        f"スキャン進捗: {coverage.get('cached_live_in_universe', len(results)):,}/{coverage.get('universe_total', len(results)):,}社（割安 {len(undervalued)}社）\n\n"
        + "\n\n".join(_format_stock_card_text(i + 1, r) for i, r in enumerate(top))
        + "\n\n💡 「2502を両モデル比較」「国債よりお得な株は？」など自由にお尋ねください。"
    )
    return {
        "reply": text,
        "engine": "local",
        "model": "GGMローカル分析エンジン",
        "matched_codes": [r["short_code"] for r in top],
    }


def _build_gemini_context(
    message: str,
    results: List[Dict[str, Any]],
    summary: Dict[str, Any],
    coverage: Dict[str, Any],
    params: Dict[str, Any],
) -> str:
    mentioned = _find_mentioned_stocks(message, results)
    undervalued = [r for r in results if r.get("is_undervalued")]
    top_scored = sorted(results, key=lambda x: (1 if x.get("is_undervalued") else 0, x.get("score") or 0), reverse=True)

    selected: List[Dict[str, Any]] = []
    seen = set()
    for r in mentioned + undervalued[:12] + top_scored[:15]:
        if r["code"] not in seen:
            seen.add(r["code"])
            selected.append(r)
        if len(selected) >= 25:
            break

    rows = []
    for r in selected:
        y_str = "赤字" if r.get("yoichi_deficit") else _fmt_yen(r.get("yoichi_intrinsic_price"))
        rows.append(
            f"{r['short_code']} {r['name']}({r['sector']}) "
            f"株価:{_fmt_yen(r.get('current_price'))} "
            f"利益モデルP*:{y_str}(理論PER:{r.get('yoichi_theoretical_per') or '-'}倍,割安度:{_fmt_pct(r.get('yoichi_margin_of_safety'), 1, True)}) "
            f"配当モデルP*:{_fmt_yen(r.get('dividend_intrinsic_price'))}(割安度:{_fmt_pct(r.get('dividend_margin_of_safety'), 1, True)}) "
            f"配当利回り:{_fmt_pct(r.get('dividend_yield'), 2)}(対国債:{_fmt_pct(r.get('div_spread_jgb'), 2, True)}) "
            f"益利回り対国債:{_fmt_pct(r.get('earnings_spread_jgb'), 2, True)} "
            f"非減配:{r.get('consecutive_non_cut_years', 0)}年 "
            f"標準偏差(年率):{_fmt_pct(r.get('annual_volatility'), 1)} "
            f"自己資本比率:{_fmt_pct(r.get('equity_ratio'), 1)} 配当性向:{_fmt_pct(r.get('payout_ratio'), 1)} "
            f"注意:{_risk_tags(r)} スコア:{r.get('score', 0):.0f}"
        )

    return (
        f"{_mode_header(params)}\n"
        f"定期預金金利参考={params.get('deposit_rate', 0.003)*100:.2f}%\n"
        f"スキャン状況: {coverage.get('cached_live_in_universe', len(results))}/{coverage.get('universe_total', len(results))}社取得済, "
        f"割安銘柄: {summary.get('undervalued_count', 0)}社\n"
        f"上位および言及銘柄データ:\n" + "\n".join(rows)
    )


def answer_with_gemini(
    api_key: str,
    message: str,
    history: List[Dict[str, str]],
    results: List[Dict[str, Any]],
    summary: Dict[str, Any],
    coverage: Dict[str, Any],
    params: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Call Google Gemini 2.5 Flash with Yoichi Mode + Dividend Model scanned data context."""
    context_text = _build_gemini_context(message, results, summary, coverage, params)
    system_prompt = (
        "あなたは日本株のバリュー投資・洋一モード（利益還元式 EPS÷(r-g)）および配当割引モデル（GGM）専門の投資相談アシスタントです。\n"
        "必ず提供された最新スキャンデータ内の実数値だけを根拠に回答し、データにない株価や決算数値を創作しないでください。\n"
        "利益モデル理論株価（＋理論PER）・配当モデル理論株価・対10年国債スプレッド・年率標準偏差をバランスよく踏まえて回答してください。\n"
        "特益・低ROE注意、国債対比で妙味薄い注意、外需・中国注意、高配当性向注意などがある場合は必ず触れてください。\n"
        "スマホ（iPhone）で読みやすい簡潔な箇条書きと銘柄コード【xxxx】で回答し、最後に投資判断は自己責任である旨を1行だけ添えてください。"
    )

    contents: List[Dict[str, Any]] = []
    for turn in history[-6:]:
        role = "model" if turn.get("role") == "assistant" else "user"
        text = str(turn.get("text") or "").strip()
        if text:
            contents.append({"role": role, "parts": [{"text": text}]})

    contents.append(
        {
            "role": "user",
            "parts": [{"text": f"【アプリ内の最新スキャンデータ】\n{context_text}\n\n【ユーザーからの質問】\n{message}"}],
        }
    )

    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 950},
    }

    resp = requests.post(
        GEMINI_ENDPOINT,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        json=payload,
        timeout=25,
    )
    resp.raise_for_status()
    data = resp.json()
    candidates = data.get("candidates") or []
    if not candidates:
        return None
    parts = candidates[0].get("content", {}).get("parts") or []
    reply_text = "".join(str(p.get("text") or "") for p in parts).strip()
    if not reply_text:
        return None

    mentioned = _find_mentioned_stocks(reply_text + " " + message, results)
    return {
        "reply": reply_text,
        "engine": "gemini",
        "model": GEMINI_MODEL,
        "matched_codes": [r["short_code"] for r in mentioned[:5]],
    }


def generate_chat_reply(
    message: str,
    history: List[Dict[str, str]],
    results: List[Dict[str, Any]],
    summary: Dict[str, Any],
    coverage: Dict[str, Any],
    params: Dict[str, Any],
) -> Dict[str, Any]:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if api_key and results:
        try:
            gem = answer_with_gemini(api_key, message, history, results, summary, coverage, params)
            if gem:
                return gem
        except Exception:
            fallback = answer_locally(message, results, summary, coverage, params=params)
            fallback["reply"] += "\n\n※Gemini API応答エラーのためローカル分析エンジンで回答しました。"
            return fallback

    return answer_locally(message, results, summary, coverage, params=params)
