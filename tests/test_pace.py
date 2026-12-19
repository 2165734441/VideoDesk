import unittest
from unittest import mock

from integrations import collect, pace


class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.slept = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class PaceTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.patches = [
            mock.patch.object(pace.time, 'monotonic', self.clock.monotonic),
            mock.patch.object(pace.time, 'sleep', self.clock.sleep),
            mock.patch.object(pace.random, 'uniform', lambda a, b: (a + b) / 2.0),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    def test_is_douyin(self):
        self.assertTrue(pace.is_douyin('https://www.douyin.com/video/1'))
        self.assertTrue(pace.is_douyin('https://www.iesdouyin.com/share/video/1'))
        self.assertFalse(pace.is_douyin('https://www.bilibili.com/video/BV1'))
        self.assertFalse(pace.is_douyin('https://notdouyin.com/video/1'))
        self.assertFalse(pace.is_douyin(''))

    def test_non_douyin_never_waits(self):
        p = pace.DouyinPacer()
        self.assertEqual(p.wait('https://www.bilibili.com/video/BV1'), 0.0)
        self.assertEqual(self.clock.slept, [])

    def test_first_request_waits_start_gap_then_spaces_requests(self):
        p = pace.DouyinPacer()
        start = self.clock.now
        waited = p.wait('https://www.douyin.com/video/1')
        self.assertAlmostEqual(waited, (pace.DY_START_MIN + pace.DY_START_MAX) / 2)
        self.assertAlmostEqual(self.clock.now - start, waited)

        # A second request reserves the next slot: previous target + gap.
        p.wait('https://www.douyin.com/video/2')
        second_target = start + (pace.DY_START_MIN + pace.DY_START_MAX) / 2 + (pace.DY_MIN_GAP + pace.DY_MAX_GAP) / 2
        self.assertAlmostEqual(self.clock.now, second_target)

    def test_burst_takes_a_rest_every_ten_requests(self):
        p = pace.DouyinPacer()
        for i in range(pace.DY_BURST):
            p.wait('https://www.douyin.com/video/%d' % i)
        before = self.clock.now
        p.wait('https://www.douyin.com/video/burst')
        gap = (pace.DY_MIN_GAP + pace.DY_MAX_GAP) / 2
        rest = (pace.DY_REST_MIN + pace.DY_REST_MAX) / 2
        self.assertAlmostEqual(self.clock.now - before, gap + rest)

    def test_cancel_stops_waiting(self):
        p = pace.DouyinPacer()

        def cancel():
            raise RuntimeError('cancelled')

        with self.assertRaises(RuntimeError):
            p.wait('https://www.douyin.com/video/1', cancel=cancel)


class HumanScrollTests(unittest.TestCase):
    class Mouse:
        def __init__(self):
            self.wheels = []

        def wheel(self, dx, dy):
            self.wheels.append((dx, dy))

    class Page:
        def __init__(self):
            self.mouse = HumanScrollTests.Mouse()
            self.evaluated = []

        def evaluate(self, script, *args):
            self.evaluated.append(script)
            return 1200

    def test_douyin_scroll_uses_wheel_step(self):
        page = self.Page()
        collect._human_scroll(page)
        self.assertEqual(len(page.mouse.wheels), 1)
        dy = page.mouse.wheels[0][1]
        self.assertGreaterEqual(dy, 700)
        self.assertLessEqual(dy, 2200)

    def test_scroll_falls_back_to_scroll_by_without_mouse(self):
        class NoMouse:
            def __init__(self):
                self.evaluated = []

            def evaluate(self, script, *args):
                self.evaluated.append(script)
                return 'not-a-number'

        page = NoMouse()
        collect._human_scroll(page)
        self.assertTrue(any('window.scrollBy' in s for s in page.evaluated))


if __name__ == '__main__':
    unittest.main()