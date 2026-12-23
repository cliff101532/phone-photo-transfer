"""Download a small, pinned command-line Android build environment."""
from pathlib import Path
import hashlib
import json
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parent
TOOLS = ROOT / '.tools'
TOOLS.mkdir(exist_ok=True)

def fetch(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'PhotoInboxBuild/1.0'})
    return urllib.request.urlopen(request, timeout=90)

def download(url, target, digest, algorithm='sha256'):
    if target.exists() and hashlib.new(algorithm, target.read_bytes()).hexdigest() == digest:
        return
    print('Downloading ' + target.name, flush=True)
    temp = target.with_suffix(target.suffix + '.part')
    with fetch(url) as source, temp.open('wb') as out:
        while chunk := source.read(1024 * 1024):
            out.write(chunk)
    if hashlib.new(algorithm, temp.read_bytes()).hexdigest() != digest:
        raise RuntimeError('Checksum mismatch: ' + target.name)
    temp.replace(target)

def unpack(archive, directory):
    directory.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            if not (directory / item.filename).resolve().is_relative_to(directory.resolve()):
                raise ValueError('Unsafe archive path')
        z.extractall(directory)

metadata = json.load(fetch('https://api.adoptium.net/v3/assets/latest/17/hotspot?architecture=x64&image_type=jdk&os=windows&vendor=eclipse'))[0]
package = metadata['binary']['package']
jdk_zip = TOOLS / package['name']
download(package['link'], jdk_zip, package['checksum'])
jdk_dir = TOOLS / 'jdk'
if not jdk_dir.exists():
    unpack(jdk_zip, jdk_dir)
jdk = next(jdk_dir.glob('*/bin/javac.exe')).parent.parent

repo = ET.fromstring(fetch('https://dl.google.com/android/repository/repository2-1.xml').read())
for elem in repo.iter():
    elem.tag = elem.tag.rsplit('}', 1)[-1]
locations = {}
for package_id, label in [('platforms;android-35', 'platform'), ('build-tools;35.0.0', 'build-tools')]:
    pkg = next(p for p in repo.findall('remotePackage') if p.get('path') == package_id)
    arch = next(a for a in pkg.findall('./archives/archive') if a.findtext('host-os') in (None, 'windows'))
    complete = arch.find('complete')
    url = complete.findtext('url')
    archive = TOOLS / url.rsplit('/', 1)[-1]
    checksum = complete.find('checksum')
    download('https://dl.google.com/android/repository/' + url, archive, checksum.text.strip(), checksum.get('type', 'sha1'))
    destination = TOOLS / label
    if not destination.exists():
        unpack(archive, destination)
    marker = 'android.jar' if label == 'platform' else 'aapt2.exe'
    locations[label] = str(next(destination.rglob(marker)).parent)
    license_ref = pkg.find('uses-license').get('ref')
    license_text = next(l for l in repo.findall('license') if l.get('id') == license_ref).text
    (TOOLS / 'ANDROID-SDK-LICENSE.txt').write_text(license_text, encoding='utf-8')

jar_url = 'https://repo1.maven.org/maven2/com/google/zxing/core/3.5.3/core-3.5.3.jar'
zxing = TOOLS / 'zxing-core-3.5.3.jar'
checksum = fetch(jar_url + '.sha1').read().decode().strip().split()[0]
download(jar_url, zxing, checksum, 'sha1')
license_url = 'https://raw.githubusercontent.com/zxing/zxing/zxing-3.5.3/LICENSE'
license_file = ROOT / 'ZXING-LICENSE.txt'
if not license_file.exists():
    license_file.write_bytes(fetch(license_url).read())
locations.update(jdk=str(jdk), zxing=str(zxing))
(TOOLS / 'paths.json').write_text(json.dumps(locations, indent=2), encoding='utf-8')
print('Build tools ready.', flush=True)
