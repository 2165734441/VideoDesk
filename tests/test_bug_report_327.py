"""Regression tests for the 3.2.7 portable bug report (P0/P1/P2/P3)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from integrations import discovery, followup, quality
from integrations.audio_library import (_clean_tags, _prepare_texts, _speed_value)


class FakeApp:
    def __init__(self, data=None, settings=None):
        self.DATA = Path(data or tempfile.mkdtemp(prefix='vd_test_'))
        self.SETTINGS = settings or {}

    def atomic_json(self, path, value):
        Path(path).write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


class SettingsAndRulesTests(unittest.TestCase):
    def test_search_without_query_returns_all_features(self):
        self.assertEqual(len(discovery.search(FakeApp(), '', 20)['features']), 23)

    def test_hash_query_is_tag_filter(self):
        app = FakeApp(settings={'feature_tags': {'audio': ['常用']}})
        result = discovery.search(app, '#常用', 20)
        self.assertEqual(result['tag'], '常用')
        self.assertEqual([row['id'] for row in result['features']], ['audio'])

    def test_tag_string_is_not_split_into_characters(self):
        app = FakeApp()
        # 直接走 install 里的临时 FastAPI 太重；复现同样的清洗规则。
        from integrations.discovery import install
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        api = FastAPI()
        install(api, app)
        client = TestClient(api)
        result = client.post('/api/discovery/tags', json={'feature_id': 'audio', 'tags': '常用'}).json()
        self.assertEqual(result['tags'], ['常用'])

    def test_partial_rules_do_not_reset_other_fields(self):
        app = FakeApp(settings={'pipeline_rules': {
            'enabled': False, 'after_collect_ai': False, 'after_collect_frames': True,
            'followup_default_minutes': 120, 'followup_keep_video': False,
            'audio_engine': 'sapi', 'auto_index': False,
        }})
        value = discovery.save_rules(app, {'enabled': True})
        self.assertTrue(value['enabled'])
        self.assertFalse(value['after_collect_ai'])
        self.assertTrue(value['after_collect_frames'])
        self.assertEqual(value['followup_default_minutes'], 120)
        self.assertFalse(value['followup_keep_video'])
        self.assertFalse(value['auto_index'])

    def test_string_false_is_false(self):
        app = FakeApp()
        self.assertFalse(discovery.save_rules(app, {'enabled': 'false'})['enabled'])

    def test_invalid_rule_number_is_rejected_and_read_sanitized(self):
        app = FakeApp(settings={'pipeline_rules': {'followup_default_minutes': 'abc'}})
        with self.assertRaises(ValueError):
            discovery.save_rules(app, {'followup_default_minutes': 'abc'})
        self.assertEqual(discovery.rules(app)['followup_default_minutes'], 60)

    def test_followup_interval_error_is_readable(self):
        with self.assertRaisesRegex(ValueError, '追更间隔'):
            followup._int_value('abc', 60, 10, 10080, '追更间隔（分钟）')
        self.assertEqual(followup._int_value('', 60, 10, 10080, '追更间隔（分钟）'), 60)


class AudioValidationTests(unittest.TestCase):
    def test_texts_accept_string_as_lines_but_count_lines(self):
        self.assertEqual(_prepare_texts({'texts': '一\n二'}), ['一', '二'])

    def test_texts_are_not_silently_truncated(self):
        with self.assertRaisesRegex(ValueError, '最多 200 条'):
            _prepare_texts({'texts': ['x'] * 201})
        with self.assertRaisesRegex(ValueError, '超过 2000 字符'):
            _prepare_texts({'texts': ['x' * 2001]})

    def test_speed_validation(self):
        with self.assertRaises(ValueError):
            _speed_value('abc')
        with self.assertRaises(ValueError):
            _speed_value(3)
        self.assertEqual(_speed_value('1.25'), 1.25)

    def test_tags_are_not_silently_cut(self):
        self.assertEqual(_clean_tags('常用'), ['常用'])
        with self.assertRaises(ValueError):
            _clean_tags('x' * 21)
        with self.assertRaises(ValueError):
            _clean_tags(['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i'])


class QualityEncodingTests(unittest.TestCase):
    def test_gbk_and_utf8_events_decode(self):
        self.assertEqual(quality._decode_line('完成 测试图.png'.encode('utf-8')), '完成 测试图.png')
        self.assertEqual(quality._decode_line('完成 测试图.png'.encode('gbk')), '完成 测试图.png')
        self.assertEqual(quality._decode_line(b'@@QJ {"status":"\xcd\xea\xb3\xc9"}'),
                         '@@QJ {"status":"完成"}')


if __name__ == '__main__':
    unittest.main()
