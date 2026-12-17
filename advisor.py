"""Investment consultation chat advisor: Local rule/data analysis + optional Gemini 2.5 Flash integration."""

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
    if r.get("low_volatility"):
        tags.append("★低ボラ安定")
    if r.get("high_volatility"):
        tags.append("⚠値動き荒い注意")
    if r.get("high_payout_risk"):
        tags.append("⚠高配当性向注意(70%以上)")
    if r.get("china_risk"):
        tags.append(f"⚠外需・中国注意({r.get('china_risk_reason') or r.get('sector')})")
    if r.get("single_year_div_spike"):
        tags.append("⚠単年配当急増注意(理論株価は補正済)")
    if r.get("dividend_cut"):
        tags.append("⚠直近減配あり")
    return " / ".join(tags) if tags else "特段の警告なし"


def _format_stock_card_text(idx: int, r: Dict[str, Any]) -> str:
    status = "合格" if r.get("passes_all") else "参考"
    vol_str = _fmt_pct(r.get("annual_volatility"), 1)
    lines = [
        f"{idx}. 【{r['short_code']}】{r['name']}（{r['sector']}・{status}・スコア {r['score']:.0f}）",
        f"   株価 {_fmt_yen(r.get('current_price'))} → 理論株価 {_fmt_yen(r.get('intrinsic_price'))}（割安度 {_fmt_pct(r.get('margin_of_safety'), 1, True)}）",
        f"   配当利回り {_fmt_pct(r.get('dividend_yield'), 2)} / 非減配 {r.get('consecutive_non_cut_years', 0)}年 / 標準偏差(年率) {vol_str}",
        f"   営業利益率 {_fmt_pct(r.get('op_margin'), 1)} / 自己資本比率 {_fmt_pct(r.get('equity_ratio'), 1)} / 配当性向 {_fmt_pct(r.get('payout_ratio'), 1)} / 営業CF {_fmt_oku(r.get('ocf_oku'))}",
        f"   評価・注意: {_risk_tags(r)}",
    ]
    return "\n".join(lines)


def _format_single_diagnosis(r: Dict[str, Any]) -> str:
    verdict = "✅ 現在の全条件に合格しています。" if r.get("passes_all") else f"⚠ 現在の条件では対象外（理由: {' / '.join(r.get('fail_reasons') or ['条件未達'])}）"
    lines = [
        f"【{r['short_code']} {r['name']}（{r['sector']}）の診断】",
        verdict,
        "",
        "■ バリュエーション（ゴードン成長モデル）",
        f"・現在株価: {_fmt_yen(r.get('current_price'))} / 理論株価 P*: {_fmt_yen(r.get('intrinsic_price'))}",
        f"・割安度（安全余裕率）: {_fmt_pct(r.get('margin_of_safety'), 1, True)}（上昇余地 {_fmt_pct(r.get('upside_pct'), 1, True)}）",
        f"・年間配当 D0: {_fmt_yen(r.get('d0'))}（利回り {_fmt_pct(r.get('dividend_yield'), 2)}）",
        f"・適用成長率 g: {_fmt_pct(r.get('g_used'), 2)}（過去トレンド {_fmt_pct(r.get('g_raw'), 2)} / 割引率 r={_fmt_pct(r.get('discount_rate'), 2)}）",
        "",
        "■ 値動きの安定性・配当履歴",
        f"・標準偏差（年率ボラティリティ）: {_fmt_pct(r.get('annual_volatility'), 1)}（{'低ボラ安定' if r.get('low_volatility') else '値動き荒い注意' if r.get('high_volatility') else '標準水準'}）",
        f"・連続非減配年数: {r.get('consecutive_non_cut_years', 0)}年（過去5年: {r.get('div_trend_5y_str') or '—'}）",
        f"・配当性向: {_fmt_pct(r.get('payout_ratio'), 1)} / 時価総額: {_fmt_oku(r.get('market_cap_oku'))}",
        "",
        "■ 収益力・財務安全性",
        f"・営業利益: {_fmt_oku(r.get('op_income_oku'))}（利益率 {_fmt_pct(r.get('op_margin'), 1)} / 連続黒字 {r.get('consecutive_profitable_years', 0)}期）",
        f"・自己資本比率: {_fmt_pct(r.get('equity_ratio'), 1)}",
        f"・営業CF: {_fmt_oku(r.get('ocf_oku'))}（連続プラス {r.get('consecutive_positive_ocf_years', 0)}期 / 営業利益比 {r.get('ocf_to_op_ratio') if r.get('ocf_to_op_ratio') is not None else '—'}倍）",
        "",
        f"■ リスク・注意点: {_risk_tags(r)}",
        f"■ 総合スコア: {r.get('score', 0):.1f} / 100",
    ]
    return "\n".join(lines)


def _find_mentioned_stocks(message: str, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Find stocks explicitly mentioned by 4-char code or company name."""
    matched: List[Dict[str, Any]] = []
    seen = set()

    # 1) Match 4-char TSE codes (e.g., 7203, 130A)
    for token in re.findall(r"\b([0-9][0-9A-Za-z]{3})\b", message):
        code_upper = token.upper()
        for r in results:
            if r["short_code"].upper() == code_upper and r["code"] not in seen:
                matched.append(r)
                seen.add(r["code"])

    # 2) Match Japanese/English company names (longest names first to avoid partial collisions)
    msg_norm = message.lower().replace("　", " ")
    by_name_len = sorted(results, key=lambda x: len(x.get("name", "")), reverse=True)
    for r in by_name_len:
        if r["code"] in seen:
            continue
        name = str(r.get("name") or "")
        # Also match cleaned alias without "(NTT)" / "ホールディングス" / "フィナンシャルG"
        aliases = [name]
        for suffix in ("ホールディングス", "フィナンシャルG", "株式会社", "工業", "製作所", "自動車"):
            if name.endswith(suffix) and len(name) - len(suffix) >= 2:
                aliases.append(name[: -len(suffix)])
        # Parenthesized ticker alias e.g. NTT, JT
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
    m = re.search(r"トップ\s*(\d+)|(\d+)\s*(?:銘柄|社|選|つ)", message)
    if m:
        val = int(m.group(1) or m.group(2))
        return max(1, min(10, val))
    return default


def answer_locally(
    message: str,
    results: List[Dict[str, Any]],
    summary: Dict[str, Any],
    coverage: Dict[str, Any],
) -> Dict[str, Any]:
    """Analyze scanned SQLite stock data locally without any external API key."""
    if not results:
        total = coverage.get("universe_total", 0)
        return {
            "reply": (
                f"まだスキャン済みデータがありません（対象ユニバース: {total:,}社）。\n"
                "現在バックグラウンドで自動スキャンが進行中ですので、数十秒ほど待ってからもう一度タップしてみてください！"
            ),
            "engine": "local",
            "model": "GGMローカル分析エンジン",
            "matched_codes": [],
        }

    msg = message.strip()
    mentioned = _find_mentioned_stocks(msg, results)

    # 1) Specific stock diagnosis or comparison
    if mentioned:
        if len(mentioned) == 1:
            r = mentioned[0]
            return {
                "reply": _format_single_diagnosis(r),
                "engine": "local",
                "model": "GGMローカル分析エンジン",
                "matched_codes": [r["short_code"]],
            }
        header = f"ご指定の {len(mentioned)}銘柄を比較しました（割引率 r={_fmt_pct(mentioned[0].get('discount_rate'), 2)}）：\n\n"
        body = "\n\n".join(_format_stock_card_text(i + 1, r) for i, r in enumerate(mentioned))
        best = max(mentioned, key=lambda x: (1 if x["passes_all"] else 0, x.get("score") or 0))
        footer = f"\n\n▶ 総合バランス最上位: 【{best['short_code']}】{best['name']}（スコア {best['score']:.0f}）"
        return {
            "reply": header + body + footer,
            "engine": "local",
            "model": "GGMローカル分析エンジン",
            "matched_codes": [r["short_code"] for r in mentioned],
        }

    passed = [r for r in results if r.get("passes_all")]
    pool = passed if passed else results
    pool_note = (
        f"（全条件合格 {len(passed)}銘柄から抽出）"
        if passed
        else f"（現在の厳格基準での全条件合格は0件のため、スキャン済 {len(results)}銘柄のスコア上位から参考抽出）"
    )

    # 2) Low Volatility / Stable Price Movement (including "標準偏差が低い" / "低ボラ" / "値動きが安定した高配当")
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
                key=lambda x: (
                    1 if x.get("low_volatility") else 0,
                    x.get("dividend_yield") or 0,
                    -(x.get("annual_volatility") or 9.0),
                ),
                reverse=True,
            )
            title = f"【値動き安定 × 高配当 トップ{min(n, len(stable))}】"
            top = stable[:n]
        else:
            vol_pool.sort(
                key=lambda x: (
                    x.get("annual_volatility") if x.get("annual_volatility") is not None else 9.0,
                    -(x.get("score") or 0),
                )
            )
            title = f"【低ボラティリティ（年率標準偏差が低い安定株）トップ{min(n, len(vol_pool))}】"
            top = vol_pool[:n]
        text = f"{title}{pool_note}\n\n" + "\n\n".join(
            _format_stock_card_text(i + 1, r) for i, r in enumerate(top)
        )
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 3) Domestic-only / No China Risk
    if any(k in msg for k in ("内需", "中国", "チャイナ", "外需除外")):
        n = _extract_top_n(msg, 5)
        dom = [r for r in pool if not r.get("china_risk")]
        if not dom:
            dom = [r for r in results if not r.get("china_risk")]
            pool_note = "（内需系の全条件合格が少ないため、スキャン済み内需株の上位を抽出）"
        dom.sort(key=lambda x: (1 if x["passes_all"] else 0, x.get("score") or 0, x.get("margin_of_safety") or -9), reverse=True)
        top = dom[:n]
        if not top:
            return {
                "reply": "現在スキャン済みのデータ内に「外需・中国注意」以外の内需株がまだ見つかっていません。自動スキャンが進むのを待って再度お試しください。",
                "engine": "local",
                "model": "GGMローカル分析エンジン",
                "matched_codes": [],
            }
        text = f"【内需中心・中国リスク低減 トップ{len(top)}】{pool_note}\n\n" + "\n\n".join(
            _format_stock_card_text(i + 1, r) for i, r in enumerate(top)
        )
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 3) High dividend & safe
    if any(k in msg for k in ("高配当", "利回り", "配当")):
        if any(k in msg for k in ("減配なし", "非減配", "連続増配", "5年")):
            n = _extract_top_n(msg, 5)
            nc = [r for r in pool if r.get("no_cut_5y")] or [r for r in results if r.get("no_cut_5y")]
            nc.sort(key=lambda x: (x.get("consecutive_non_cut_years") or 0, x.get("score") or 0), reverse=True)
            top = nc[:n]
            if not top:
                return {
                    "reply": "過去5年減配なしを満たす銘柄がまだスキャン結果にありません。スキャンが進んでから再度お試しください。",
                    "engine": "local",
                    "model": "GGMローカル分析エンジン",
                    "matched_codes": [],
                }
            text = f"【過去5年減配なし・安定配当 トップ{len(top)}】\n\n" + "\n\n".join(
                _format_stock_card_text(i + 1, r) for i, r in enumerate(top)
            )
            return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

        n = _extract_top_n(msg, 5)
        safe_div = [
            r
            for r in results
            if (r.get("dividend_yield") or 0) > 0
            and (r.get("equity_ratio") or 0) >= 0.40
            and (r.get("payout_ratio") is None or r.get("payout_ratio") <= 0.65)
            and (r.get("ocf_oku") or 0) > 0
        ]
        target = safe_div if safe_div else pool
        target.sort(key=lambda x: (x.get("dividend_yield") or 0, x.get("score") or 0), reverse=True)
        top = target[:n]
        note = "（自己資本比率40%以上・営業CFプラス・配当性向65%以下の安全基準クリア銘柄から利回り順）" if safe_div else pool_note
        text = f"【高配当＆財務安全ランキング トップ{len(top)}】{note}\n\n" + "\n\n".join(
            _format_stock_card_text(i + 1, r) for i, r in enumerate(top)
        )
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 4) Cash flow strength
    if any(k in msg for k in ("キャッシュ", "営業cf", "営業CF", "現金", "fcf", "フリー")):
        n = _extract_top_n(msg, 3)
        cf_stocks = [r for r in pool if (r.get("ocf_oku") or 0) > 0] or [r for r in results if (r.get("ocf_oku") or 0) > 0]
        cf_stocks.sort(
            key=lambda x: (
                1 if (x.get("ocf_to_op_ratio") or 0) >= 1.0 else 0,
                x.get("consecutive_positive_ocf_years") or 0,
                x.get("score") or 0,
            ),
            reverse=True,
        )
        top = cf_stocks[:n]
        text = f"【キャッシュ創出力重視 トップ{len(top)}】{pool_note}\n\n" + "\n\n".join(
            _format_stock_card_text(i + 1, r) for i, r in enumerate(top)
        )
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 5) Undervalued / Margin of Safety ranking
    if any(k in msg for k in ("割安", "乖離", "理論株価", "バーゲン", "お買い得")):
        n = _extract_top_n(msg, 5)
        val_stocks = [r for r in pool if r.get("margin_of_safety") is not None]
        val_stocks.sort(key=lambda x: (x.get("margin_of_safety") or -9, x.get("score") or 0), reverse=True)
        top = val_stocks[:n]
        text = f"【理論株価ベース割安度 トップ{len(top)}】{pool_note}\n\n" + "\n\n".join(
            _format_stock_card_text(i + 1, r) for i, r in enumerate(top)
        )
        return {"reply": text, "engine": "local", "model": "GGMローカル分析エンジン", "matched_codes": [r["short_code"] for r in top]}

    # 6) Default / "おすすめ" / Top picks summary
    n = _extract_top_n(msg, 3)
    ranked = sorted(pool, key=lambda x: (1 if x["passes_all"] else 0, x.get("score") or 0, x.get("margin_of_safety") or -9), reverse=True)
    top = ranked[:n]
    cov_c = coverage.get("cached_live_in_universe", len(results))
    cov_t = coverage.get("universe_total", len(results))
    text = (
        f"【総合おすすめ トップ{len(top)}】{pool_note}\n"
        f"スキャン進捗: {cov_c:,}/{cov_t:,}銘柄（合格 {len(passed)}銘柄）\n\n"
        + "\n\n".join(_format_stock_card_text(i + 1, r) for i, r in enumerate(top))
        + "\n\n💡 銘柄名や4桁コード（例：「KDDIの診断」「8058と8031を比較」）を送ると個別分析もできます。"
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
    passed = [r for r in results if r.get("passes_all")]
    top_scored = sorted(results, key=lambda x: (1 if x["passes_all"] else 0, x.get("score") or 0), reverse=True)

    selected: List[Dict[str, Any]] = []
    seen = set()
    for r in mentioned + passed[:15] + top_scored[:15]:
        if r["code"] not in seen:
            seen.add(r["code"])
            selected.append(r)
        if len(selected) >= 25:
            break

    rows = []
    for r in selected:
        rows.append(
            f"{r['short_code']} {r['name']}({r['sector']}) "
            f"判定:{'合格' if r['passes_all'] else '対象外'} "
            f"株価:{_fmt_yen(r.get('current_price'))} 理論株価:{_fmt_yen(r.get('intrinsic_price'))} "
            f"割安度:{_fmt_pct(r.get('margin_of_safety'), 1, True)} "
            f"利回り:{_fmt_pct(r.get('dividend_yield'), 2)} 非減配:{r.get('consecutive_non_cut_years', 0)}年 "
            f"5年配当:{r.get('div_trend_5y_str') or '-'} "
            f"営業利益率:{_fmt_pct(r.get('op_margin'), 1)} 自己資本比率:{_fmt_pct(r.get('equity_ratio'), 1)} "
            f"配当性向:{_fmt_pct(r.get('payout_ratio'), 1)} 営業CF:{_fmt_oku(r.get('ocf_oku'))} "
            f"標準偏差(年率):{_fmt_pct(r.get('annual_volatility'), 1)} 時価総額:{_fmt_oku(r.get('market_cap_oku'))} "
            f"中国注意:{'あり' if r.get('china_risk') else 'なし'} 単年急増:{'あり' if r.get('single_year_div_spike') else 'なし'} "
            f"スコア:{r.get('score', 0):.0f}"
        )

    return (
        f"現在のスクリーニング設定: 割引率r={params.get('discount_rate', 0.052)*100:.2f}%, "
        f"配当成長率g通常上限={params.get('g_cap', 0.02)*100:.2f}%（5年非減配・増配基調ボーナス上限={params.get('g_cap_bonus', 0.028)*100:.1f}%）, "
        f"最低営業利益率={params.get('min_operating_margin', 0.07)*100:.1f}%, "
        f"最低割安度={params.get('min_margin_of_safety', 0.05)*100:.1f}%, "
        f"最低自己資本比率={params.get('min_equity_ratio', 0.35)*100:.0f}%, "
        f"上限配当性向={params.get('max_payout_ratio', 0.65)*100:.0f}%\n"
        f"スキャン状況: {coverage.get('cached_live_in_universe', len(results))}/{coverage.get('universe_total', len(results))}社取得済, "
        f"条件合格: {summary.get('passed_count', 0)}社\n"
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
    """Call Google Gemini 2.5 Flash with scanned stock data as grounded context."""
    context_text = _build_gemini_context(message, results, summary, coverage, params)
    system_prompt = (
        "あなたは日本株のバリュー投資・配当割引モデル（ゴードン成長モデル）専門の投資相談アシスタントです。\n"
        "必ず提供された最新スキャンデータ内の実数値だけを根拠に回答し、データにない株価や決算数値を創作しないでください。\n"
        "スマホ（iPhone）のチャット画面で読みやすいよう、簡潔な箇条書きと銘柄コード【xxxx】を添えて日本語で分かりやすく回答してください。\n"
        "中国リスク（外需注意）や単年特別配当の急増がある場合は必ず注意点として触れてください。\n"
        "最後に投資判断は自己責任である旨を1行だけ簡潔に添えてください。"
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
        "generationConfig": {
            "temperature": 0.4,
            "maxOutputTokens": 900,
        },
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
    """Use Gemini 2.5 Flash if GEMINI_API_KEY is configured, else local analysis engine."""
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if api_key and results:
        try:
            gem = answer_with_gemini(api_key, message, history, results, summary, coverage, params)
            if gem:
                return gem
        except Exception:
            # Graceful fallback to local engine so chat never breaks
            fallback = answer_locally(message, results, summary, coverage)
            fallback["reply"] += "\n\n※Gemini API応答エラーのためローカル分析エンジンで回答しました。"
            return fallback

    return answer_locally(message, results, summary, coverage)
