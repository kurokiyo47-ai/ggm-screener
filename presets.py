"""Curated Japanese TSE stock presets and ticker normalization utilities."""

from __future__ import annotations

import re
from typing import Dict, List, Optional

# Curated TSE Prime stocks with Japanese names and sectors.
# Grouped into meaningful presets for dividend / Gordon Growth + operating profit screening.
PRESET_STOCKS: List[Dict[str, str]] = [
    # --- 主力・高配当コア (core_dividend) ---
    {"code": "7203.T", "name": "トヨタ自動車", "sector": "輸送用機器", "group": "core_dividend"},
    {"code": "8058.T", "name": "三菱商事", "sector": "卸売業", "group": "core_dividend"},
    {"code": "8031.T", "name": "三井物産", "sector": "卸売業", "group": "core_dividend"},
    {"code": "8001.T", "name": "伊藤忠商事", "sector": "卸売業", "group": "core_dividend"},
    {"code": "8002.T", "name": "丸紅", "sector": "卸売業", "group": "core_dividend"},
    {"code": "8053.T", "name": "住友商事", "sector": "卸売業", "group": "core_dividend"},
    {"code": "9432.T", "name": "日本電信電話(NTT)", "sector": "情報・通信業", "group": "core_dividend"},
    {"code": "9433.T", "name": "KDDI", "sector": "情報・通信業", "group": "core_dividend"},
    {"code": "9434.T", "name": "ソフトバンク", "sector": "情報・通信業", "group": "core_dividend"},
    {"code": "2914.T", "name": "日本たばこ産業(JT)", "sector": "食料品", "group": "core_dividend"},
    {"code": "4063.T", "name": "信越化学工業", "sector": "化学", "group": "core_dividend"},
    {"code": "4502.T", "name": "武田薬品工業", "sector": "医薬品", "group": "core_dividend"},
    {"code": "4503.T", "name": "アステラス製薬", "sector": "医薬品", "group": "core_dividend"},
    {"code": "5108.T", "name": "ブリヂストン", "sector": "ゴム製品", "group": "core_dividend"},
    {"code": "6301.T", "name": "小松製作所", "sector": "機械", "group": "core_dividend"},
    {"code": "6501.T", "name": "日立製作所", "sector": "電気機器", "group": "core_dividend"},
    {"code": "6503.T", "name": "三菱電機", "sector": "電気機器", "group": "core_dividend"},
    {"code": "7267.T", "name": "本田技研工業", "sector": "輸送用機器", "group": "core_dividend"},
    {"code": "1928.T", "name": "積水ハウス", "sector": "建設業", "group": "core_dividend"},
    {"code": "1925.T", "name": "大和ハウス工業", "sector": "建設業", "group": "core_dividend"},
    {"code": "1605.T", "name": "INPEX", "sector": "鉱業", "group": "core_dividend"},
    {"code": "5020.T", "name": "ENEOSホールディングス", "sector": "石油・石炭製品", "group": "core_dividend"},
    {"code": "5401.T", "name": "日本製鉄", "sector": "鉄鋼", "group": "core_dividend"},
    {"code": "8306.T", "name": "三菱UFJフィナンシャルG", "sector": "銀行業", "group": "core_dividend"},
    {"code": "8316.T", "name": "三井住友フィナンシャルG", "sector": "銀行業", "group": "core_dividend"},
    {"code": "8411.T", "name": "みずほフィナンシャルG", "sector": "銀行業", "group": "core_dividend"},
    {"code": "8766.T", "name": "東京海上ホールディングス", "sector": "保険業", "group": "core_dividend"},
    {"code": "8591.T", "name": "オリックス", "sector": "その他金融業", "group": "core_dividend"},
    {"code": "8593.T", "name": "三菱HCキャピタル", "sector": "その他金融業", "group": "core_dividend"},
    {"code": "3003.T", "name": "ヒューリック", "sector": "不動産業", "group": "core_dividend"},
    # --- 連続増配・高収益クオリティ (quality_growth) ---
    {"code": "4452.T", "name": "花王", "sector": "化学", "group": "quality_growth"},
    {"code": "4507.T", "name": "塩野義製薬", "sector": "医薬品", "group": "quality_growth"},
    {"code": "4732.T", "name": "ユー・エス・エス", "sector": "サービス業", "group": "quality_growth"},
    {"code": "9436.T", "name": "沖縄セルラー電話", "sector": "情報・通信業", "group": "quality_growth"},
    {"code": "7164.T", "name": "全国保証", "sector": "その他金融業", "group": "quality_growth"},
    {"code": "7466.T", "name": "SPK", "sector": "卸売業", "group": "quality_growth"},
    {"code": "5947.T", "name": "リンナイ", "sector": "金属製品", "group": "quality_growth"},
    {"code": "8113.T", "name": "ユニ・チャーム", "sector": "化学", "group": "quality_growth"},
    {"code": "4901.T", "name": "富士フイルムHD", "sector": "化学", "group": "quality_growth"},
    {"code": "6326.T", "name": "クボタ", "sector": "機械", "group": "quality_growth"},
    {"code": "6981.T", "name": "村田製作所", "sector": "電気機器", "group": "quality_growth"},
    {"code": "7751.T", "name": "キヤノン", "sector": "電気機器", "group": "quality_growth"},
    {"code": "7974.T", "name": "任天堂", "sector": "その他製品", "group": "quality_growth"},
    {"code": "6861.T", "name": "キーエンス", "sector": "電気機器", "group": "quality_growth"},
    {"code": "2802.T", "name": "味の素", "sector": "食料品", "group": "quality_growth"},
    {"code": "2269.T", "name": "明治ホールディングス", "sector": "食料品", "group": "quality_growth"},
    {"code": "8439.T", "name": "東京センチュリー", "sector": "その他金融業", "group": "quality_growth"},
    {"code": "4684.T", "name": "オービック", "sector": "情報・通信業", "group": "quality_growth"},
    {"code": "9735.T", "name": "セコム", "sector": "サービス業", "group": "quality_growth"},
    {"code": "4523.T", "name": "エーザイ", "sector": "医薬品", "group": "quality_growth"},
]

PRESET_GROUPS: Dict[str, Dict[str, str]] = {
    "all": {
        "id": "all",
        "label": "全プリセット（50銘柄）",
        "description": "主力・高配当コア＋連続増配・高収益クオリティの全銘柄",
    },
    "core_dividend": {
        "id": "core_dividend",
        "label": "主力・高配当コア（30銘柄）",
        "description": "東証プライム大型・高配当の代表銘柄（商社・通信・金融・製造など）",
    },
    "quality_growth": {
        "id": "quality_growth",
        "label": "連続増配・高収益（20銘柄）",
        "description": "営業利益率が高く安定増配の実績が豊富なクオリティ銘柄",
    },
    "watchlist": {
        "id": "watchlist",
        "label": "マイウォッチリストのみ",
        "description": "ユーザーが追加した任意銘柄のみをスクリーニング",
    },
}

PRESET_BY_CODE: Dict[str, Dict[str, str]] = {s["code"]: s for s in PRESET_STOCKS}

FINANCIAL_SECTORS_JP = {"銀行業", "保険業", "証券、商品先物取引業", "その他金融業"}
FINANCIAL_SECTORS_EN = {"Financial Services", "Banks", "Insurance"}


def normalize_jp_ticker(raw: str) -> Optional[str]:
    """Normalize user input like '7203', '7203.T', '130A' into Yahoo Finance '.T' format."""
    if not raw:
        return None
    token = raw.strip().upper()
    if not token:
        return None
    # Strip optional full-width spaces or parentheses
    token = token.replace("　", "").strip()
    if token.endswith(".T"):
        base = token[:-2]
        if re.fullmatch(r"[0-9][0-9A-Z]{3}", base):
            return f"{base}.T"
        return None
    # Standard 4-char Japanese stock code (digits or TSE alphanumeric like 130A)
    if re.fullmatch(r"[0-9][0-9A-Z]{3}", token):
        return f"{token}.T"
    return None


def get_preset_codes(group_id: str) -> List[str]:
    """Return list of ticker codes for a preset group."""
    if group_id == "all":
        return [s["code"] for s in PRESET_STOCKS]
    if group_id in ("core_dividend", "quality_growth"):
        return [s["code"] for s in PRESET_STOCKS if s["group"] == group_id]
    return []
