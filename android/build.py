from pathlib import Path
import hashlib
import json
import os
import secrets
import subprocess
import zipfile
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parent
paths=json.loads((ROOT/'.tools/paths.json').read_text())
JDK=Path(paths['jdk'])/'bin'
SDK=Path(paths['build-tools'])
ANDROID=Path(paths['platform'])/'android.jar'
ZXING=Path(paths['zxing'])
BUILD=ROOT/'build'
VERSION=ET.parse(ROOT/'AndroidManifest.xml').getroot().attrib['{http://schemas.android.com/apk/res/android}versionName']
for folder in [BUILD,BUILD/'generated',BUILD/'classes',BUILD/'dex',BUILD/'tests',ROOT/'signing']:
    folder.mkdir(exist_ok=True)
env=dict(os.environ,JAVA_HOME=str(JDK.parent))

def run(*args):
    subprocess.run([str(arg) for arg in args],cwd=ROOT,env=env,check=True)

# Validate pairing constraints independently of Android runtime.
run(JDK/'javac.exe','-encoding','UTF-8','-d',BUILD/'tests',ROOT/'src/tw/local/photoinbox/Pairing.java',ROOT/'tests/PairingTest.java')
run(JDK/'java.exe','-cp',BUILD/'tests','tw.local.photoinbox.PairingTest')
run(SDK/'aapt2.exe','compile','--dir',ROOT/'res','-o',BUILD/'resources.zip')
run(SDK/'aapt2.exe','link','-o',BUILD/'unsigned.apk','--manifest',ROOT/'AndroidManifest.xml','-I',ANDROID,'--java',BUILD/'generated',BUILD/'resources.zip')
sources=sorted((ROOT/'src').rglob('*.java'))+sorted((BUILD/'generated').rglob('*.java'))
run(JDK/'javac.exe','-encoding','UTF-8','--release','8','-classpath',str(ANDROID)+os.pathsep+str(ZXING),'-d',BUILD/'classes',*sources)
run(JDK/'jar.exe','cf',BUILD/'classes.jar','-C',BUILD/'classes','.')
run(JDK/'java.exe','-Xmx512m','-cp',SDK/'lib/d8.jar','com.android.tools.r8.D8','--release','--min-api','26','--lib',ANDROID,'--output',BUILD/'dex',BUILD/'classes.jar',ZXING)
with zipfile.ZipFile(BUILD/'unsigned.apk','a',compression=zipfile.ZIP_DEFLATED) as apk:
    for dex in (BUILD/'dex').glob('*.dex'):
        apk.write(dex,dex.name)
    apk.write(ROOT/'ZXING-LICENSE.txt','assets/ZXING-LICENSE.txt')
run(SDK/'zipalign.exe','-f','4',BUILD/'unsigned.apk',BUILD/'aligned.apk')
password_file=ROOT/'signing/password.txt'
keystore=ROOT/'signing/photoinbox.jks'
if not password_file.exists():
    password_file.write_text(secrets.token_urlsafe(32),encoding='utf-8')
env['PHOTO_INBOX_SIGNING_PASSWORD']=password_file.read_text().strip()
if not keystore.exists():
    run(JDK/'keytool.exe','-genkeypair','-keystore',keystore,'-alias','photoinbox','-keyalg','RSA','-keysize','2048','-validity','10000','-storepass:env','PHOTO_INBOX_SIGNING_PASSWORD','-keypass:env','PHOTO_INBOX_SIGNING_PASSWORD','-dname','CN=Photo Inbox Local, O=Personal Development, C=TW')
output=ROOT.parent/'web/android'
output.mkdir(exist_ok=True)
apk=output/f'suipaichuan-{VERSION}.apk'
run(JDK/'java.exe','-jar',SDK/'lib/apksigner.jar','sign','--ks',keystore,'--ks-key-alias','photoinbox','--ks-pass','env:PHOTO_INBOX_SIGNING_PASSWORD','--key-pass','env:PHOTO_INBOX_SIGNING_PASSWORD','--out',apk,BUILD/'aligned.apk')
run(JDK/'java.exe','-jar',SDK/'lib/apksigner.jar','verify','--verbose',apk)
run(SDK/'aapt2.exe','dump','badging',apk)
digest=hashlib.sha256(apk.read_bytes()).hexdigest()
(output/f'suipaichuan-{VERSION}.apk.sha256').write_text(digest+'  '+apk.name+'\n')
print(json.dumps({'apk':str(apk),'bytes':apk.stat().st_size,'sha256':digest}))
