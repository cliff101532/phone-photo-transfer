"""Build a clean zip to give the tool to someone else.

Whitelist only: never includes the APK signing key, pairing token, received photos,
receive history, .venv, build tools or this computer's IP addresses.
Usage: .venv\\Scripts\\python.exe make_share_package.py
"""
from pathlib import Path
import json
import re
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parent
manifest = ET.parse(ROOT / 'android/AndroidManifest.xml').getroot()
VERSION = manifest.attrib['{http://schemas.android.com/apk/res/android}versionName']
APK = f'web/android/suipaichuan-{VERSION}.apk'
FOLDER = 'phone-photo-transfer'

FILES = [
    '安裝.cmd', 'setup.ps1', 'start.ps1', 'stop.ps1', 'allow-lan.ps1', 'elevate-firewall.ps1',
    'server.py', 'agent_runner.py', 'photo_inbox_mcp.py', 'organize.py', 'requirements.txt', 'README.md', '.gitignore', 'make_share_package.py',
    'web/index.html', 'web/app.js', 'web/style.css',
    'web/android/install.html', APK, APK + '.sha256',
    'tests/test_transfer.py', 'tests/test_tasks.py', 'tests/test_mcp.py', 'tests/fixtures/transfer-test.jpg',
    'android/AndroidManifest.xml', 'android/README.md', 'android/ZXING-LICENSE.txt',
    'android/bootstrap.py', 'android/build.py', 'android/publish_update.py', 'android/.gitignore',
]
FOLDERS = ['android/src', 'android/res', 'android/tests']


def secrets():
    """Byte strings that must never appear in the package."""
    found = {}
    for label, path in [('配對憑證', ROOT / 'data/pairing-token.txt'),
                        ('簽章密碼', ROOT / 'android/signing/password.txt')]:
        if path.exists():
            found[label] = path.read_text(encoding='utf-8').strip().encode()
    network = ROOT / 'data/network.json'
    if network.exists():
        for address in json.loads(network.read_text(encoding='utf-8-sig')).get('addresses', []):
            found['本機 IP ' + address['ip']] = address['ip'].encode()
    found['本機路徑'] = str(ROOT).encode()
    return found


def content(relative: str) -> bytes:
    data = (ROOT / relative).read_bytes()
    if relative == 'web/android/install.html':
        # The update-QR block holds this computer's IPs; start.ps1 regenerates it on the new computer.
        data = re.sub(rb'<!-- UPDATE_QR_START -->.*?<!-- UPDATE_QR_END -->', b'', data, flags=re.S)
    return data


def main():
    files = list(FILES)
    for folder in FOLDERS:
        files += sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / folder).rglob('*') if p.is_file())
    missing = [f for f in files if not (ROOT / f).is_file()]
    if missing:
        raise SystemExit('缺少檔案：' + ', '.join(missing))

    forbidden = secrets()
    # Test fixtures intentionally use sample LAN addresses; they are not this computer's data.
    exempt = {'android/tests/PairingTest.java'}
    for relative in files:
        if relative.endswith(('.jks', '.keystore')) or relative.startswith(('data/', 'android/signing/')):
            raise SystemExit('拒絕打包敏感檔案：' + relative)
        data = content(relative)
        for label, value in forbidden.items():
            if value and value in data and not (label.startswith('本機 IP') and relative in exempt):
                raise SystemExit(f'{relative} 含有{label}，停止打包。')

    out = ROOT / 'dist' / f'隨拍傳-分享包-{VERSION}.zip'
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        for relative in files:
            archive.writestr(f'{FOLDER}/{relative}', content(relative))
        for empty in ('收到的照片/', 'data/'):
            archive.writestr(f'{FOLDER}/{empty}', b'')
    print(json.dumps({'zip': str(out), 'files': len(files), 'bytes': out.stat().st_size}, ensure_ascii=False))


if __name__ == '__main__':
    main()
