import os, unittest, tempfile
from pathlib import Path
import tkinter as tk
from app import App
from engine import Profile

class QueueTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root=tk.Tk()
        except tk.TclError:
            self.skipTest("GUI display unavailable")
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.app=App(self.root)
        self.app.folder.set("")
    def test_queue_editing(self):
        a=self.app
        one=a.add_job(Path("First (1).mkv"),Profile())
        two=a.add_job(Path("Second.mkv"),Profile(mode="CRF",crf=22))
        self.assertEqual(a.jobs[one].profile.mode,"Lossless")
        self.assertIsNone(a.add_job(Path("First (1).mkv"),Profile()))
        a.tree.selection_set(two);a.move(-1)
        self.assertEqual(a.tree.get_children(),(two,one))
        a.codec.set("H.264 / x264");a.mode.set("CRF");a.crf.set(15);a.speed.set("slow")
        a.apply_profile()
        self.assertEqual(a.jobs[two].profile.crf,15)
        self.assertEqual(a.jobs[one].profile.mode,"Lossless")
        a.jobs[two].status="Failed";a.retry();self.assertEqual(a.jobs[two].status,"Queued")
        a.remove();self.assertNotIn(two,a.jobs)
    def test_pause_cancel(self):
        a=self.app;a.running=True;a.active="fake";a.pause()
        self.assertFalse(a.running)
        a.running=True;a.stop()
        self.assertFalse(a.running);self.assertTrue(a.cancel.is_set())
