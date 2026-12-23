"""Generate local-only user documentation and separate pairing/update QR cards."""
from pathlib import Path
import html
import json
import secrets
import xml.etree.ElementTree as ET
import qrcode

ROOT = Path(__file__).resolve().parent
ENTRY = ROOT / '使用入口'
ENTRY.mkdir(exist_ok=True)
QR = ENTRY / 'QR碼圖片'
QR.mkdir(exist_ok=True)
config = json.loads((ROOT / 'data/network.json').read_text(encoding='utf-8-sig'))
token_path = ROOT / 'data/pairing-token.txt'
if not token_path.exists():
    # Same format as server.py; whichever runs first on a fresh install creates it.
    token_path.write_text(secrets.token_urlsafe(32), encoding='utf-8')
token = token_path.read_text(encoding='utf-8').strip()
manifest = ET.parse(ROOT / 'android/AndroidManifest.xml').getroot()
version = manifest.attrib['{http://schemas.android.com/apk/res/android}versionName']
style = '''body{font-family:"Segoe UI","Microsoft JhengHei",sans-serif;background:#f5f4ef;color:#203c35;max-width:1000px;margin:40px auto;padding:0 24px;line-height:1.8}h1{font-size:32px}h2{margin-top:32px}a{color:#246d50}section,.card{background:#fffef9;padding:24px;border-radius:16px;border:1px solid #dce1d4;margin:18px 0}img{max-width:240px;width:100%;display:block}code{overflow-wrap:anywhere}table{border-collapse:collapse;width:100%}td,th{padding:12px;text-align:left;border-bottom:1px solid #dce1d4}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:18px}.note{color:#65785e}'''

def page(path, title, body, back=True):
    nav = '<p><a href="../00_開始使用.html">← 返回使用入口</a></p>' if back else ''
    path.write_text(f'<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>{style}</style><body>{nav}<h1>{title}</h1>{body}</body></html>', encoding='utf-8')

pair_cards, update_cards = [], []
for i, address in enumerate(config['addresses']):
    base = f"http://{address['ip']}:{config['port']}"
    label = html.escape(address['label'] + ' · ' + address['ip'])
    pair_file, update_file = f'配對碼-{i+1}.png', f'更新碼-{i+1}.png'
    qrcode.make(base + '/#token=' + token).save(QR / pair_file)
    qrcode.make(base + '/static/android/install.html').save(QR / update_file)
    pair_cards.append(f'<section><h2>{label}</h2><img src="QR碼圖片/{pair_file}" alt="配對碼 {label}"><p>用 App 的「掃描電腦 QR Code」掃描。</p></section>')
    update_cards.append(f'<section><h2>{label}</h2><img src="QR碼圖片/{update_file}" alt="更新碼 {label}"><p>用手機內建相機掃描，進入下載頁。</p></section>')

page(ENTRY/'02_配對QR碼.html','配對 QR Code', '<p>用途：讓手機 App 記住這台電腦。請先啟動接收器，選擇手機所在網路的 QR Code。</p><p><strong>配對成功後通常不需要每次重掃。</strong>只有換電腦、IP 改變、清除 App 資料或重設配對憑證時，才需要重新配對。</p><div class="grid">'+''.join(pair_cards)+'</div><p class="note">配對碼包含存取憑證，請勿公開分享。圖片只保存在本機使用入口，沒有放進公開的 web 目錄。每次啟動接收器會重新產生。</p>')
page(ENTRY/'03_更新QR碼.html','安裝／更新 QR Code',f'<p>目前版本：<strong>{version}</strong>。請使用<strong>手機內建相機</strong>掃碼，App 內的掃碼按鈕目前只接受配對碼。</p><div class="grid">'+''.join(update_cards)+'</div><ol><li>下載 APK，完成後點開。</li><li>若 Android 提示，允許此次下載來源安裝應用程式。</li><li>選擇安裝／更新，直接覆蓋舊版，不需要先解除安裝。</li><li>開啟 App，原有配對設定通常會保留。</li></ol><p>如果手機連不到，確認同一 Wi-Fi，並重新執行「啟動照片接收器」更新網路位址。</p>')

guide = r'''# 隨拍傳使用教學

## 1. 每天怎麼使用
1. 電腦雙擊專案根目錄的「啟動照片接收器.lnk」。
2. 手機與電腦連同一個 Wi-Fi／可互通的區域網路。
3. 開啟手機「隨拍傳」。已配對且電腦 IP 沒變時，不用再次掃碼。
4. 按「拍一張照片」或選取照片／影片。照片上限 40 MiB，MP4／MOV 上限 1 GiB，可批次選取。
5. 保持 App 在前景，直到顯示「電腦已收到」。
6. 不用時，可在電腦雙擊「停止照片接收器.lnk」。

## 2. 上傳的照片在哪裡
實際照片在專案根目錄的「收到的照片」資料夾，按接收日期建立 YYYY-MM-DD 子資料夾。
完整位置：@@INBOX@@
使用入口內的「01_開啟收到的照片.lnk」可直接開啟。
檔案以接收時間和識別碼重新命名，避免同名覆蓋；原始名稱保留在接收紀錄。
收到的原檔不重新壓縮。手機在傳送前是否轉換格式，取決於相簿／拍照程式。
data/thumbs 是預覽縮圖，不是原始照片；data/photos.sqlite3 是接收紀錄，不是照片本體。

## 3. 配對碼與更新碼的差別
配對碼：開啟「02_配對QR碼.html」，使用 App 的「掃描電腦 QR Code」。用途是指定照片要傳到哪台電腦。
更新碼：開啟「03_更新QR碼.html」，使用手機內建相機掃碼。用途是下載 APK 並安裝更新。
兩者不能互換；App 的配對掃描器不會接受更新碼。
第一次使用、電腦 IP 改變、換電腦或清除 App 資料後才需要重新配對。

## Android 影片傳送（App 0.1.3 起）

選取手機上的 MP4 或 MOV 後，App 會將原檔存到電腦「收到的照片」日期資料夾，另存縮圖。點選接收紀錄中的影片可播放或刪除電腦上的副本。影片編碼須受手機支援才能播放。切換 App 或鎖屏時會由 Android 前景服務維持傳送，強制關閉 App 或連線中斷時須重試。

## AI 建模任務（App 0.1.4 起）
在 App 的「04 / 交給 AI 建模」選擇已傳送的照片（最多 6 張），寫下要畫什麼，按「送出任務」。
排隊（預設）：任務留在電腦，你在 Claude Code 說「處理手機任務」，Claude 透過 photo-inbox MCP 領取、看照片並在 Fusion 建模。
自動執行：先在電腦接收頁 http://127.0.0.1:8765/ 勾選「允許手機任務自動執行」，App 送出時再勾「立即自動執行」，電腦會在背景呼叫 Claude 操作 Fusion。此開關只能在電腦本機變更。
完成後 App 會顯示 AI 的回覆與 Fusion 截圖。Fusion 360 需要開著，且 FusionMCPBridge 增益集在執行。
自動執行一次只跑一個任務，單次花費受接收頁的預算上限限制，超過 30 分鐘會自動中止；自動執行時 AI 只能讀檔與操作 Fusion，不能執行其他指令或寫檔。
配對憑證能送出 AI 任務，請勿把配對 QR Code 給別人。任務資料與給 AI 看的照片副本在 data/tasks/。

## 手機預覽與刪除（App 0.1.2 起）
在 App 的「電腦已收到」清單點選照片，可開啟大圖預覽；上一頁／下一頁可查看較早的照片，每頁 12 張。
預覽圖最長邊為 1600 像素，原始照片不變；電腦接收器必須保持運作。
按「刪除電腦收到的這張照片」並確認，會從接收清單移除照片；不會刪除手機相簿的原檔。
移除的原檔、縮圖與中繼資料放在電腦 data/trash/照片識別碼/，此為程式自己的照片回收區，不是 Windows 資源回收筒。
目前尚無手機還原按鈕；誤刪時可以到此資料夾複製原檔救回，再重新上傳以建立接收紀錄。回收區不會自動清空。

## 4. 安裝與更新 App
手機掃更新碼 → 下載 APK → 點開 → 依 Android 提示允許此次來源安裝 → 安裝／更新。
不必先移除舊版；使用相同套件名稱、相同簽章金鑰且提高 versionCode 的新版可覆蓋更新。
安裝後可關閉該來源的「安裝未知應用程式」權限。
最低 Android 8.0。此為自行安裝的 APK，尚未上架 Google Play。
手機端不用安裝 Python，只有電腦端需要接收服務。

## 5. 常見問題
- 連不上：確認電腦接收器已啟動、電腦沒睡眠、兩台裝置在可互通的網路；避免訪客 Wi-Fi／裝置隔離。
- 電腦有兩個位址：選手機所在網路的 QR Code；Wi-Fi 與有線網路不一定互通。
- IP 改變：重新執行啟動捷徑，重新開啟 QR Code 頁，再配對。
- 防火牆阻擋：執行「允許手機連線.lnk」，依 Windows 管理員提示處理；已有連線正常時不用重做。
- 拍照／掃碼不能用：確認相機權限；可先用貼上配對連結與相簿選圖。
- 上傳失敗：確認網路後按重試；本版不支援關閉 App 後的背景續傳。
- 更新安裝失敗：確認 APK 完整、Android 版本符合，以及沿用同一把簽章金鑰。不要直接移除舊 App，以免丟失設定。

## 6. 備份與專案目錄
日常操作請使用根目錄「00_開始使用.html」與「使用入口」資料夾。
- 收到的照片/：照片原檔，務必備份。
- data/：接收紀錄、配對憑證、縮圖及執行日誌；與照片一起備份可保留紀錄。
- android/signing/：APK 簽章金鑰及密碼，務必保密備份；遺失後無法沿用原簽章更新。
- web/android/：可下載的 APK、安裝頁及公開更新碼。
- 使用入口/：本機教學與 QR 圖片；其中配對碼含憑證，請勿公開。
- android/src/、web/、server.py：App、網頁與後端程式碼。
- .venv/、android/.tools/、android/build/：執行環境／編譯工具／產物，平常不用操作。
請勿任意移動程式或照片資料夾；啟動捷徑與接收紀錄使用目前路徑。

## 7. 網路與隱私
照片透過區域網路 HTTP 傳到電腦，不經雲端；請在信任的網路內使用。
QR 圖片是當下網路位址的快照，改換網路後應重新啟動接收器取得最新 QR。
配對憑證與簽章金鑰不要隨專案公開分享。
'''.replace('@@INBOX@@', str(ROOT / '收到的照片'))
(ENTRY/'使用教學.md').write_text(guide,encoding='utf-8')
paragraphs=[]
for line in guide.splitlines():
    if line.startswith('# '): continue
    if line.startswith('## '): paragraphs.append('<h2>'+html.escape(line[3:])+'</h2>')
    elif line: paragraphs.append('<p>'+html.escape(line)+'</p>')
page(ENTRY/'04_使用教學.html','隨拍傳使用教學',''.join(paragraphs))
page(ROOT/'00_開始使用.html','隨拍傳｜使用入口',f'''<p>目前 Android 版本：<strong>{version}</strong>。日常只需要以下四個入口。</p><section><table><tr><th>我要做什麼</th><th>開啟位置</th></tr><tr><td>找手機上傳的照片</td><td><a href="收到的照片/">收到的照片／依日期分類</a></td></tr><tr><td>手機與電腦配對</td><td><a href="使用入口/02_配對QR碼.html">查看配對 QR Code</a></td></tr><tr><td>安裝／更新 Android App</td><td><a href="使用入口/03_更新QR碼.html">查看更新 QR Code</a></td></tr><tr><td>操作方法與問題排除</td><td><a href="使用入口/04_使用教學.html">閱讀使用教學</a></td></tr></table></section><h2>第一次使用</h2><p>先雙擊根目錄「啟動照片接收器.lnk」，再讓手機掃更新碼安裝 App，最後在 App 掃配對碼。</p><h2>已經配對過</h2><p>開啟電腦接收器和手機 App 即可，通常不需要每次重新掃碼。</p><p><a href="http://127.0.0.1:8765/">開啟正在執行的接收頁面</a></p><p class="note">原始照片完整位置：<code>{html.escape(str(ROOT/'收到的照片'))}</code><br>其他程式資料夾保留原位，不影響既有上傳與更新。</p>''',False)
print('User entry pages, documentation and QR codes refreshed.')
