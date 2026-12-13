"""合并版（VideoDesk + AI 画质工作台）的核心回归测试。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QUALITY_ENGINES", str(Path(__file__).resolve().parents[1] / "engines"))

from integrations.quality import QualityBridge


class QualityBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        old_appdata = os.environ.get("APPDATA")
        os.environ["APPDATA"] = str(self.data / "appdata")

        def restore_appdata():
            if old_appdata is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = old_appdata

        self.addCleanup(restore_appdata)
        fake = SimpleNamespace(ROOT=str(Path(__file__).resolve().parents[1]), DATA=str(self.data),
                               SETTINGS={"output": str(self.data / "out")})
        self.bridge = QualityBridge(fake)
        self.addCleanup(self.tmp.cleanup)

    def test_analyze_image_returns_recommendation(self):
        from PIL import Image
        src = self.data / "sample.png"
        img = Image.new("RGB", (320, 180), (40, 90, 160))
        for x in range(0, 320, 4):
            for y in range(0, 180, 4):
                img.putpixel((x, y), (200, 200, 200))
        img.save(src)
        result = self.bridge.analyze(str(src), samples=1)
        self.assertEqual(result["kind"], "image")
        self.assertEqual(result["width"], 320)
        self.assertIn("recommend", result)
        self.assertIn("engine", result["recommend"])

    def test_running_job_becomes_interrupted_after_restart(self):
        state = self.data / "quality-jobs.json"
        state.write_text(json.dumps([{
            "id": "j1", "status": "running", "mode": "image",
            "files": [{"path": "x.png", "name": "x.png", "status": "处理中"}],
        }]), encoding="utf-8")
        fake = SimpleNamespace(ROOT=str(Path(__file__).resolve().parents[1]), DATA=str(self.data),
                               SETTINGS={"output": str(self.data / "out")})
        bridge = QualityBridge(fake)
        self.assertEqual(bridge.jobs[0]["status"], "interrupted")
        self.assertIn("中断", bridge.jobs[0]["message"])

    def test_settings_roundtrip_and_default_output(self):
        out = self.data / "output"
        result = self.bridge.save_settings(str(out))
        self.assertEqual(Path(result["outdir"]), out)
        cfg = json.loads((self.data / "quality-studio" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["outdir"], str(out))

    def test_webm_proxy_rejects_non_api_paths(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            self.bridge.webm_proxy("http://evil.example/x.mp4", "http://127.0.0.1:1")
        with self.assertRaises(HTTPException):
            self.bridge.webm_proxy("/api/quality/webm?src=x", "http://127.0.0.1:1")


class StudioEngineTests(unittest.TestCase):
    def test_legacy_engine_commands_are_well_formed(self):
        from desktop.quality import studio_app
        src = Path("in.png")
        out = Path("out.png")
        cfg = dict(studio_app.DEFAULT_CFG)
        for name in ("waifu2x-converter", "waifu2x-caffe"):
            cfg.update(engine=name, scale=2, noise=1, gpu="-1", tta=False,
                       model="upconv_7_photo", threads="1:2:2")
            cmd, cwd = studio_app.build_image_cmd(cfg, src, out, "png")
            self.assertTrue(str(cmd[0]).endswith((".exe", ".EXE")))
            self.assertIn(str(src), cmd)
            self.assertIn(str(out), cmd)
            self.assertTrue(any(str(x).startswith("--model") for x in cmd))

    def test_engine_specs_cover_merge_engines(self):
        from desktop.quality import studio_app
        for name in ("Real-ESRGAN", "Real-CUGAN", "waifu2x", "SRMD", "RealSR",
                     "Anime4K", "waifu2x-converter", "waifu2x-caffe"):
            self.assertIn(name, studio_app.ENGINE_SPEC)
        self.assertIn("RIFE", studio_app.INTERP_SPEC)


if __name__ == "__main__":
    unittest.main()
