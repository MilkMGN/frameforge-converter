import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from engine import Profile, BUILTINS, build_command, output_path, load_settings, save_settings, convert, find_tools, publish_without_overwrite, timing_options

class SettingsTests(unittest.TestCase):
    def test_lossless_and_crf(self):
        cmd=build_command("ffmpeg","in.mkv","out.mkv",Profile())
        self.assertEqual(cmd[cmd.index("-qp")+1],"0")
        self.assertEqual(cmd[cmd.index("-pix_fmt:V")+1],"+")
        self.assertEqual(cmd[cmd.index("-map")+1],"0")
        self.assertNotIn("-crf",cmd)
        crf=build_command("ffmpeg","in.mkv","out.mkv",Profile(mode="CRF",crf=17))
        self.assertEqual(crf[crf.index("-crf")+1],"17")
        self.assertNotIn("-qp",crf)
        hevc=build_command("ffmpeg","in","out",Profile("H.265 / x265"))
        self.assertIn("lossless=1",hevc)
    def test_timing_detection(self):
        from unittest.mock import patch
        for opts, expected in [('  -fps_mode  set frame rate mode', ['-fps_mode:V','passthrough']), ('  -vsync  video sync', ['-vsync','0'])]:
            with patch('engine.subprocess.run', return_value=subprocess.CompletedProcess([],0,opts,'')):
                self.assertEqual(timing_options('ffmpeg'), expected)
        with patch('engine.subprocess.run', return_value=subprocess.CompletedProcess([],0,'','')):
            with self.assertRaises(RuntimeError): timing_options('ffmpeg')
    def test_remux(self):
        cmd=build_command("ffmpeg","in","out",Profile("Copy / remux"))
        self.assertNotIn("-c:V",cmd)
        self.assertNotIn("-qp",cmd)
    def test_path(self):
        self.assertEqual(output_path(Path("Example (1999).mkv"),Profile()).name,"Example (1999).x264-lossless.mkv")
        self.assertEqual(output_path(Path("foo.mkv"),Profile(mode="CRF",crf=16),"output"),Path("output/foo.x264-crf16.mkv"))
    def test_profile_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"profile.json"
            profiles={"My quality":Profile(mode="CRF",crf=12,speed="slow")}
            save_settings(p,profiles,"ffmpeg","videos")
            settings=load_settings(p)
            self.assertEqual(settings["presets"],profiles)
            self.assertEqual(settings["ffmpeg"],"ffmpeg")
            p.write_text("{")
            self.assertEqual(load_settings(p),{})
    def test_invalid_profile(self):
        with self.assertRaises(ValueError):Profile(crf=55)
        with self.assertRaises(ValueError):Profile(speed="invalid")
        with self.assertRaises(ValueError):Profile(codec="invalid")
    def test_nonoverwrite(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/"a",Path(d)/"b"
            a.write_bytes(b"NEW");b.write_bytes(b"OLD")
            with self.assertRaises(FileExistsError):publish_without_overwrite(a,b)
            self.assertEqual(b.read_bytes(),b"OLD")
            self.assertEqual(a.read_bytes(),b"NEW")

@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
class MediaTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)
        self.ffmpeg,self.probe=find_tools()
        self.source=self.root/"Synthetic clip (test).mkv"
        subs=self.root/"subs.srt"
        subs.write_text("1\n00:00:00,000 --> 00:00:01,000\nTest caption\n",encoding="utf-8")
        meta=self.root/"meta.txt"
        meta.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=Test chapter\n",encoding="utf-8")
        subprocess.run([self.ffmpeg,"-v","error","-y","-f","lavfi","-i","testsrc2=size=96x64:rate=10:duration=1",
                        "-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-i",str(subs),"-f","ffmetadata","-i",str(meta),
                        "-map","0:v","-map","1:a","-map","2:s","-map_chapters","3","-c:v","libx264","-c:a","flac","-c:s","srt","-t","1",str(self.source)],check=True)
    def hashes(self,source,stream):
        return subprocess.check_output([self.ffmpeg,"-v","error","-i",str(source),"-map",stream,"-f","hash","-hash","sha256","-"])
    def test_real_lossless(self):
        before=self.source.read_bytes()
        target=output_path(self.source,Profile())
        progress=[]
        self.assertTrue(convert(self.ffmpeg,self.probe,self.source,target,Profile(),threading.Event(),lambda p,s:progress.append(p)))
        self.assertEqual(progress[-1],100)
        self.assertEqual(self.hashes(self.source,"0:v:0"),self.hashes(target,"0:v:0"))
        self.assertEqual(self.hashes(self.source,"0:a:0"),self.hashes(target,"0:a:0"))
        info=subprocess.check_output([self.probe,"-v","error","-show_streams","-show_chapters","-of","json",str(target)])
        import json
        report=json.loads(info)
        self.assertEqual([s["codec_name"] for s in report["streams"]],["h264","flac","subrip"])
        self.assertEqual(report["chapters"][0]["tags"]["title"],"Test chapter")
        self.assertEqual(self.source.read_bytes(),before)
        with self.assertRaises(FileExistsError):convert(self.ffmpeg,self.probe,self.source,target,Profile(),threading.Event())
    def test_real_crf(self):
        profile=Profile(mode="CRF",crf=20,speed="ultrafast")
        target=output_path(self.source,profile)
        self.assertTrue(convert(self.ffmpeg,self.probe,self.source,target,profile,threading.Event()))
        self.assertTrue(target.is_file())
    def test_cancel_before_start(self):
        event=threading.Event();event.set()
        target=output_path(self.source,Profile())
        self.assertFalse(convert(self.ffmpeg,self.probe,self.source,target,Profile(),event))
        self.assertFalse(target.exists())
    def test_cancel_active(self):
        event=threading.Event()
        target=output_path(self.source,Profile())
        self.assertFalse(convert(self.ffmpeg,self.probe,self.source,target,Profile(),event,on_log=lambda line:event.set()))
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob(".frameforge-*")),[])

if __name__=="__main__":unittest.main()
