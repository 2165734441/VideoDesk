import hashlib,json,struct,tempfile,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from fastapi import HTTPException
from integrations.phone_import import Imports,CHUNK,probe_mp4


def _box(kind, payload):
    if isinstance(kind, str):
        kind = kind.encode('ascii')
    return struct.pack('>I4s', 8 + len(payload), kind) + payload


def _minimal_mp4(filler=5000):
    mvhd = b'\0' * 12 + struct.pack('>II', 1000, 12000) + b'\0' * 80
    mdhd = b'\0' * 12 + struct.pack('>II', 1000, 12000) + b'\0' * 80
    hdlr = b'\0' * 8 + b'vide' + b'\0' * 12
    stts = b'\0' * 4 + struct.pack('>I', 1) + struct.pack('>II', 300, 40)
    media = _box('mdia', _box('mdhd', mdhd) + _box('hdlr', hdlr) + _box('minf', _box('stbl', _box('stts', stts))))
    return _box('ftyp', b'isom\0\0\2\0isom') + _box('moov', _box('mvhd', mvhd) + _box('trak', media)) + _box('mdat', b'x' * filler)

class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);self.jobs={}
        def load(p,d):return json.loads(p.read_text('utf-8')) if p.exists() else d
        def new(kind,title,directory=None,options=None):
            jid=str(len(self.jobs));dest=Path(directory) if directory else root/jid;dest.mkdir(parents=True,exist_ok=True);job=dict(id=jid,kind=kind,title=title,options=options or {},directory=str(dest),source='',created=0,frames=0)
            self.jobs[jid]=job;return job
        def output_dir(value=''):
            path=Path(value);path.mkdir(parents=True,exist_ok=True);return path
        self.a=SimpleNamespace(DATA=root,ROOT=root,SETTINGS={'output':str(root/'output')},LIVE=SimpleNamespace(anchors={},settings={}),load_json=load,new_job=new,job_by_id=lambda jid:self.jobs[jid],change=lambda jid,**kw:self.jobs[jid].update(kw),refresh_files=Mock(),material_history=SimpleNamespace(register_created=Mock()),output_dir=output_dir)
        self.m=Imports(self.a);self.raw=b'video'*1000;self.value={'id':'a'*32,'sha256':hashlib.sha256(self.raw).hexdigest(),'size':len(self.raw),'name':'手机主播'}
    def tearDown(self):self.tmp.cleanup()
    def test_resume_survives_restart_and_does_not_create_duplicate_job(self):
        self.m.begin(self.value);self.m.chunk('a'*32,0,self.raw[:1700]);other=Imports(self.a)
        self.assertEqual(other.begin(self.value)['offset'],1700);other.chunk('a'*32,1700,self.raw[1700:]);self.assertEqual(len(self.jobs),1)
    def test_rejects_path_traversal_size_bool_and_bad_hash(self):
        for change in ({'id':'../x'},{'size':True},{'size':-1},{'sha256':'x'},{'size':101*1024**3}):
            with self.assertRaises(HTTPException):self.m.begin({**self.value,**change})
        self.assertFalse(self.jobs)
    def test_wrong_offset_oversize_and_changed_receipt_cannot_corrupt_resume(self):
        self.m.begin(self.value);self.m.chunk('a'*32,0,self.raw[:1000])
        for offset,data in ((0,b'x'),(1000,b'x'*(CHUNK+1)),(1000,self.raw)):
            with self.assertRaises(HTTPException):self.m.chunk('a'*32,offset,data)
        with self.assertRaises(HTTPException):self.m.begin({**self.value,'size':6000})
        self.assertEqual(self.m.begin(self.value)['offset'],1000)
    def test_bad_hash_resets_part_and_keeps_same_job(self):
        self.m.begin(self.value);self.m.chunk('a'*32,0,b'x'*len(self.raw))
        with self.assertRaises(HTTPException):self.m.complete('a'*32)
        self.assertEqual(self.m.begin(self.value)['offset'],0);self.assertEqual(len(self.jobs),1)
    def test_completion_is_idempotent_and_recovers_after_rename(self):
        self.m.begin(self.value);self.m.chunk('a'*32,0,self.raw);part=self.m.part(self.m.items['a'*32]);part.replace(part.with_name('phone-replay.mp4'))
        self.assertEqual(self.m.begin(self.value)['offset'],len(self.raw))
        probe=SimpleNamespace(returncode=0,stdout=json.dumps({'format':{'duration':'12'},'streams':[{'codec_type':'video'}]}))
        with patch('integrations.phone_import.subprocess.run',return_value=probe):first=self.m.complete('a'*32)
        self.assertTrue(first['done']);self.assertEqual(self.m.complete('a'*32)['job'],first['job']);self.assertEqual(len(self.jobs),1)
        self.assertEqual(self.jobs[first['job']]['status'],'done');self.assertTrue(self.m.begin(self.value)['done'])
    def test_mp4_header_probe_works_without_ffprobe(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sample.mp4'
            path.write_bytes(_minimal_mp4())
            duration, valid, fps = probe_mp4(path)
        self.assertAlmostEqual(duration, 12.0, places=3)
        self.assertTrue(valid)
        self.assertAlmostEqual(fps, 25.0, places=3)

    def test_completion_falls_back_to_mp4_header_probe_when_ffprobe_missing(self):
        data = _minimal_mp4()
        value = {'id': 'b' * 32, 'sha256': hashlib.sha256(data).hexdigest(),
                 'size': len(data), 'name': '手机主播'}
        self.m.begin(value); self.m.chunk('b' * 32, 0, data)
        with patch('integrations.phone_import.subprocess.run', side_effect=FileNotFoundError('ffprobe')):
            result = self.m.complete('b' * 32)
        self.assertTrue(result['done'])
        self.assertEqual(self.jobs[result['job']]['status'], 'done')

    def test_disk_full_and_incomplete_files_remain_resumable(self):
        self.m.begin(self.value)
        with patch('integrations.phone_import.shutil.disk_usage',return_value=SimpleNamespace(free=1024)):
            with self.assertRaises(HTTPException):self.m.chunk('a'*32,0,self.raw)
        with self.assertRaises(HTTPException):self.m.complete('a'*32)
        self.assertEqual(self.m.begin(self.value)['offset'],0)

if __name__=='__main__':unittest.main()
