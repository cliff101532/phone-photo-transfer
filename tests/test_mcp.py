import asyncio
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

TEMP = tempfile.TemporaryDirectory()
os.environ.setdefault('PHOTO_INBOX_DATA', str(Path(TEMP.name) / 'data'))
os.environ.setdefault('PHOTO_INBOX_DIR', str(Path(TEMP.name) / 'photos'))

import server  # noqa: E402
import photo_inbox_mcp  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402


class McpTests(unittest.TestCase):
    """Drive the MCP tools against the real FastAPI app (no network, no Fusion)."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(server.app, base_url='http://127.0.0.1:8765', client=('127.0.0.1', 49152))
        cls.auth = {'Authorization': 'Bearer ' + server.TOKEN}

    def setUp(self):
        with server.connect() as db:
            db.execute('DELETE FROM tasks')
        route = lambda method, url, **kwargs: self.client.request(method, url, **kwargs)
        patcher = patch.object(photo_inbox_mcp.httpx, 'request', side_effect=route)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, name, **arguments):
        return asyncio.run(photo_inbox_mcp.server.call_tool(name, arguments))

    def text(self, result):
        return json.loads(result.content[0].text)

    def test_queue_workflow_through_mcp(self):
        data = io.BytesIO()
        Image.new('RGB', (300, 200), '#46735b').save(data, 'JPEG')
        photo = str(uuid.uuid4())
        self.client.put('/api/uploads/' + photo, content=data.getvalue(), headers={**self.auth, 'X-File-Name': 'a.jpg'})
        task = self.client.post('/api/tasks', json={'prompt': '畫一個盒子', 'photo_ids': [photo]}, headers=self.auth).json()

        queued = self.text(self.call('list_tasks'))['tasks']
        self.assertEqual([t['id'] for t in queued], [task['id']])
        self.assertTrue(Path(queued[0]['photo_files'][0]).is_file())

        self.assertEqual(self.text(self.call('claim_task', task_id=task['id']))['status'], 'running')
        shown = self.call('get_task', task_id=task['id'])
        self.assertEqual([block.type for block in shown.content], ['text', 'image'])
        self.assertEqual(shown.content[1].mime_type, 'image/jpeg')

        with patch.object(server.agent_runner, 'fusion_screenshot', return_value='Fusion 沒開'):
            done = self.text(self.call('complete_task', task_id=task['id'], reply='已完成'))
        self.assertEqual((done['status'], done['reply'], done['screenshot_error']), ('done', '已完成', 'Fusion 沒開'))

        photos = json.loads(self.call('list_recent_photos', limit=5).content[0].text)
        self.assertIn(photo, [p['id'] for p in photos])
        image = self.call('get_photo', photo_id=photo)
        self.assertEqual(image.content[0].type, 'image')

    def test_follow_up_history_through_mcp(self):
        first = self.client.post('/api/tasks', json={'prompt': '畫一個圓柱'}, headers=self.auth).json()
        self.call('claim_task', task_id=first['id'])
        with patch.object(server.agent_runner, 'fusion_screenshot', return_value='Fusion 沒開'):
            self.call('complete_task', task_id=first['id'], reply='已建 Ø20 圓柱')
        follow = self.client.post('/api/tasks', json={'prompt': '高度改 50', 'parent_id': first['id']},
                                  headers=self.auth).json()
        shown = self.call('get_task', task_id=follow['id'])
        self.assertEqual([block.type for block in shown.content], ['text'])
        data = json.loads(shown.content[0].text)
        self.assertEqual((data['parent_id'], data['history'][0]['reply']), (first['id'], '已建 Ø20 圓柱'))
        listed = self.text(self.call('list_tasks'))['tasks']
        self.assertEqual([t['id'] for t in listed], [follow['id']])
        self.assertNotIn('history', listed[0])

    def test_errors_are_readable(self):
        with self.assertRaisesRegex(photo_inbox_mcp.ToolError, '找不到這個任務'):
            self.call('claim_task', task_id=str(uuid.uuid4()))


if __name__ == '__main__':
    unittest.main()
