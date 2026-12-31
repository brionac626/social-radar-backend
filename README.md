# social-radar-backend

目前僅初始化。規格見同層 social-radar-docs-hub，契約版本 0.1.0。

FastAPI · PostgreSQL · 8000

- BE-01 後端基礎
- BE-02 PTT 收集
- BE-03 Threads 收集
- BE-04 趨勢 API
- BE-05 AI 分析
- BE-06 跨平台與搜尋
- BE-07 異常偵測
- BE-08 維運
## 開發
Python 3.12 與 uv。複製 .env.example 至 .env，填入 Hub 資料庫密碼。先從 Hub 執行 docker compose up -d --wait db。回到本倉庫執行

```sh
uv sync --frozen
uv run alembic upgrade head
uv run python -m app.services.seed
uv run python -m app.main
```

GET /api/v1/health 在兩秒內檢查連線、六表與 vector。連線失敗回 503，服務恢復再請求即可。初始化只補缺少的來源和監測目標，不啟用收集。作者限平台內去識別代碼。

執行 uv run pytest，只有 APP_ENV=test 且指向專用空白測試庫時才跑資料庫測試。回退至 base 會刪除六表，只能在可拋棄的測試庫驗證。bash scripts/contract.sh --check 比對 Hub 的 OpenAPI 0.1.0。CI 另跑 Ruff、mypy 與 Docker build。

## BE-02 · PTT Collector
預設停用，僅手動執行。先確認來源對自動化、全文保存及刪除的規定。遇年齡、驗證或登入限制即停止。合成樣本覆蓋六個看板，沒有通過線上驗證。測試不連 PTT。

先升級至 0002 並執行 seed，uv run radar targets list 列出看板。只對已確認允許的看板使用 targets set BOARD --enable。另需在本機 .env 啟用 PTT_ENABLED，正式寫入須具備至少 32 位元組的隨機 AUTHOR_PSEUDONYM_SECRET。乾跑仍會存取網路。勿將密鑰、真實帳號或原文提交到公開倉庫。

```sh
uv run radar collect ptt --check-access --board "$BOARD"
uv run radar collect ptt --board "$BOARD" --dry-run --limit 5
uv run radar collect ptt --board "$BOARD" --limit 10
uv run radar jobs list --source ptt
uv run radar stats --source ptt
uv run radar retention cleanup --dry-run
```

正式收集前後依文章發布日清除超過保存期限的資料。停用收集時仍須手動執行 retention cleanup。詳見同層 Hub 的 /ptt/ 操作文件。BE-04 才導入排程。
