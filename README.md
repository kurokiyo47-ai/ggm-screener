# ゴードン成長スクリーナー JP (PWA / iPhone対応)

東証プライム・全上場銘柄を対象に、**ゴードン成長モデル（DDM）の理論株価 × 営業利益クオリティ × 自己資本比率（マスト）・配当性向・営業キャッシュフロー**で割安優良企業を自動抽出するローカル＆クラウド対応 Web アプリ（PWA）です。

## 主な機能

- **100% 実データ抽出（JPX公式一覧＋Yahoo Finance）**:
  - JPX公式「東証上場銘柄一覧」を自動取得・内蔵（東証プライム 1,544社 / TOPIX500 / 東証全上場 3,689社 / 33業種）
  - 共有レート制御付き並列取得（1〜3並列）、段階スキャン（50/100/300/全件）、429自動バックオフ、SQLite永続キャッシュによる中断・再開に対応
- **ゴードン成長モデル＋営業利益＋財務健全性**:
  - 過去配当実績（3〜5年CAGR）＋上限キャップで理論株価 $P^* = \frac{D_0(1+g)}{r-g}$ を算出
  - 営業利益率・営業利益額・連続営業黒字年数・増益フィルタ
  - **自己資本比率（デフォルト40%以上マスト）**・**配当性向（上限65%）**・**営業CF（連続プラス・営業CF≧営業利益）**
- **iPhone / PWA 特化 UI/UX**:
  - 画面幅 768px 以下では自動でモダンなカード型リストに切替
  - ワンタップ条件プリセット（「デフォルト」「鉄壁高配当」「キャッシュ創出力重視」）
  - スライド式ボトムシート（フィルタ設定・銘柄詳細）＆ Safe Area 対応
  - スケルトンスクリーン、`tabular-nums`、ホーム画面固定アイコン（`manifest.json` / `apple-touch-icon`）

## ローカル起動

```powershell
cd C:\Users\kurokiyo47\.gemini\antigravity\scratch\gordon-growth-screener
python app.py --port 8080 --open
```

## Render（無料クラウド）公開手順

1. このフォルダを GitHub の新規リポジトリへ push します。
2. [Render](https://render.com) にログインし、**New + → Web Service**（または **Blueprint**）で作成した GitHub リポジトリを選択します。
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `python app.py`
   - **Health Check Path**: `/healthz`
   - 環境変数 `PORT` は Render が自動注入し、`app.py` が自動で `0.0.0.0:$PORT` にバインドします。
3. デプロイ完了後に発行された固定 URL（例: `https://gordon-growth-screener-jp.onrender.com`）を iPhone の **Safari** で開き、**共有ボタン →「ホーム画面に追加」** をタップすると、固定アイコンから全画面アプリとして起動できます。

## テスト実行

```powershell
python -m unittest discover -s tests -v
```
