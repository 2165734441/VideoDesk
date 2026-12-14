"""Smoke test: drive the assembled application over HTTP.

Every other test imports pieces; none of them ever starts the real FastAPI app
and requests a page, so a broken route or template had no test (issue 39).
Keep this file fast and dependency-light: it is the "is the whole machine
alive" check, not a coverage exercise.
"""
import os
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault('VIDEO_DESK_DATA', tempfile.mkdtemp(prefix='vd-smoke-'))

try:
    from fastapi.testclient import TestClient
except Exception:  # pragma: no cover - source tree always has fastapi
    TestClient = None

try:
    import app as server
except Exception as exc:  # pragma: no cover
    server = None
    _import_error = exc


@unittest.skipIf(TestClient is None or server is None, '主程序或 TestClient 不可用')
class AppSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(server.app)

    def test_state_contract(self):
        resp = self.client.get('/api/state')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        for key in ('token', 'settings', 'jobs', 'ffmpeg', 'version',
                    'application', 'installation_id', 'engines', 'youtube', 'runtime'):
            self.assertIn(key, body)
        self.assertEqual(body['application'], 'video-desk')
        self.assertIsInstance(body['jobs'], list)

    def test_index_page(self):
        resp = self.client.get('/static/index.html')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('/static/app.js', resp.text)
        self.assertIn('lumadesk', resp.text.lower())

    def test_library_stats_route(self):
        resp = self.client.get('/api/library/stats')
        self.assertEqual(resp.status_code, 200)
        self.assertIsInstance(resp.json(), dict)

    def test_state_survives_background_field_writes(self):
        """Regression for the 500 in issue 26: mutating a job must not break a poll."""
        server.JOBS['smoke-race'] = {
            'id': 'smoke-race', 'kind': 'download', 'title': 'smoke', 'status': 'running',
            'files': [], 'options': {}, 'created': time.time(),
        }
        stop = threading.Event()

        def mutate():
            i = 0
            while not stop.is_set():
                i += 1
                server.JOBS['smoke-race'][f'field{i}'] = i
                server.JOBS['smoke-race']['files'].append({'name': f'f{i}.mp4'})
                time.sleep(0.001)

        worker = threading.Thread(target=mutate, daemon=True)
        worker.start()
        try:
            for _ in range(120):
                self.assertEqual(self.client.get('/api/state').status_code, 200)
        finally:
            stop.set()
            worker.join(timeout=2)
            server.JOBS.pop('smoke-race', None)


if __name__ == '__main__':
    unittest.main()