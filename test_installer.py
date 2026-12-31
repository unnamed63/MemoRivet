import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import installer as inst

ROOT=Path(__file__).parent
EXE=ROOT/"MemoRivet-Setup.exe"

class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="memorivet-pilot-")
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.src=self.root/"source"
        self.src.mkdir()
        self.db=self.root/"memory.sqlite3"
    def run_setup(self,*args,stdin=None,exe=False):
        command=[str(EXE)] if exe and EXE.exists() and os.name=="nt" else [sys.executable,str(ROOT/"installer.py")]
        return subprocess.run(command+["--lang","en"]+list(map(str,args)),input=stdin,text=True,encoding="utf-8",
                              errors="replace",capture_output=True,timeout=45)
    def rows(self,db=None):
        with contextlib.closing(sqlite3.connect(db or self.db)) as c:
            self.assertEqual(c.execute("pragma integrity_check").fetchone()[0],"ok")
            return c.execute("select project, title,body from notes order by title").fetchall()
    def test_preview_cancel_auto_and_duplicate(self):
        (self.src/"project A.md").write_text("Alpha memory",encoding="utf-8")
        (self.src/"project B.md").write_text("Beta memory",encoding="utf-8")
        (self.src/"credentials.md").write_text("SHOULD NOT READ",encoding="utf-8")
        (self.src/"risky.md").write_text("password=example123",encoding="utf-8")
        args=["--source",self.src,"--db",self.db,"--no-install"]
        preview=self.run_setup(*args,"--preview",exe=True)
        self.assertEqual(preview.returncode,0,preview.stderr)
        self.assertIn("3 candidate",preview.stdout)
        self.assertFalse(self.db.exists())
        cancel=self.run_setup(*args,stdin="CANCEL\n",exe=True)
        self.assertEqual(cancel.returncode,0,cancel.stderr)
        self.assertFalse(self.db.exists())
        result=self.run_setup(*args,"--apply",exe=True)
        self.assertEqual(result.returncode,0,(result.stdout,result.stderr))
        self.assertEqual(len(self.rows()),2)
        self.assertIn('"skipped": 1',result.stdout)
        again=self.run_setup(*args,"--apply",exe=True)
        self.assertEqual(again.returncode,0,again.stderr)
        self.assertIn('"duplicates": 2',again.stdout)
        self.assertEqual(len(self.rows()),2)
        self.assertEqual(len(list(self.root.glob("memory-before-import-*.sqlite3"))),1)
    def test_manual(self):
        (self.src/"a.md").write_text("Alpha",encoding="utf-8")
        (self.src/"b.md").write_text("Beta",encoding="utf-8")
        result=self.run_setup("--source",self.src,"--db",self.db,"--no-install","--mode","manual",
                              stdin="2\nIMPORT\n",exe=True)
        self.assertEqual(result.returncode,0,(result.stdout,result.stderr))
        self.assertEqual([r[2] for r in self.rows()],["Beta"])
    def test_history_separate_visible(self):
        h=self.root/"history.sqlite3"
        export=self.src/"conversations.json"
        def m(role,body,**opts):
            return {"message":{"author":{"role":role},"content":{"content_type":"text","parts":[body]},**opts}}
        export.write_text(json.dumps([{"title":"Test","mapping":{"a":m("user","alpha",id="1"),
                "b":m("assistant","beta",id="2"),"c":m("system","hidden"),
                "d":m("assistant","reasoning",channel="analysis"),
                "e":m("assistant","secret context",metadata={"is_visually_hidden_from_conversation":True}),
                "f":m("user","password=example123"),"g":m("tool","private tool result")}}]),encoding="utf-8")
        result=self.run_setup("--source",export,"--db",h,"--history","--no-install","--apply",exe=True)
        self.assertEqual(result.returncode,0,(result.stdout,result.stderr))
        self.assertFalse(self.db.exists())
        self.assertEqual({r[2] for r in self.rows(h)},{"alpha","beta"})
    def test_codex_and_claude_events(self):
        p=self.src/"events.jsonl"
        events=[{"type":"event_msg","payload":{"type":"user_message","message":"alpha"}},
                {"type":"event_msg","payload":{"type":"agent_message","message":"beta"}},
                {"type":"response_item","payload":{"type":"message","role":"user","content":"hidden context"}},
                {"type":"event_msg","payload":{"type":"agent_reasoning","message":"hidden reasoning"}},
                {"type":"event_msg","payload":{"type":"user_message","message":"<environment_context>private metadata</environment_context>"}},
                {"type":"user","isMeta":True,"message":{"role":"user","content":"hidden metadata"}},
                {"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"gamma"},
                  {"type":"thinking","text":"hidden thinking"}]}}]
        p.write_text("\n".join(map(json.dumps,events)),encoding="utf-8")
        h=self.root/"history.sqlite3"
        result=self.run_setup("--source",p,"--db",h,"--history","--no-install","--apply")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual({r[2] for r in self.rows(h)},{"alpha","beta","gamma"})
    def test_malformed_file_rolls_back(self):
        p=self.src/"notes.json"
        p.write_text(json.dumps({"notes":[{"project":"demo","title":"Test","body":"valid"},
                                         {"project":"demo"}]}),encoding="utf-8")
        result=self.run_setup("--source",self.src,"--db",self.db,"--no-install","--apply")
        self.assertEqual(result.returncode,1)
        self.assertEqual(self.rows(),[])
    def test_install_directory_and_no_overwrite(self):
        target=self.root/"installed"
        p=self.src/"one.md";p.write_text("demo",encoding="utf-8")
        result=self.run_setup("--source",self.src,"--db",self.db,"--install-dir",target,"--apply")
        self.assertEqual(result.returncode,0,(result.stdout,result.stderr))
        self.assertEqual((target/"memorivet.py").read_bytes(),(ROOT/"memorivet.py").read_bytes())
        (target/"memorivet.py").write_text("unchanged",encoding="utf-8")
        result=self.run_setup("--source",self.src,"--db",self.db,"--install-dir",target,"--apply")
        self.assertEqual(result.returncode,2)
        self.assertEqual((target/"memorivet.py").read_text(encoding="utf-8"),"unchanged")
    def test_database_separation(self):
        p=self.src/"one.md";p.write_text("demo",encoding="utf-8")
        args=["--source",self.src,"--db",self.db,"--no-install","--apply"]
        self.assertEqual(self.run_setup(*args).returncode,0)
        h=self.src/"events.jsonl"
        h.write_text(json.dumps({"type":"event_msg","payload":{"type":"user_message","message":"hello"}}),encoding="utf-8")
        result=self.run_setup("--source",h,"--history","--db",self.db,"--no-install","--apply")
        self.assertEqual(result.returncode,2)
        self.assertEqual([r[2] for r in self.rows()],["demo"])
        other=self.root/"history.sqlite3"
        self.assertEqual(self.run_setup("--source",h,"--history","--db",other,"--no-install","--apply").returncode,0)
        self.assertEqual(self.run_setup("--source",p,"--db",other,"--no-install","--apply").returncode,2)
        self.assertEqual([r[2] for r in self.rows(other)],["hello"])

    def test_long_note_and_russian_path(self):
        p=self.src/"\u0442\u0435\u0441\u0442 \u043f\u0430\u043c\u044f\u0442\u0438.md"
        text="\u0430"*12000
        p.write_text(text,encoding="utf-8")
        result=self.run_setup("--source",p,"--db",self.db,"--no-install","--apply",exe=True)
        self.assertEqual(result.returncode,0,(result.stdout,result.stderr))
        self.assertEqual(sum(len(x[2]) for x in self.rows()),12000)
    def test_ansi_redirected_console(self):
        p=self.src/"тест.md"
        p.write_text("demo",encoding="utf-8")
        env=dict(os.environ,PYTHONIOENCODING="cp1252")
        result=subprocess.run([sys.executable,str(ROOT/"installer.py"),"--source",str(p),
                               "--db",str(self.db),"--no-install","--apply"],
                              env=env,capture_output=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("тест".encode("utf-8"),result.stdout)
        self.assertEqual([r[2] for r in self.rows()],["demo"])
    def test_default_discovery(self):
        home=self.root/"synthetic-home"
        for root in [home/"MemoRivet-import",home/".codex"/"memories",home/".claude"/"projects"/"demo"/"memory"]:
            root.mkdir(parents=True)
            (root/"a.md").write_text("memory",encoding="utf-8")
        self.assertEqual(len(inst.scan(inst.defaults(home))),3)

if __name__=="__main__":
    unittest.main(verbosity=2)
