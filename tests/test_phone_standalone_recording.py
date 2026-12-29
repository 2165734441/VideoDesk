from pathlib import Path
import unittest


MOBILE = Path(__file__).resolve().parents[1] / 'mobile' / 'src' / 'org' / 'videodesk' / 'mobile'


class PhoneStandaloneRecordingTests(unittest.TestCase):
    """Guards for the phone-single-mode bugs seen on 2026-12-29.

    - The UI only rebuilt a card when runtime.message changed, so after the PC
      disconnected it kept showing "电脑正在录制这一场" and "停止电脑录制".
    - The scan sweep checked the age of the last resolver start even when no
      resolution was running; once old, forceNext() was called forever and no
      anchor was ever checked again.
    - Desktop-resolved Douyin rooms use ByteDance's ixigua CDN, which the phone
      URL allow-list rejected as "直播视频地址无效".
    - After a saved segment the capture retried its expired URL five times and
      then stopped until the user manually re-read the anchor.
    """

    def test_ui_signature_tracks_bridge_and_runtime_state(self):
        source = (MOBILE / 'MainActivity.java').read_text(encoding='utf-8')
        self.assertIn("text.append(linked?'L':'U').append(independent?'I':'D')", source)
        self.assertIn('runtime.optString("state")', source)
        self.assertIn('runtime.optString("device")', source)
        self.assertIn('JSONObject runtime=linked?a.optJSONObject("runtime"):null;', source)
        self.assertIn('pcRecording=linked&&runtime!=null', source)
        self.assertIn('a.remove("runtime")', source)
        self.assertNotIn('电脑正在录制这一场', source.split('String signature()')[0])

    def test_scan_only_treats_an_inflight_resolution_as_stuck(self):
        source = (MOBILE / 'MainActivity.java').read_text(encoding='utf-8')
        self.assertIn('if(streams.current!=null&&streams.started>0&&now-streams.started>90000)', source)
        resolver = (MOBILE / 'StreamResolver.java').read_text(encoding='utf-8')
        self.assertIn('if(queue.isEmpty()){started=0;return;}', resolver)

    def test_phone_accepts_bytedance_live_cdn_hosts(self):
        source = (MOBILE / 'StreamService.java').read_text(encoding='utf-8')
        for host in ('ixigua\\\\.com', 'ixiguavideo\\\\.com', 'douyinvod\\\\.com', 'douyincdn\\\\.com'):
            self.assertIn(host, source)

    def test_saved_segment_and_failed_capture_schedule_a_fresh_resolve(self):
        source = (MOBILE / 'StreamService.java').read_text(encoding='utf-8')
        self.assertIn('static void scheduleRescan(String id)', source)
        self.assertIn('if(hadSegment||failures>=5)', source)
        self.assertIn('scheduleRescan(anchor.optString("id"))', source)
        self.assertIn('activity.scanAt.remove(id)', source)


if __name__ == '__main__':
    unittest.main()