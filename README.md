# 隨拍傳：手機照片直接傳到電腦

## 第一次安裝（新電腦）

需要 Windows 10／11、網路（下載約 150 MB 套件）、Python 3.13。

1. 解壓縮到想放照片的位置（之後不要再搬；搬了就重新執行步驟 2）。
2. 雙擊 `安裝.cmd`。沒有 Python 3.13 時會詢問是否用 winget 安裝。Windows 若跳出安全性警告，選「執行」。
3. 依提示允許手機連線（系統管理員確認）並啟動接收器。
4. 手機用內建相機掃「更新 QR Code」安裝 App，再在 App 裡掃「配對 QR Code」。

每台電腦會自動產生自己的配對憑證，App 不需要重新編譯。

## AI 建模任務（App 0.1.4 起；0.1.5 加入純文字與補充）

手機選照片＋寫指示 → 電腦上的 Claude 看照片 → 透過 fusion360 MCP 在 Fusion 建模 → 手機看到回覆與 Fusion 截圖。

- **純文字任務（App 0.1.5 起）**：照片可以不選，只寫指示也能送出。
- **補充／修改**：點任務 →「補充／修改這個任務」→ 只打字送出。新任務會帶 `parent_id`。沒附新照片時，會沿用上一個任務的照片（複製到新任務資料夾）。Claude 從 `get_task` 的 `history` 看到前幾輪的指示與回覆（最多 5 輪），會在 Fusion 既有的模型上修改，不會從頭重建。

- **排隊（預設）**：在 Claude Code 使用 photo-inbox MCP 的 `list_tasks` → `claim_task` → `get_task` → 建模 → `complete_task`。註冊一次：
  ```powershell
  claude mcp add photo-inbox --scope user -- "<專案>\.venv\Scripts\python.exe" "<專案>\photo_inbox_mcp.py"
  ```
  也可以只用 `list_recent_photos`／`get_photo` 讓 Claude 看最近收到的照片。
- **自動執行**：在 http://127.0.0.1:8765/ 勾選「允許手機任務自動執行」（只能在本機變更，預設關閉）。接收器以 `claude -p --agent fusion-3d-modeling --permission-mode dontAsk` 背景執行，只允許 Fusion 工具與 Read／Glob／Grep，一次一個任務、30 分鐘逾時、單次預算上限可調。程式在 `agent_runner.py`。
- 需要：已安裝並登入 Claude Code、fusion360 MCP 與 `~/.claude/agents/fusion-3d-modeling.md`、Fusion 360 開著且 FusionMCPBridge 增益集在執行。
- 安全：配對憑證現在能驅動 Fusion（可執行 Python），而 HTTP 不加密；只在信任的網路使用，別分享配對 QR Code。

任務 API（Bearer token）：`POST /api/tasks`（`photo_ids` 可空、`parent_id` 選填）、`GET /api/tasks`、`GET /api/tasks/{id}`、`GET /api/tasks/{id}/screenshot`、`POST /api/tasks/{id}/cancel|claim|complete`；本機限定：`GET|PUT /api/agent-settings`。

## 分享給別人

執行 `.\.venv\Scripts\python.exe make_share_package.py`，產生 `dist/隨拍傳-分享包-<版本>.zip`（約 330 KB）。
只打包白名單內的檔案，並檢查不含配對憑證、APK 簽章金鑰／密碼、照片、接收紀錄、本機 IP 與路徑。
**不要直接壓縮整個資料夾分享**：`android/signing/` 是你的簽章金鑰，外流後別人可做出覆蓋你 App 的更新版。

## 日常使用入口

請先開啟根目錄的 [00_開始使用.html](00_開始使用.html)。

- 原始照片：[收到的照片](收到的照片/)，依日期分類。
- 手機配對：[配對 QR Code](使用入口/02_配對QR碼.html)，用 App 掃描。
- 安裝更新：[更新 QR Code](使用入口/03_更新QR碼.html)，用手機內建相機掃描。
- 使用教學：[HTML 版本](使用入口/04_使用教學.html)／[Markdown 版本](使用入口/使用教學.md)。

每次執行啟動捷徑會更新網路位址與兩種 QR Code。配對成功後通常不需要每次重掃。實際檔案與程式資料夾保留原位，避免破壞既有接收紀錄及捷徑。


## Android App

手機開啟接收頁，點「下載 Android App」取得 `隨拍傳 0.1.0` APK（Android 8.0 以上）。安裝後在 App 掃描電腦配對碼，可拍照、批次選圖、自動上傳並查看接收紀錄。電腦接收器仍需保持開啟。此版需保持 App 在前景傳送，真機相機／掃碼行為待手機驗證。原始碼與建置說明位於 `android/README.md`。

## 使用

1. 雙擊「啟動照片接收器」捷徑，電腦會開啟配對頁面。
2. 手機與電腦連同一個 Wi-Fi，掃描 QR Code，在手機瀏覽器開啟。
3. 按「拍一張照片」或「從相簿選取」。選好後自動上傳；成功會顯示「電腦已收到」。
4. 原檔放在本資料夾的 `收到的照片/YYYY-MM-DD/`，重新命名避免重名覆蓋。原始名稱保留在接收紀錄。
5. 暫時不用時，雙擊「停止照片接收器」。重新啟動電腦後需要再次啟動。

本機入口：http://127.0.0.1:8765/ 。第一次使用可先開啟「允許手機連線」捷徑；Windows 會要求管理員核准，僅開放同一子網路到本程式 TCP 8765，不更改整體防火牆或網路分類。

電腦可能同時連接有線與 Wi-Fi：在配對頁選擇手機所在的網路。IP 改變後重新執行啟動捷徑，再掃碼。訪客 Wi-Fi、AP 隔離、公司網路規則或 VPN 可能阻擋裝置互連；同一個 Wi-Fi 名稱不保證互通。可以改用手機熱點，讓電腦連入後重新啟動接收器。

## 功能與限制

- JPEG、PNG、WebP、HEIC/HEIF、AVIF，每張上限 40 MB；可批次選取，依序傳送。
- 逐塊寫入磁碟，另外建立縮圖；不重新壓縮收到的原始檔。手機瀏覽器／相簿在送出前是否轉檔，由手機決定。
- 拍照按鈕使用瀏覽器檔案選取器的相機提示；實際顯示相機或選擇選單依手機瀏覽器而定。
- 上傳斷線可按重試；同一頁面的重試使用同一識別碼，不會重複產生已完成檔案。尚未支援跨頁恢復或斷點續傳。
- 請保持手機頁面開啟直到完成；手機鎖屏可能暫停瀏覽器。
- 此版是可信任區域網路內的 HTTP 工具，沒有 HTTPS；照片不傳至雲端，不適合公開 Wi-Fi 或對外網開放。
- QR Code 包含配對憑證。只有本機頁面可取得憑證，手機 API 需要 Bearer token。不要將 QR Code 或完整配對連結公開分享。
- 要重新配對：先停止接收器，刪除 `data/pairing-token.txt`，再啟動。
- 照片與 EXIF 原樣保留，接收頁不會自動刪除檔案。

## 開發

Python 3.13。首次建立環境：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
```

三個捷徑使用 Windows 內建 PowerShell 5.1（`C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe`），不依賴另外安裝的 PowerShell 7。`.ps1` 必須存成 **UTF-8 with BOM**，否則 5.1 會把中文訊息讀成亂碼。

`server.py` 是 FastAPI API；`web/` 是無框架手機／桌面頁面。SQLite 保存接收紀錄。單一處理程序、上傳互斥，限制高解析照片解碼時的尖峰記憶體。

執行測試：`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`。測試使用獨立暫存資料夾，不會污染正式照片資料夾。

API：`GET /api/photos`、`PUT /api/uploads/{uuid}`、`GET /api/photos/{uuid}/thumbnail|preview|original`、`DELETE /api/photos/{uuid}`。上傳 body 為檔案原始 bytes，檔名放在百分比編碼的 `X-File-Name`，授權使用 `Authorization: Bearer <配對憑證>`。AI 建模任務見上方。

技術參考：[FastAPI Request](https://fastapi.tiangolo.com/reference/request/)、[HEIF 支援](https://pillow-heif.readthedocs.io/en/stable/pillow-plugin.html)、[Windows 防火牆規則](https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallrule)。
