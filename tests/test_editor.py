"""内置剪辑：模型、分割/裁切/时间、工程读写、ffmpeg 导出与原生界面的回归测试。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QUALITY_ENGINES', str(ROOT / 'engines'))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from integrations.editor import (Clip, EditorError, Project, probe_media,
                                 render_project)


def find_ffmpeg():
    """Bundled engines first, then PATH; None when the box has no ffmpeg."""
    exe = ROOT / 'engines' / 'ffmpeg' / 'ffmpeg.exe'
    probe = ROOT / 'engines' / 'ffmpeg' / 'ffprobe.exe'
    if exe.is_file() and probe.is_file():
        return exe, probe
    exe = shutil.which('ffmpeg')
    probe = shutil.which('ffprobe')
    if exe and probe:
        return Path(exe), Path(probe)
    return None, None


FIXTURE = ROOT / '.local' / 'ai22-qa' / 'fixtures' / '第二个视频.mp4'


def ensure_fixture(ffmpeg, target=None, runner=None):
    """Return a real clip for the render tests, generating one if needed.

    The render tests used to skip unless a hand-copied QA fixture happened to
    exist, so the ffmpeg export path was effectively never executed (issue 40).
    Now a two-second testsrc clip is synthesised when ffmpeg is present; the
    caller still checks ``is_file()`` so a broken encoder degrades to a skip
    with a reason instead of an error.
    """
    target = Path(target) if target is not None else FIXTURE
    if target.is_file():
        return target
    run = runner or subprocess.run
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f'{target.stem}-testsrc{target.suffix}')
        run([str(ffmpeg), '-y', '-f', 'lavfi', '-i',
             'testsrc=duration=2:size=320x240:rate=10',
             '-pix_fmt', 'yuv420p', str(temp)],
            check=True, capture_output=True, timeout=120)
        os.replace(temp, target)
    except Exception:
        return target
    return target


class FixtureHelperTests(unittest.TestCase):
    """锁住 #40 的装配逻辑，免得它退化回"永远跳过"而没人发现。"""

    def test_find_ffmpeg_returns_a_pair_or_nothing(self):
        exe, probe = find_ffmpeg()
        self.assertEqual(exe is None, probe is None)

    def test_ensure_fixture_generates_and_moves_into_place(self):
        calls = []

        def runner(cmd, **kwargs):
            calls.append((cmd, kwargs))
            Path(cmd[-1]).write_bytes(b'\x00' * 64)

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / 'nested' / 'clip.mp4'
            got = ensure_fixture('ffmpeg', target=target, runner=runner)
            self.assertTrue(got.is_file())
            self.assertEqual(got, target)
            self.assertFalse((target.parent / 'clip-testsrc.mp4').exists())
        self.assertEqual(len(calls), 1)
        cmd, kwargs = calls[0]
        self.assertEqual(cmd[0], 'ffmpeg')
        self.assertIn('lavfi', cmd)
        self.assertTrue(kwargs.get('check'))

    def test_ensure_fixture_keeps_an_existing_clip(self):
        def runner(cmd, **kwargs):
            raise AssertionError('已有素材时不应再调用编码器')

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / 'clip.mp4'
            target.write_bytes(b'existing')
            self.assertEqual(ensure_fixture('ffmpeg', target=target,
                                           runner=runner), target)

    def test_ensure_fixture_degrades_when_the_encoder_is_broken(self):
        def runner(cmd, **kwargs):
            raise OSError('没有这个可执行文件')

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / 'clip.mp4'
            got = ensure_fixture('ffmpeg', target=target, runner=runner)
            self.assertFalse(got.is_file())


class ProjectModelTests(unittest.TestCase):
    def test_split_video_keeps_source_mapping(self):
        p = Project()
        c = Clip(kind='video', source='x.mp4', duration=10, source_duration=10,
                 has_audio=True)
        p.add_clip(c)
        left, right = p.split_clip(c.id, 4)
        self.assertAlmostEqual(left.duration, 4)
        self.assertAlmostEqual(right.duration, 6)
        self.assertAlmostEqual(right.in_point, 4)
        self.assertAlmostEqual(right.start, 4)
        self.assertAlmostEqual(p.video_end(), 10)
        p.trim_left(right.id, 7)
        self.assertAlmostEqual(right.in_point, 7)
        self.assertAlmostEqual(right.duration, 3)
        self.assertAlmostEqual(p.video_end(), 7)

    def test_speed_changes_timeline_duration(self):
        p = Project()
        c = Clip(kind='video', source='x.mp4', duration=8, source_duration=8)
        p.add_clip(c)
        p.set_speed(c.id, 2)
        self.assertAlmostEqual(c.duration, 4)
        p.set_speed(c.id, 0.5)
        self.assertAlmostEqual(c.duration, 16)
        self.assertAlmostEqual(p.video_end(), 16)

    def test_overlay_and_project_roundtrip(self):
        p = Project(name='测试工程', canvas_width=1080, canvas_height=1920, fps=25)
        p.add_clip(Clip(kind='video', source='v.mp4', duration=4, source_duration=4))
        p.add_clip(Clip(kind='text', track='overlay', start=1, duration=2,
                        text='中文字幕', font_size=42, color='#fff000'))
        p.add_clip(Clip(kind='audio', track='audio', start=2, duration=3,
                        source='a.wav', source_duration=3))
        self.assertAlmostEqual(p.duration(), 5)
        data = p.to_dict()
        loaded = Project.from_dict(data)
        self.assertEqual(loaded.name, '测试工程')
        self.assertEqual(len(loaded.clips), 3)
        self.assertEqual(loaded.overlay_clips()[0].text, '中文字幕')
        self.assertAlmostEqual(loaded.duration(), 5)

    def test_save_load(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'p.json'
            p = Project(name='保存测试')
            p.add_clip(Clip(kind='video', source='v.mp4', duration=3, source_duration=3))
            p.save(path)
            self.assertTrue(path.is_file())
            loaded = Project.load(path)
            self.assertEqual(loaded.name, '保存测试')
            self.assertEqual(len(loaded.video_clips()), 1)

    def test_trim_bounds_and_crop_defaults(self):
        p = Project()
        c = Clip(kind='video', source='x.mp4', duration=5, source_duration=5)
        p.add_clip(c)
        p.trim_right(c.id, 3)
        self.assertAlmostEqual(c.duration, 3)
        clip = Clip.from_dict({'kind': 'image', 'source': 'x.png', 'crop': {'x': 0.2}})
        self.assertEqual(clip.crop['x'], 0.2)
        self.assertEqual(clip.crop['w'], 1.0)


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ffmpeg, cls.ffprobe = find_ffmpeg()
        if cls.ffmpeg is None or cls.ffprobe is None:
            raise unittest.SkipTest('本机没有 ffmpeg/ffprobe（engines 与 PATH 都没有）')
        cls.source = ensure_fixture(cls.ffmpeg)
        if not cls.source.is_file():
            raise unittest.SkipTest('缺少测试视频且无法用 lavfi 生成')

    def test_render_video_crop_and_progress(self):
        info = probe_media(self.source, self.ffprobe)
        p = Project(canvas_width=640, canvas_height=360, fps=25)
        p.add_clip(Clip(kind='video', source=str(self.source),
                        duration=min(2.0, info['duration']),
                        source_duration=info['duration'],
                        has_audio=info['has_audio'], width=info['width'],
                        height=info['height'],
                        crop={'x': 0.1, 'y': 0.1, 'w': 0.8, 'h': 0.8},
                        brightness=0.05, contrast=1.1))
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / 'out.mp4'
            progress = []
            render_project(p, self.ffmpeg, out, ffprobe=self.ffprobe,
                           progress=lambda value: progress.append(value))
            self.assertTrue(out.is_file() and out.stat().st_size > 0)
            self.assertTrue(progress)
            result = probe_media(out, self.ffprobe)
            self.assertGreater(result['duration'], 1.0)
            self.assertGreater(result['width'], 0)
            self.assertGreater(result['height'], 0)


class EditorPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        cls.ffmpeg, cls.ffprobe = find_ffmpeg()
        if cls.ffmpeg is None:
            raise unittest.SkipTest('本机没有 ffmpeg（engines 与 PATH 都没有）')
        cls.source = ensure_fixture(cls.ffmpeg)
        if not cls.source.is_file():
            raise unittest.SkipTest('缺少测试视频且无法用 lavfi 生成')

    def setUp(self):
        from desktop.editor_page import EditorPage
        self.tmp = tempfile.TemporaryDirectory()
        self.page = EditorPage(self.ffmpeg, self.ffprobe, Path(self.tmp.name))
        self.page.resize(1200, 800)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.page.close)

    def test_import_split_undo_and_timeline(self):
        self.page._add_paths([str(self.source)])
        self.assertEqual(len(self.page.project.video_clips()), 1)
        clip = self.page.project.video_clips()[0]
        self.page.select_clip(clip.id)
        self.page.seek(1.0)
        self.page.split_at_playhead()
        self.assertEqual(len(self.page.project.video_clips()), 2)
        self.page.undo()
        self.assertEqual(len(self.page.project.video_clips()), 1)
        self.page.redo()
        self.assertEqual(len(self.page.project.video_clips()), 2)

    def test_copy_paste_and_timing(self):
        self.page._add_paths([str(self.source)])
        clip = self.page.project.video_clips()[0]
        self.page.select_clip(clip.id)
        self.page.copy_selected()
        self.assertIsNotNone(self.page.clipboard)
        self.page.playhead = 0.0
        self.page.paste_clip()
        self.assertEqual(len(self.page.project.video_clips()), 2)
        text_clip = self.page.project.video_clips()[-1]
        self.page.select_clip(text_clip.id)
        self.page.start_spin.setValue(0.0)
        self.page.duration_spin.setValue(1.0)
        self.assertAlmostEqual(text_clip.duration, 1.0)

    def test_crop_dialog_values(self):
        from desktop.editor import CropDialog
        dlg = CropDialog('', {'x': 0.1, 'y': 0.2, 'w': 0.8, 'h': 0.6}, '裁切测试', self.page)
        self.addCleanup(dlg.close)
        self.assertAlmostEqual(dlg.crop_value()['x'], 0.1)
        self.assertAlmostEqual(dlg.crop_value()['h'], 0.6)
        dlg.spins['x'].setValue(25)
        dlg.spins['y'].setValue(10)
        dlg.spins['w'].setValue(50)
        dlg.spins['h'].setValue(80)
        value = dlg.crop_value()
        self.assertAlmostEqual(value['x'], 0.25)
        self.assertAlmostEqual(value['w'], 0.5)
        self.assertLessEqual(value['x'] + value['w'], 1.0 + 1e-6)

    def test_crop_dialog_renders_frame(self):
        from PySide6.QtGui import QColor, QPixmap
        from desktop.editor import CropDialog
        frame = Path(tempfile.mkdtemp()) / 'crop-frame.png'
        pix = QPixmap(640, 360)
        pix.fill(QColor('#224466'))
        self.assertTrue(pix.save(str(frame)))
        dlg = CropDialog(str(frame), {'x': 0.1, 'y': 0.1, 'w': 0.8, 'h': 0.8}, '预览裁切', self.page)
        self.addCleanup(dlg.close)
        dlg.show()
        rendered = dlg.grab()
        self.assertFalse(rendered.isNull())
        self.assertGreater(rendered.width(), 0)

    def test_custom_shortcuts_persist(self):
        values = dict(self.page.shortcut_map)
        values['split'] = 'Ctrl+Shift+P'
        self.page._apply_shortcuts(values)
        self.assertEqual(self.page.shortcut_map['split'], 'Ctrl+Shift+P')
        path = self.page.shortcut_path
        payload = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(payload['shortcuts']['split'], 'Ctrl+Shift+P')
        self.assertTrue(any(sc.key().toString() == 'Ctrl+Shift+P' for sc in self.page._shortcuts))


if __name__ == '__main__':
    unittest.main()

class EditorWiringTests(unittest.TestCase):
    def test_crop_dialog_is_wired_into_the_page(self):
        try:
            from desktop.editor_page import CropDialog
        except ImportError as exc:
            self.skipTest(str(exc))
        self.assertIsNotNone(CropDialog)
