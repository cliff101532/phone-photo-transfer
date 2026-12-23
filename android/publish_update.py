"""Refresh download QR codes from the receiver's current LAN addresses."""
from pathlib import Path
import json
import html
import re
import qrcode
import xml.etree.ElementTree as ET

root = Path(__file__).resolve().parent.parent
config = json.loads((root / 'data/network.json').read_text(encoding='utf-8-sig'))
out = root / 'web/android'
cards = []
for i, address in enumerate(config['addresses']):
    url = f"http://{address['ip']}:{config['port']}/static/android/install.html"
    filename = f'update-qr-{i}.png'
    qrcode.make(url).save(out / filename)
    label = html.escape(address['label'] + ' · ' + address['ip'])
    cards.append(f'<div class="qr-wrap"><img src="/static/android/{filename}" alt="更新下載 QR Code {label}" width="230" height="230"><p>{label}</p></div>')
section = '<!-- UPDATE_QR_START --><section class="card"><h2>用手機相機掃碼更新</h2><p>請使用手機內建相機或掃碼工具；App 內的掃碼目前只用於配對。選擇與手機相同的網路，下載新版後直接覆蓋安裝，不必移除舊版。</p>' + ''.join(cards) + '</section><!-- UPDATE_QR_END -->'
page = out / 'install.html'
text = page.read_text(encoding='utf-8')
version = ET.parse(root / 'android/AndroidManifest.xml').getroot().attrib['{http://schemas.android.com/apk/res/android}versionName']
text = re.sub(r'suipaichuan-\d+\.\d+\.\d+', 'suipaichuan-' + version, text)
text = re.sub(r'隨拍傳 \d+\.\d+\.\d+', '隨拍傳 ' + version, text)
if '<!-- UPDATE_QR_START -->' in text:
    text = re.sub(r'<!-- UPDATE_QR_START -->.*?<!-- UPDATE_QR_END -->', section, text, flags=re.S)
else:
    text = text.replace('</main>', section + '</main>')
page.write_text(text, encoding='utf-8')
print('Update QR codes refreshed.')
