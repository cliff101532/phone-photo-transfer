import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid

TEMP = tempfile.TemporaryDirectory()
os.environ.setdefault('PHOTO_INBOX_DATA', str(Path(TEMP.name) / 'data'))
os.environ.setdefault('PHOTO_INBOX_DIR', str(Path(TEMP.name) / 'photos'))
FAKE_AGENT = Path(TEMP.name) / 'fake_claude.py'
FAKE_AGENT.write_text('''
import json, os, pathlib, sys, time
prompt = sys.stdin.buffer.read().decode("utf-8")
pathlib.Path("agent-call.json").write_text(json.dumps(
    {"args": sys.argv[1:], "prompt": prompt, "files": sorted(os.listdir("."))}, ensure_ascii=False), encoding="utf-8")
mode = os.environ.get("FAKE_AGENT_MODE", "ok")
if mode == "sleep":
    time.sleep(60)
if mode == "garbage":
    print("not json")
    sys.exit(1)
print(json.dumps({"type": "result", "subtype": "success" if mode == "ok" else "error_max_budget_usd",
                  "is_error": mode != "ok", "result": "已建立盒子 80x60x40" if mode == "ok" else "",
                  "session_id": "session-1", "total_cost_usd": 0.12}))
''', encoding='utf-8')
os.environ['PHOTO_INBOX_AGENT_CMD'] = json.dumps([sys.executable, str(FAKE_AGENT)])

import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402


def fake_screenshot(dest, *args, **kwargs):
    Image.new('RGB', (40, 30), '#888').save(dest, 'PNG')
    return None


class TaskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(server.app, base_url='http://127.0.0.1:8765', client=('127.0.0.1', 49152))
        cls.lan = TestClient(server.app, base_url='http://192.168.1.10:8765', client=('192.168.1.22', 50000))
        cls.auth = {'Authorization': 'Bearer ' + server.TOKEN}

    def setUp(self):
        os.environ.pop('FAKE_AGENT_MODE', None)
        with server.connect() as db:
            db.execute('DELETE FROM tasks')
        server.SETTINGS_PATH.unlink(missing_ok=True)

    def upload(self, size=(2400, 1200), fmt='JPEG', name='part.jpg'):
        data = io.BytesIO()
        Image.new('RGB', size, '#46735b').save(data, fmt)
        photo_id = str(uuid.uuid4())
        r = self.client.put('/api/uploads/' + photo_id, content=data.getvalue(),
                            headers={**self.auth, 'X-File-Name': name})
        self.assertEqual(r.status_code, 200, r.text)
        return photo_id

    def create(self, photo_ids, auto=False, **extra):
        body = {'prompt': '照片是一個盒子，畫 80×60×40 mm', 'photo_ids': photo_ids, 'auto': auto, **extra}
        return self.client.post('/api/tasks', json=body, headers=self.auth)

    def enable_auto(self):
        r = self.client.put('/api/agent-settings', json={'auto_enabled': True, 'budget_usd': 2})
        self.assertEqual(r.status_code, 200, r.text)

    def test_create_prepares_agent_jpegs_and_queues(self):
        ids = [self.upload(), self.upload(fmt='HEIF', name='side.heic')]
        r = self.create(ids)
        self.assertEqual(r.status_code, 200, r.text)
        task = r.json()
        self.assertEqual((task['status'], task['mode'], task['photo_names']), ('queued', 'queue', ['part.jpg', 'side.heic']))
        for path in task['photo_files']:
            with Image.open(path) as im:
                self.assertEqual(im.format, 'JPEG')
                self.assertLessEqual(max(im.size), 1600)
        phone = self.lan.get('/api/tasks/' + task['id'], headers=self.auth).json()
        self.assertNotIn('photo_files', phone)
        again = self.create(ids, id=task['id'])
        self.assertEqual(again.json()['created'], task['created'])

    def test_validation_and_auth(self):
        photo = self.upload()
        self.assertEqual(self.client.post('/api/tasks', json={'prompt': 'x', 'photo_ids': [photo]}).status_code, 401)
        self.assertEqual(self.create([str(uuid.uuid4())]).status_code, 404)
        self.assertEqual(self.create([photo] * 7).status_code, 422)
        self.assertEqual(self.client.post('/api/tasks', json={'prompt': '   ', 'photo_ids': [photo]},
                                          headers=self.auth).status_code, 400)
        with server.connect() as db:
            db.execute("UPDATE photos SET media_type='video/mp4' WHERE id=?", (photo,))
        self.assertEqual(self.create([photo]).status_code, 400)
        self.assertEqual(self.client.get('/api/tasks?status=bogus', headers=self.auth).status_code, 400)

    def test_auto_requires_local_opt_in(self):
        photo = self.upload()
        task = self.create([photo], auto=True).json()
        self.assertEqual(task['mode'], 'queue')
        self.assertTrue(task['auto_disabled'])
        self.assertEqual(self.lan.put('/api/agent-settings', json={'auto_enabled': True}).status_code, 403)
        self.assertEqual(self.lan.get('/api/agent-settings').status_code, 403)
        with patch.object(server.agent_runner, 'fusion_status', return_value={'reachable': False}):
            settings = self.client.get('/api/agent-settings').json()
        self.assertFalse(settings['auto_enabled'])
        self.assertTrue(settings['claude_found'])
        self.enable_auto()
        self.assertEqual(self.create([photo], auto=True).json()['mode'], 'auto')

    def test_claim_complete_and_screenshot(self):
        photo = self.upload()
        first, second = self.create([photo]).json(), self.create([photo]).json()
        claimed = self.client.post(f"/api/tasks/{first['id']}/claim", headers=self.auth)
        self.assertEqual(claimed.json()['status'], 'running')
        self.assertEqual(self.client.post(f"/api/tasks/{second['id']}/claim", headers=self.auth).status_code, 409)
        with patch.object(server.agent_runner, 'fusion_screenshot', side_effect=fake_screenshot):
            done = self.client.post(f"/api/tasks/{first['id']}/complete", json={'reply': '完成'}, headers=self.auth)
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual((done.json()['status'], done.json()['has_screenshot']), ('done', True))
        shot = self.client.get(f"/api/tasks/{first['id']}/screenshot", headers=self.auth)
        self.assertEqual(shot.headers['content-type'], 'image/png')
        self.assertEqual(self.client.post(f"/api/tasks/{first['id']}/complete", json={'reply': 'x'},
                                          headers=self.auth).status_code, 409)
        self.assertEqual(self.client.post(f"/api/tasks/{second['id']}/claim", headers=self.auth).status_code, 200)
        listed = self.client.get('/api/tasks', headers=self.auth).json()
        self.assertEqual((listed['count'], listed['active']), (2, 1))

    def run_auto(self):
        claimed = server.claim_next_auto_task()
        self.assertIsNotNone(claimed)
        server.execute_auto_task(*claimed)
        return claimed[0]['id']

    def test_auto_run_success(self):
        self.enable_auto()
        task = self.create([self.upload()], auto=True).json()
        with patch.object(server.agent_runner, 'fusion_screenshot', side_effect=fake_screenshot):
            self.run_auto()
        result = self.client.get('/api/tasks/' + task['id'], headers=self.auth).json()
        self.assertEqual((result['status'], result['reply'], result['cost_usd']), ('done', '已建立盒子 80x60x40', 0.12))
        self.assertTrue(result['has_screenshot'])
        call = json.loads((server.TASKS / task['id'] / 'agent-call.json').read_text(encoding='utf-8'))
        args = call['args']
        self.assertEqual(args[args.index('--agent') + 1], 'fusion-3d-modeling')
        self.assertEqual(args[args.index('--permission-mode') + 1], 'dontAsk')
        allowed = args[args.index('--allowedTools') + 1:args.index('--disallowedTools')]
        self.assertNotIn('Bash', allowed)
        self.assertIn('照片是一個盒子', call['prompt'])
        self.assertIn('photo-1.jpg', call['files'])
        self.assertIsNone(server.claim_next_auto_task())

    def test_auto_run_failures(self):
        self.enable_auto()
        for mode, expected in (('error', 'error_max_budget_usd'), ('garbage', 'Claude 沒有回傳結果')):
            with self.subTest(mode=mode):
                os.environ['FAKE_AGENT_MODE'] = mode
                task = self.create([self.upload()], auto=True).json()
                self.run_auto()
                result = self.client.get('/api/tasks/' + task['id'], headers=self.auth).json()
                self.assertEqual(result['status'], 'failed')
                self.assertIn(expected, result['error'])

    def test_cancel_running_auto_task(self):
        self.enable_auto()
        os.environ['FAKE_AGENT_MODE'] = 'sleep'
        task = self.create([self.upload()], auto=True).json()
        worker = threading.Thread(target=self.run_auto)
        worker.start()
        deadline = time.time() + 20
        while not server.agent_runner.is_running(task['id']) and time.time() < deadline:
            time.sleep(0.05)
        cancelled = self.client.post(f"/api/tasks/{task['id']}/cancel", headers=self.auth)
        self.assertEqual(cancelled.json()['status'], 'cancelled')
        worker.join(30)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.client.get('/api/tasks/' + task['id'], headers=self.auth).json()['status'], 'cancelled')
        self.assertEqual(self.client.post(f"/api/tasks/{task['id']}/cancel", headers=self.auth).status_code, 409)

    def test_restart_marks_running_auto_tasks_failed(self):
        self.enable_auto()
        task = self.create([self.upload()], auto=True).json()
        self.assertTrue(server.start_task(task['id']))
        server.recover_interrupted_tasks()
        result = self.client.get('/api/tasks/' + task['id'], headers=self.auth).json()
        self.assertEqual(result['status'], 'failed')
        self.assertIn('重新啟動', result['error'])

    # ── 0.1.5: text-only tasks and follow-ups (補充) ──
    def finish(self, task_id, reply):
        self.assertTrue(server.start_task(task_id))
        server.finish_task(task_id, 'done', reply=reply)

    def test_text_only_task(self):
        r = self.create([])
        self.assertEqual(r.status_code, 200, r.text)
        task = r.json()
        self.assertEqual((task['photo_names'], task['photo_files'], task['inherited_photos']), ([], [], False))
        self.assertTrue(Path(task['work_dir']).is_dir())
        bare = self.client.post('/api/tasks', json={'prompt': '畫一個 Ø20 圓柱'}, headers=self.auth)
        self.assertEqual(bare.status_code, 200, bare.text)
        self.assertIn('沒有附照片', server.agent_runner.build_prompt('畫一個 Ø20 圓柱', []))

    def test_follow_up_inherits_photos_and_history(self):
        first = self.create([self.upload(), self.upload(name='side.jpg')]).json()
        self.finish(first['id'], '已建立盒子')
        r = self.create([], parent_id=first['id'], prompt='厚度改 28 mm')
        self.assertEqual(r.status_code, 200, r.text)
        follow = r.json()
        self.assertEqual((follow['parent_id'], follow['inherited_photos'], follow['photo_names']),
                         (first['id'], True, ['part.jpg', 'side.jpg']))
        for path in follow['photo_files']:
            self.assertTrue(Path(path).is_file())
            self.assertEqual(Path(path).parent, Path(follow['work_dir']))
        shown = self.client.get('/api/tasks/' + follow['id'], headers=self.auth).json()
        self.assertEqual([(h['id'], h['prompt'], h['reply']) for h in shown['history']],
                         [(first['id'], '照片是一個盒子，畫 80×60×40 mm', '已建立盒子')])
        phone = self.lan.get('/api/tasks/' + follow['id'], headers=self.auth).json()
        self.assertNotIn('history', phone)
        self.assertEqual((phone['parent_id'], phone['inherited_photos']), (first['id'], True))
        fresh = self.create([self.upload(name='top.jpg')], parent_id=follow['id']).json()
        self.assertEqual((fresh['inherited_photos'], fresh['photo_names']), (False, ['top.jpg']))
        history = self.client.get('/api/tasks/' + fresh['id'], headers=self.auth).json()['history']
        self.assertEqual([h['id'] for h in history], [first['id'], follow['id']])
        self.assertEqual(self.create([], parent_id=str(uuid.uuid4())).status_code, 404)
        self.assertEqual(self.create([], parent_id='nope').status_code, 400)

    def test_history_depth_is_capped(self):
        ids = []
        for i in range(7):
            extra = {'parent_id': ids[-1]} if ids else {}
            ids.append(self.create([], prompt=f'第 {i} 次', **extra).json()['id'])
        history = self.client.get('/api/tasks/' + ids[-1], headers=self.auth).json()['history']
        self.assertEqual([h['id'] for h in history], ids[1:6])

    def test_auto_follow_up_prompt_has_history(self):
        first = self.create([self.upload()]).json()
        self.finish(first['id'], '已建立盒子 80x60x40')
        self.enable_auto()
        follow = self.create([], auto=True, parent_id=first['id'], prompt='厚度改 28 mm').json()
        with patch.object(server.agent_runner, 'fusion_screenshot', side_effect=fake_screenshot):
            self.assertEqual(self.run_auto(), follow['id'])
        call = json.loads((server.TASKS / follow['id'] / 'agent-call.json').read_text(encoding='utf-8'))
        for text in ('補充', '已建立盒子 80x60x40', '厚度改 28 mm', '沿用上一個任務的照片'):
            self.assertIn(text, call['prompt'])
        self.assertIn('photo-1.jpg', call['files'])


if __name__ == '__main__':
    unittest.main()
