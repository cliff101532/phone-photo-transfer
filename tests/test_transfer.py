import hashlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid

TEMP = tempfile.TemporaryDirectory()
os.environ['PHOTO_INBOX_DATA'] = str(Path(TEMP.name) / 'data')
os.environ['PHOTO_INBOX_DIR'] = str(Path(TEMP.name) / 'photos')
import server
from fastapi.testclient import TestClient
from PIL import Image


class TransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(server.app, base_url='http://127.0.0.1:8765', client=('127.0.0.1', 49152))
        cls.headers = {'Authorization': 'Bearer ' + server.TOKEN, 'X-File-Name': '%E6%94%B6%E7%B4%8D%E7%9B%92.jpg'}
        cls.payload = io.BytesIO()
        Image.new('RGB', (80, 60), '#46735b').save(cls.payload, 'JPEG')

    def test_upload_original_and_retry(self):
        data = self.payload.getvalue()
        task = str(uuid.uuid4())
        url = '/api/uploads/' + task
        r = self.client.put(url, content=data, headers=self.headers)
        self.assertEqual(r.status_code, 200, r.text)
        row = r.json()
        self.assertEqual(row['name'], '收納盒.jpg')
        self.assertEqual(row['sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual((server.INBOX / row['path']).read_bytes(), data)
        retry = self.client.put(url, content=data, headers=self.headers)
        self.assertEqual(retry.json()['path'], row['path'])
        thumb = self.client.get(f'/api/photos/{task}/thumbnail', headers=self.headers)
        self.assertEqual(thumb.status_code, 200)
        self.assertEqual(thumb.headers['content-type'], 'image/jpeg')
        original = self.client.get(f'/api/photos/{task}/original', headers=self.headers)
        self.assertEqual(original.content, data)

    def test_video_original_thumbnail_range_and_recovery(self):
        for suffix, mime in (("mp4", "video/mp4"), ("mov", "video/quicktime")):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as folder:
                fixture = Path(folder) / ("sample." + suffix)
                subprocess.run(
                    [server.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
                     "-f", "lavfi", "-i", "color=c=green:s=96x64:d=1",
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", str(fixture)],
                    check=True, timeout=20,
                )
                raw = fixture.read_bytes()
                identifier = str(uuid.uuid4())
                headers = {**self.headers, "X-File-Name": fixture.name}
                upload = self.client.put(f"/api/uploads/{identifier}", content=raw, headers=headers)
                self.assertEqual(upload.status_code, 200, upload.text)
                row = upload.json()
                self.assertEqual(row["media_type"], mime)
                self.assertEqual(row["sha256"], hashlib.sha256(raw).hexdigest())
                self.assertEqual((server.INBOX / row["path"]).read_bytes(), raw)
                base = f"/api/photos/{identifier}"
                self.assertEqual(self.client.get(base + "/preview").status_code, 401)
                response = self.client.get(base + "/preview",
                                           headers={**headers, "Range": "bytes=32-95"})
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.headers["content-type"], mime)
                self.assertEqual(response.content, raw[32:96])
                thumbnail = self.client.get(base + "/thumbnail", headers=headers)
                with Image.open(io.BytesIO(thumbnail.content)) as frame:
                    self.assertEqual(frame.format, "JPEG")
                self.assertEqual(self.client.delete(base, headers=headers).status_code, 200)
                self.assertEqual(self.client.get(base + "/preview", headers=headers).status_code, 404)
                recovered = server.DATA / "trash" / identifier / Path(row["path"]).name
                self.assertEqual(recovered.read_bytes(), raw)

        bad = self.client.put(f"/api/uploads/{uuid.uuid4()}", content=self.payload.getvalue(),
                              headers={**self.headers, "X-File-Name": "fake.mp4"})
        self.assertEqual(bad.status_code, 415)

    def test_auth_and_no_lan_token_disclosure(self):
        self.assertEqual(self.client.get('/api/photos').status_code, 401)
        self.assertEqual(self.client.put('/api/uploads/' + str(uuid.uuid4()), content=b'x').status_code, 401)
        lan = TestClient(server.app, base_url='http://192.168.1.10:8765', client=('192.168.1.22', 50000))
        self.assertEqual(lan.get('/api/pairing').status_code, 403)
        self.assertEqual(lan.get('/api/qr/0').status_code, 403)
        self.assertEqual(self.client.get('/api/pairing', headers={'Host': 'attacker.example'}).status_code, 403)
        self.assertEqual(lan.get('/api/photos', headers=self.headers).status_code, 200)

    def test_bad_file_and_size_leave_no_partial_file(self):
        task = str(uuid.uuid4())
        r = self.client.put('/api/uploads/' + task, content=b'not an image', headers=self.headers)
        self.assertEqual(r.status_code, 415)
        self.assertFalse((server.DATA / 'tmp' / (task + '.part')).exists())
        limit = server.MAX_BYTES
        try:
            server.MAX_BYTES = 8
            r = self.client.put('/api/uploads/' + str(uuid.uuid4()), content=b'123456789', headers=self.headers)
            self.assertEqual(r.status_code, 413)
            def chunks():
                yield b'12345'
                yield b'67890'
            r = self.client.put('/api/uploads/' + str(uuid.uuid4()), content=chunks(), headers=self.headers)
            self.assertEqual(r.status_code, 413)
        finally:
            server.MAX_BYTES = limit

    def test_heic_and_untrusted_filename(self):
        data = io.BytesIO()
        Image.new('RGB', (32, 24), '#348244').save(data, 'HEIF')
        headers = dict(self.headers, **{'X-File-Name': '..%2F..%2Fphoto.heic'})
        r = self.client.put('/api/uploads/' + str(uuid.uuid4()), content=data.getvalue(), headers=headers)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['name'], 'photo.heic')
        self.assertTrue((server.INBOX / r.json()['path']).resolve().is_relative_to(server.INBOX))

    def test_pairing_and_qr(self):
        (server.DATA / 'network.json').write_text('{"port":8765,"addresses":[{"label":"Wi-Fi","ip":"192.168.1.10"}]}')
        r = self.client.get('/api/pairing')
        self.assertEqual(r.status_code, 200)
        self.assertIn('#token=', r.json()['connections'][0]['url'])
        self.assertEqual(self.client.get('/api/qr/0').headers['content-type'], 'image/png')
        self.assertEqual(self.client.get('/api/qr/-1').status_code, 404)

    def test_preview_delete_and_retry_cannot_resurrect(self):
        photo_id=str(uuid.uuid4())
        data=self.payload.getvalue()
        row=self.client.put('/api/uploads/'+photo_id, content=data, headers=self.headers).json()
        preview='/api/photos/'+photo_id+'/preview'
        delete='/api/photos/'+photo_id
        self.assertEqual(self.client.get(preview).status_code,401)
        self.assertEqual(self.client.delete(delete).status_code,401)
        self.assertTrue((server.INBOX/row['path']).exists())
        result=self.client.get(preview,headers=self.headers)
        self.assertEqual(result.status_code,200)
        with Image.open(io.BytesIO(result.content)) as im:
            self.assertEqual(im.size,(80,60))
        self.assertEqual(self.client.delete(delete,headers=self.headers).status_code,200)
        self.assertFalse((server.INBOX/row['path']).exists())
        saved=server.DATA/'trash'/photo_id/Path(row['path']).name
        self.assertEqual(saved.read_bytes(),data)
        self.assertTrue((saved.parent/'metadata.json').exists())
        for suffix in ('preview','thumbnail','original'):
            self.assertEqual(self.client.get(delete+'/'+suffix,headers=self.headers).status_code,404)
        self.assertEqual(self.client.delete(delete,headers=self.headers).status_code,200)
        self.assertEqual(self.client.put('/api/uploads/'+photo_id, content=data,headers=self.headers).status_code,410)
        listed=self.client.get('/api/photos',headers=self.headers).json()['items']
        self.assertNotIn(photo_id,[item['id'] for item in listed])
        self.assertEqual(self.client.get('/api/photos?offset=-1',headers=self.headers).status_code,422)

    def test_delete_rolls_back_moves_on_database_failure(self):
        from unittest.mock import patch
        photo_id=str(uuid.uuid4())
        row=self.client.put('/api/uploads/'+photo_id, content=self.payload.getvalue(), headers=self.headers).json()
        with patch.object(server,'connect',side_effect=RuntimeError('database unavailable')):
            with self.assertRaises(RuntimeError):
                server.recycle_photo(row)
        self.assertTrue((server.INBOX/row['path']).exists())
        self.assertTrue((server.DATA/'thumbs'/(photo_id+'.jpg')).exists())
        self.assertEqual(server.lookup(photo_id)['deleted'],0)


if __name__ == '__main__':
    unittest.main()
