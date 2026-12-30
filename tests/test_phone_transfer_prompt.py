"""Phone -> PC automatic replay transfer and delete confirmation guards."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
MOBILE = ROOT / 'mobile' / 'src' / 'org' / 'videodesk' / 'mobile'


class PhoneTransferPromptTests(unittest.TestCase):
    def setUp(self):
        self.library = (MOBILE / 'VideoLibrary.java').read_text(encoding='utf-8')
        self.activity = (MOBILE / 'MainActivity.java').read_text(encoding='utf-8')
        self.service = (MOBILE / 'StreamService.java').read_text(encoding='utf-8')

    def test_missing_files_are_cleaned_and_cannot_block_queue(self):
        self.assertIn('static synchronized int cleanup(Context c)', self.library)
        self.assertIn('if(j.optBoolean("deleted")||!valid(c,j)){removed++;continue;}', self.library)
        self.assertIn('cleanup(c);\n  JSONArray a=all(c);int waiting=0,uploadedNow=0', self.library)
        self.assertIn('catch(FileNotFoundException|SecurityException missing)', self.library)
        self.assertIn('catch(EOFException incomplete)', self.library)
        self.assertIn('drop(c,id);skipped++;', self.library)

    def test_existing_gallery_recordings_are_registered_for_auto_upload(self):
        self.assertIn('static int reconcile(Context c)', self.library)
        self.assertIn('MediaStore.Video.Media.RELATIVE_PATH+" LIKE ? AND "', self.library)
        self.assertIn('"Movies/VideoDesk%","VideoDesk-%.mp4"', self.library)
        self.assertIn('VideoLibrary.reconcile(this)', self.activity)

    def test_uploaded_files_await_user_decision_without_auto_delete(self):
        self.assertIn('static JSONArray uploadsAwaitingDecision(Context c)', self.library)
        self.assertIn('if(!j.optBoolean("uploaded")||j.optBoolean("deleted")||j.optBoolean("delete_prompted"))continue;', self.library)
        self.assertIn('static synchronized int deleteUploaded(Context c,Collection<String> ids)', self.library)
        self.assertIn('static synchronized void markPrompted(Context c,Collection<String> ids)', self.library)
        self.assertIn('j.put("delete_prompted",true)', self.library)

    def test_phone_shows_transfer_complete_dialog_asking_to_delete(self):
        self.assertIn('setTitle("传输完成")', self.activity)
        self.assertIn('是否删除手机里这些已经传到电脑的视频？', self.activity)
        self.assertIn('setPositiveButton("删除手机原片"', self.activity)
        self.assertIn('setNegativeButton("保留在手机"', self.activity)
        self.assertIn('deleteConfirmedUploads(ids)', self.activity)
        self.assertIn('keepUploadedOnPhone(ids)', self.activity)
        self.assertIn('if(VideoLibrary.uploadedVersion!=seenUploadedVersion)', self.activity)
        self.assertIn('promptDeleteUploadedIfAny()', self.activity)
        self.assertIn('refreshTransferStatus()', self.activity)

    def test_waiting_message_names_desktop_software_prerequisite(self):
        self.assertIn('打开电脑端并连接数据线后，自动把手机视频传到电脑', self.service)
        self.assertIn('等待电脑端：请打开电脑软件并连接数据线，手机视频会自动传到电脑', self.service)
        self.assertIn('VideoLibrary.transfer(c)', self.service)

    def test_phone_version_bumped_for_transfer_prompt(self):
        manifest = (ROOT / 'mobile' / 'AndroidManifest.xml').read_text(encoding='utf-8')
        self.assertIn('android:versionCode="34"', manifest)
        self.assertIn('android:versionName="1.9.4"', manifest)


if __name__ == '__main__':
    unittest.main()