"""Douyin ID anchors, per-anchor recording deletion and phone auto-monitoring."""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import URLError
from urllib.request import Request, urlopen

from fastapi import HTTPException
from integrations import live, live_browser, mobile


class FakeResponse:
    def __init__(self, payload, raw=None):
        self.data = raw if raw is not None else json.dumps(payload).encode('utf-8')

    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, n=-1): return self.data if n is None or n < 0 else self.data[:n]


def make_manager(root, anchors=None):
    a = SimpleNamespace(
        ROOT=root, DATA=root, JOBS={}, EVENTS={}, SESSION_LOCKS={}, LOCK=threading.RLock(),
        SETTINGS={'output': str(root / 'out')}, MOBILE=None,
        persist=Mock(), load_json=lambda p, d: d,
    )
    m = live.Manager(a)
    m.path = root / 'live-settings.json'
    m.anchors = anchors or {}
    m.identities = {}
    m.runtime = {}
    m.next_check = {}
    m.last_check_job = {}
    return a, m


class DouyinIdTests(unittest.TestCase):
    def test_bare_id_normalizes_to_user_search_and_back(self):
        self.assertEqual(live_browser.normalize('vvaitFei'),
                         'https://www.douyin.com/search/vvaitFei?type=user')
        self.assertEqual(live_browser.normalize(' 7502323 '),
                         'https://www.douyin.com/search/7502323?type=user')
        self.assertEqual(live_browser.douyin_id_from_url('https://www.douyin.com/search/vvaitFei?type=user'), 'vvaitFei')
        self.assertEqual(live_browser.source_kind('vvaitFei'), 'id')
        for bad in ('', 'a', '中文昵称', 'bad id', 'x' * 65):
            with self.assertRaises(ValueError):
                live_browser.normalize(bad)

    def test_anchor_accepts_douyin_id_field_and_bare_id_url(self):
        a = live.Anchor(douyin_id='vvaitFei', url='', name='')
        self.assertEqual(a.url, 'https://www.douyin.com/search/vvaitFei?type=user')
        self.assertEqual(a.douyin_id, 'vvaitFei')
        b = live.Anchor(url='7502323')
        self.assertEqual(b.url, 'https://www.douyin.com/search/7502323?type=user')
        self.assertEqual(b.douyin_id, '7502323')
        with self.assertRaises(ValueError):
            live.Anchor(url='', douyin_id='')
        with self.assertRaises(ValueError):
            live.Anchor(url='', douyin_id='bad id')

    def test_lookup_matches_unique_id_and_short_id(self):
        payload = {'status_code': 0, 'user_info': {
            'unique_id': 'vvaitFei', 'short_id': '7502323', 'nickname': '东东',
            'sec_uid': 'MS4wLjABAAAA_abcdefghijk',
        }}
        with patch.object(live_browser.urllib.request, 'urlopen', return_value=FakeResponse(payload)) as request:
            result = live_browser.resolve_douyin_id('vvaitFei')
            self.assertEqual(result['url'], 'https://www.douyin.com/user/MS4wLjABAAAA_abcdefghijk')
            self.assertEqual(result['name'], '东东')
            self.assertEqual(result['douyin_id'], 'vvaitFei')
            self.assertIn('unique_id=vvaitFei', request.call_args.args[0].full_url)
            self.assertEqual(live_browser.resolve_douyin_id('7502323')['name'], '东东')

    def test_lookup_rejects_mismatched_or_missing_user(self):
        payload = {'status_code': 0, 'user_info': {
            'unique_id': 'someone_else', 'short_id': '999', 'nickname': 'X',
            'sec_uid': 'MS4wLjABAAAA_abcdefghijk',
        }}
        with patch.object(live_browser.urllib.request, 'urlopen', return_value=FakeResponse(payload)):
            with self.assertRaises(ValueError):
                live_browser.resolve_douyin_id('vvaitFei')
        with patch.object(live_browser.urllib.request, 'urlopen', side_effect=URLError('offline')):
            with self.assertRaises(ValueError):
                live_browser.resolve_douyin_id('vvaitFei')
        with patch.object(live_browser.urllib.request, 'urlopen', return_value=FakeResponse(None, raw=b'<html>')):
            with self.assertRaises(ValueError):
                live_browser.resolve_douyin_id('vvaitFei')

    def test_resolve_identity_handles_id_without_browser_page(self):
        identity = {'kind': 'user', 'url': 'https://www.douyin.com/user/MS4wLjABAAAA_abcdefghijk',
                    'name': '东东', 'douyin_id': 'vvaitFei'}
        with patch.object(live_browser, 'resolve_douyin_id', return_value=identity) as lookup:
            browser = SimpleNamespace()
            got = live_browser.resolve_identity(browser, 'vvaitFei', lambda: False)
        self.assertEqual(got['url'], identity['url'])
        lookup.assert_called_once_with('vvaitFei')

    def test_put_resolves_douyin_id_to_profile_and_nickname(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, m = make_manager(Path(tmp))
            identity = {'kind': 'user', 'url': 'https://www.douyin.com/user/MS4wLjABAAAA_abcdefghijk',
                        'name': '东东（东东电竞负责人）', 'douyin_id': '7502323'}
            with patch.object(live, 'defer_text'), \
                    patch.object(live_browser, 'resolve_douyin_id', return_value=identity) as lookup:
                item = m.put(live.Anchor(url='', douyin_id='7502323', name='', enabled=True))
                self.assertEqual(item['url'], identity['url'])
                self.assertEqual(item['name'], identity['name'])
                self.assertEqual(item['douyin_id'], '7502323')
                lookup.assert_called_once_with('7502323')
                with self.assertRaises(HTTPException) as ctx:
                    m.put(live.Anchor(url='', douyin_id='7502323', name='', enabled=True))
                self.assertEqual(ctx.exception.status_code, 409)

    def test_put_failure_does_not_save_unusable_anchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            _a, m = make_manager(Path(tmp))
            with patch.object(live, 'defer_text'), \
                    patch.object(live_browser, 'resolve_douyin_id', side_effect=ValueError('未找到抖音号')):
                with self.assertRaises(HTTPException) as ctx:
                    m.put(live.Anchor(url='', douyin_id='missing_id', name='', enabled=True))
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertEqual(m.anchors, {})


class DeleteRecordingsTests(unittest.TestCase):
    def _manager(self, root):
        anchor = {'id': 'a', 'name': 'A', 'url': 'https://www.douyin.com/user/MS4wLjABAAAA_abcdefghijk', 'enabled': True}
        other = {'id': 'b', 'name': 'B', 'url': 'https://www.douyin.com/user/MS4wLjABAAAA_bbbbbbbbbbbb', 'enabled': True}
        a, m = make_manager(root, {'a': anchor, 'b': other})
        return a, m

    def _job(self, jid, anchor_id, directory, status='done', kind='live-recording'):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'video.mp4').write_bytes(b'1234')
        job = {'id': jid, 'kind': kind, 'status': status, 'directory': str(directory),
               'options': {'anchor_id': anchor_id}}
        return job

    def test_deletes_only_this_anchors_recordings_including_phone_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, m = self._manager(root)
            d1 = root / 'out' / 'a1'; d2 = root / 'out' / 'a2'; d3 = root / 'out' / 'b1'
            a.JOBS['j1'] = self._job('j1', 'a', d1)
            a.JOBS['j2'] = self._job('j2', 'a', d2, kind='live-recording')
            a.JOBS['j3'] = self._job('j3', 'b', d3)
            a.EVENTS['j1'] = Mock(); a.SESSION_LOCKS['j1'] = threading.Lock()
            result = m.delete_recordings('a')
            self.assertEqual(result['deleted'], 2)
            self.assertEqual(set(a.JOBS), {'j3'})
            self.assertFalse(d1.exists()); self.assertFalse(d2.exists())
            self.assertTrue(d3.exists())
            self.assertNotIn('j1', a.EVENTS); self.assertNotIn('j1', a.SESSION_LOCKS)
            a.persist.assert_called()
            self.assertEqual(m.runtime['a']['message'], '已删除该主播全部录播')

    def test_refuses_while_anchor_is_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, m = self._manager(root)
            d1 = root / 'out' / 'a1'
            a.JOBS['j1'] = self._job('j1', 'a', d1, status='recording')
            with self.assertRaises(HTTPException) as ctx:
                m.delete_recordings('a')
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertTrue(d1.exists())
            m.active['a'] = 'j1'
            a.JOBS['j1']['status'] = 'done'
            with self.assertRaises(HTTPException) as ctx:
                m.delete_recordings('a')
            self.assertEqual(ctx.exception.status_code, 409)
            with self.assertRaises(HTTPException) as ctx:
                m.delete_recordings('missing')
            self.assertEqual(ctx.exception.status_code, 404)


class PhoneAutoMonitorTests(unittest.TestCase):
    def test_desktop_still_checks_when_phone_monitors_but_has_not_captured(self):
        now = time.time()
        anchor = {'id': 'a', 'name': 'A', 'url': 'https://www.douyin.com/user/MS4wLjABAAAA_abcdefghijk',
                  'enabled': True, 'windows': [], 'record_target': 'pc', 'monitor_device': 'pc'}
        phone = SimpleNamespace(last_seen=now, lock=threading.RLock(),
                                phone_status={'monitoring': True, 'active': []}, events=[])
        with tempfile.TemporaryDirectory() as tmp:
            a, m = make_manager(Path(tmp), {'a': anchor})
            a.MOBILE = phone
            a.start_job = Mock()
            m.start = Mock()
            m.tick()
            m.start.assert_called_once()
            m.next_check['a'] = 0
            phone.phone_status = {'monitoring': True,
                                  'active': [{'anchor_id': 'a', 'bytes': 1024, 'message': '录制中'}]}
            m.tick()
            m.start.assert_called_once()
            self.assertEqual(m.runtime['a']['device'], 'phone')
            self.assertEqual(m.runtime['a']['message'], '手机正在录制')

    def test_desktop_yields_when_phone_monitoring_has_recent_success(self):
        now = time.time()
        anchor = {'id': 'a', 'name': 'A', 'url': 'https://www.douyin.com/user/MS4wLjABAAAA_abcdefghijk',
                  'enabled': True, 'windows': [], 'record_target': 'phone', 'monitor_device': 'phone'}
        phone = SimpleNamespace(last_seen=now, lock=threading.RLock(),
                                phone_status={'monitoring': True, 'active': [], 'detect_ok_at': now - 5}, events=[])
        with tempfile.TemporaryDirectory() as tmp:
            a, m = make_manager(Path(tmp), {'a': anchor})
            a.MOBILE = phone
            m.start = Mock()
            m.tick()
            m.start.assert_not_called()
            self.assertEqual(m.runtime['a']['message'], '手机后台自动录播中')
            # A recent success from 10 minutes ago does not keep the desktop out.
            m.next_check['a'] = 0
            phone.phone_status['detect_ok_at'] = now - 600
            m.tick()
            m.start.assert_called_once()

    def test_phone_recording_state_clears_after_phone_stops(self):
        now = time.time()
        anchor = {'id': 'a', 'name': 'A', 'url': 'https://www.douyin.com/user/MS4wLjABAAAA_abcdefghijk',
                  'enabled': True, 'windows': [], 'record_target': 'phone', 'monitor_device': 'phone'}
        phone = SimpleNamespace(last_seen=now, lock=threading.RLock(),
                                phone_status={'monitoring': True, 'active': [], 'detect_ok_at': now - 5}, events=[])
        with tempfile.TemporaryDirectory() as tmp:
            a, m = make_manager(Path(tmp), {'a': anchor})
            a.MOBILE = phone
            m.start = Mock()
            m.runtime['a'] = {'state': 'recording', 'device': 'phone', 'automatic': True, 'message': '手机正在录制'}
            m.tick()
            m.start.assert_not_called()
            self.assertEqual(m.runtime['a']['state'], 'idle')
            self.assertEqual(m.runtime['a']['device'], 'phone')
            self.assertEqual(m.runtime['a']['message'], '手机后台自动录播中')
            # The stale recording flag must not block deleting the anchor.
            self.assertEqual(m.remove('a'), {'ok': True})

    def test_background_detector_fills_all_resolver_placeholders(self):
        source = (Path(__file__).resolve().parents[1] / 'mobile/src/org/videodesk/mobile/Detector.java').read_text(encoding='utf-8')
        self.assertIn('replace("__EXPECTED__"', source)
        self.assertIn('replace("__QUALITY__"', source)

    def test_native_live_resolver_and_cdn_allowlist_cover_douyinliving(self):
        root = Path(__file__).resolve().parents[1] / 'mobile/src/org/videodesk/mobile'
        resolver = (root / 'StreamResolver.java').read_text(encoding='utf-8')
        service = (root / 'StreamService.java').read_text(encoding='utf-8')
        native = (root / 'LiveHttpResolver.java').read_text(encoding='utf-8')
        self.assertIn('LiveHttpResolver.resolve', resolver)
        self.assertIn('flv_pull_url', native)
        self.assertIn('web_?[Rr]id', native)
        self.assertIn('douyinliving\\\\.com', service)

    def test_mobile_bridge_delete_route_calls_manager(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inner = SimpleNamespace(delete_recordings=Mock(return_value={'ok': True, 'deleted': 3, 'message': '已删除该主播 3 场录播'}))
            app = SimpleNamespace(DATA=root, ROOT=root, LIVE=inner,
                                  load_json=lambda p, d: d)
            phone = mobile.Companion(app)
            phone.start()
            base = 'http://127.0.0.1:' + str(phone.server.server_port)
            try:
                req = Request(base + '/v1/anchors/a/recordings/delete', data=b'{}',
                              headers={'X-Phone-Key': phone.key})
                with urlopen(req) as response:
                    payload = json.load(response)
                self.assertEqual(payload['deleted'], 3)
                inner.delete_recordings.assert_called_once_with('a')
            finally:
                phone.close()


if __name__ == '__main__':
    unittest.main()
