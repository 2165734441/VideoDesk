"""Regression tests for defects found in the 3.4.1 deep audit."""
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault('VIDEO_DESK_DATA', tempfile.mkdtemp(prefix='vd-deep-'))

try:
    from fastapi.testclient import TestClient
    from fastapi import HTTPException
except Exception:  # pragma: no cover
    TestClient = None

try:
    import app as server
    from integrations import collect, download_center, followup, quality, workbench_extra
except Exception as exc:  # pragma: no cover
    server = None
    _import_error = exc


@unittest.skipIf(TestClient is None or server is None, '主程序或测试依赖不可用')
class DeepAuditFixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(server.app)
        cls.raw = TestClient(server.app, raise_server_exceptions=False)
        cls.auth = {'x-app-token': server.TOKEN}

    def test_collect_bad_cookie_file_does_not_raise_attribute_error(self):
        bad = Path(server.DATA) / '.cookies-deep-audit-bad.txt'
        bad.write_text('this is not a netscape cookie file\n', encoding='utf-8')
        try:
            self.assertEqual(collect._bili_cookie_count(server), 0)
            with self.assertRaises(ValueError):
                collect.bili_api_search(server, 'anything', 1, 1)
        finally:
            bad.unlink(missing_ok=True)

    def test_crawler_license_serves_fallback_and_404_when_missing(self):
        resp = self.client.get('/api/third-party/mediacrawler-license')
        self.assertEqual(resp.status_code, 200)
        self.assertGreater(len(resp.text), 100)
        with tempfile.TemporaryDirectory() as tmp:
            missing_root = Path(tmp) / 'root'
            missing_root.mkdir()
            with mock.patch.object(server, 'ROOT', missing_root), \
                    mock.patch.object(server, 'CRAWLER_ROOT', missing_root / 'MediaCrawler'):
                resp = self.client.get('/api/third-party/mediacrawler-license')
                self.assertEqual(resp.status_code, 404)

    def test_i18n_dictionary_supports_etag_revalidation(self):
        resp = self.client.get('/static/i18n-dict.js')
        self.assertEqual(resp.status_code, 200)
        etag = resp.headers.get('etag')
        self.assertTrue(etag)
        again = self.client.get('/static/i18n-dict.js', headers={'If-None-Match': etag})
        self.assertEqual(again.status_code, 304)
        self.assertEqual(again.content, b'')
        other = self.client.get('/static/i18n-dict.js', headers={'If-None-Match': '"stale"'})
        self.assertEqual(other.status_code, 200)

    def test_download_center_state_returns_snapshots(self):
        live = {
            'id': 'dc-snapshot-test', 'kind': 'download', 'title': 't', 'status': 'running',
            'files': [{'name': 'a.mp4'}], 'options': {'center': {'title': 'x'}}, 'created': 1,
        }
        with server.LOCK:
            server.JOBS[live['id']] = live
        try:
            endpoint = next(r.endpoint for r in server.app.routes
                            if getattr(r, 'path', '') == '/api/download-center/state')
            data = endpoint()
            row = next(job for job in data['jobs'] if job['id'] == live['id'])
            self.assertIsNot(row['files'], live['files'])
            self.assertIsNot(row['options'], live['options'])
            row['files'].append({'name': 'mutated.mp4'})
            self.assertEqual(len(live['files']), 1)
        finally:
            with server.LOCK:
                server.JOBS.pop(live['id'], None)

    def test_quality_list_jobs_returns_deep_copy(self):
        bridge = server.QUALITY
        job = {'id': 'q-deep-snapshot', 'status': 'running', 'progress': 1,
               'files': [{'name': 'a.png', 'status': '处理中'}], 'log': ['line'], 'created': 1}
        with bridge.lock:
            bridge.jobs.append(job)
        try:
            data = bridge.list_jobs()
            row = next(item for item in data['jobs'] if item.get('id') == job['id'])
            self.assertIsNot(row, job)
            self.assertIsNot(row['files'], job['files'])
            self.assertIsNot(row['files'][0], job['files'][0])
            self.assertIsNot(row.get('log'), job['log'])
            row['files'][0]['status'] = 'mutated'
            row['log'].append('mutated')
            self.assertEqual(job['files'][0]['status'], '处理中')
            self.assertEqual(job['log'], ['line'])
        finally:
            with bridge.lock:
                if job in bridge.jobs:
                    bridge.jobs.remove(job)

    def test_webm_proxy_does_not_cache_partial_file(self):
        bridge = server.QUALITY
        with tempfile.TemporaryDirectory() as tmp:
            old_data = bridge.data
            bridge.data = Path(tmp)
            try:
                class First:
                    headers = {'Content-Type': 'video/webm'}
                    calls = 0

                    def __enter__(self):
                        return self

                    def __exit__(self, *exc):
                        return False

                    def read(self, size=-1):
                        self.calls += 1
                        if self.calls == 1:
                            return b'BROKEN' * 1000
                        raise OSError('connection dropped')

                good_payload = b'GOODWEBM' * 1500

                class Second:
                    headers = {'Content-Type': 'video/webm'}

                    def __enter__(self):
                        return self

                    def __exit__(self, *exc):
                        return False

                    def read(self, size=-1):
                        if not done:
                            done.append(True)
                            return good_payload
                        return b''

                done = []
                responses = [First(), Second()]
                with mock.patch.object(quality.urllib.request, 'urlopen', side_effect=responses):
                    with self.assertRaises(HTTPException):
                        bridge.webm_proxy('/api/fake-video', 'http://127.0.0.1:9')
                    cached = bridge.webm_proxy('/api/fake-video', 'http://127.0.0.1:9')
                self.assertEqual(Path(cached.path).read_bytes(), good_payload)
                leftovers = [p.name for p in (Path(tmp) / 'webm-preview-cache').iterdir()
                             if not p.name.endswith('.webm')]
                self.assertEqual(leftovers, [])
            finally:
                bridge.data = old_data

    def test_estimate_temp_bytes_tolerates_bad_and_extreme_cfg(self):
        info = {'w': 1920, 'h': 1080, 'duration': 10, 'fps': 30}
        for cfg in ({'segment': 'abc'}, {'scale': 'abc'}, {'reduce_fps': 'abc'},
                    {'scale': 1e308, 'segment': 1}):
            value = quality._estimate_temp_bytes(info, cfg)
            self.assertIsInstance(value, int)
            self.assertGreaterEqual(value, 0)
            self.assertLess(value, 10 ** 13)

    def test_enhance_with_stale_job_id_creates_no_orphan_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / 'clip.mp4'
            clip.write_bytes(b'fake video bytes')
            before = set(server.JOBS)
            req = workbench_extra.EnhanceRequest(job_id='missing-job-id', source_path=str(clip),
                                                 width=640, title='orphan-check')
            with self.assertRaises(HTTPException) as caught:
                server.WORKBENCH.create(req)
            self.assertEqual(caught.exception.status_code, 404)
            created = set(server.JOBS) - before
            for jid in created:
                server.JOBS.pop(jid, None)
                server.EVENTS.pop(jid, None)
                server.SESSION_LOCKS.pop(jid, None)
            self.assertEqual(created, set())

    def test_enhance_cancel_unknown_job_returns_404(self):
        resp = self.raw.post('/api/enhance/no-such-job/cancel', headers=self.auth)
        self.assertEqual(resp.status_code, 404)

    def test_followup_plan_recovers_when_job_cancelled_before_start(self):
        class Deferred:
            def __init__(self):
                self.tasks = []

            def submit(self, fn, *args):
                self.tasks.append((fn, args))

        with tempfile.TemporaryDirectory() as tmp:
            manager = followup.FollowupManager(server, None)
            manager.path = Path(tmp) / 'followup.json'
            plan = manager.add({'source': 'keyword', 'platform': 'bili', 'target': 'x', 'interval': 60})
            deferred = Deferred()
            old_crawlers, old_browser = server.CRAWLERS, server.BROWSER
            server.CRAWLERS = deferred
            server.BROWSER = types.SimpleNamespace(available=True)
            jid = ''
            try:
                job = manager.launch(plan['id'])
                jid = job['id']
                server.EVENTS[jid].set()
                self.assertEqual(len(deferred.tasks), 1)
                fn, args = deferred.tasks[0]
                fn(*args)
                saved = next(p for p in manager.plans() if p['id'] == plan['id'])
                self.assertEqual(saved.get('running'), '')
                self.assertNotIn(plan['id'], manager.running)
            finally:
                server.CRAWLERS, server.BROWSER = old_crawlers, old_browser
                if jid:
                    server.JOBS.pop(jid, None)
                    server.EVENTS.pop(jid, None)
                    server.SESSION_LOCKS.pop(jid, None)

    def test_followup_ignores_malformed_plan_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = followup.FollowupManager(server, None)
            manager.path = Path(tmp) / 'followup.json'
            manager.path.write_text(json.dumps({'plans': [{'id': 'ok', 'target': 'a'}, 'junk', 5]}),
                                    encoding='utf-8')
            self.assertEqual([p.get('id') for p in manager.plans()], ['ok'])
            saved = manager.add({'source': 'keyword', 'platform': 'dy', 'target': 'y'})
            self.assertTrue(saved['id'])

    def test_merge_srt_keeps_all_overlapping_secondary_cues(self):
        primary = '1\n00:00:00,000 --> 00:00:05,000\n你好世界\n'
        secondary = ('1\n00:00:00,000 --> 00:00:02,000\nHello\n\n'
                     '2\n00:00:02,500 --> 00:00:05,000\nworld\n')
        merged = download_center._merge_srt(primary, secondary)
        self.assertIn('你好世界\nHello\nworld', merged)

    def test_translation_model_import_with_non_string_path_is_400(self):
        resp = self.raw.post('/api/translation/models/import', json={'path': 123}, headers=self.auth)
        self.assertEqual(resp.status_code, 400)

    def test_download_job_keeps_completion_message_after_guarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            center = {
                'url': 'https://example.com/v.mp4', 'title': 'Clip', 'platform': '', 'login': False,
                'content': {'video': True, 'audio': False, 'cover': False, 'subtitles': 'off',
                            'danmaku': False, 'comments': False},
                'item': {}, 'batch_id': 'b1',
            }
            job = server.new_job('download', '下载中心 · Clip', tmp, center['url'], {'center': center})
            jid = job['id']
            try:
                def fake_download(url, target, headers, **kw):
                    Path(target).write_bytes(b'x' * 12)
                    if kw.get('progress'):
                        kw['progress'](12, 12, 0, 0)

                with mock.patch.object(download_center.fast_download, 'probe', return_value=(12, False)), \
                        mock.patch.object(download_center.fast_download, 'download', side_effect=fake_download):
                    server.guarded(jid, lambda: download_center.download_job(server, jid, center))
                final = server.job_by_id(jid)
                self.assertEqual(final['status'], 'done')
                self.assertEqual(final['message'], '下载完成')
                self.assertTrue(any(item['name'] == 'Clip.mp4' for item in final.get('files', [])))
            finally:
                server.JOBS.pop(jid, None)
                server.EVENTS.pop(jid, None)
                server.SESSION_LOCKS.pop(jid, None)

    def test_frame_timeline_matches_file_numbers_when_gaps_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / '000001.jpg').write_bytes(b'a')
            (folder / '000003.jpg').write_bytes(b'b')
            rows = server._frame_timeline(folder, [1.5, 2.5, 3.5])
            self.assertEqual([row['file'] for row in rows], ['frames/000001.jpg', 'frames/000003.jpg'])
            self.assertEqual([row['seconds'] for row in rows], [1.5, 3.5])


if __name__ == '__main__':
    unittest.main()