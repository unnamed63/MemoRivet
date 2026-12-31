import concurrent.futures
import contextlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import memorivet as brain

class MemoRivetTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"test.sqlite"
    def tearDown(self):
        self.temp.cleanup()
    def test_roundtrip(self):
        with brain.db(self.path) as c:
            r=brain.remember(c,"demo-project","Калибровка датчика","Проверить диапазон измерений","sensor calibration","test")
            self.assertFalse(r["duplicate"])
            self.assertTrue(brain.remember(c,"demo-project","Калибровка датчика","Проверить диапазон измерений","sensor calibration","test")["duplicate"])
            self.assertEqual(brain.recall(c,"диапазон","demo-project")[0]["id"],r["id"])
            self.assertEqual(brain.recall(c,"диапазон","other"),[])
            self.assertEqual(brain.fetch(c,r["id"])["body"],"Проверить диапазон измерений")
            self.assertEqual(brain.projects(c)[0]["count"],1)
    def test_revise(self):
        with brain.db(self.path) as c:
            r=brain.remember(c,"project","Старая","старый текст","","test")
            brain.revise(c,r["id"],"Новая","современный результат","","next")
            self.assertEqual(brain.recall(c,"старый"),[])
            self.assertEqual(brain.recall(c,"современ")[0]["id"],r["id"])
            self.assertEqual(c.execute("select count(*) from revisions").fetchone()[0],1)
    def test_secret_and_invalid(self):
        with brain.db(self.path) as c:
            for kw in [{"body":"pass"+"word="+"example"*2},{"project":"../bad"},{"body":"z"*6001},{"body":"a\x00b"}]:
                args={"project":"p","title":"t","body":"b","source":"s"};args.update(kw)
                with self.assertRaises(ValueError): brain.remember(c,**args)
            with self.assertRaises(ValueError): brain.recall(c,"",limit=100)
            self.assertEqual(brain.projects(c),[])
    def test_query_escape(self):
        with brain.db(self.path) as c:
            brain.remember(c,"project","Тест","Нормальный текст","","test")
            self.assertEqual(len(brain.recall(c,'"Нормаль* OR ) --')),1)
            self.assertEqual(len(brain.recall(c,"x' ); DROP TABLE notes; --")),0)
            self.assertEqual(brain.projects(c)[0]["count"],1)
    def test_tool_argument_types(self):
        with brain.db(self.path) as c:
            for args in ({"query":123},{"query":"test","limit":"5"},{"query":"test","limit":True},{"query":"test","project":None}):
                with self.assertRaises(ValueError): brain.call_tool(c,"recall",args)
    def test_mcp_wire(self):
        requests=[{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"tester","version":"1"}}},
                  {"jsonrpc":"2.0","method":"notifications/initialized"},
                  {"jsonrpc":"2.0","id":2,"method":"tools/list"},
                  {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"remember","arguments":{"project":"mcp","title":"Ёж","body":"Проверка кириллицы","source":"test"}}},
                  {"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"recall","arguments":{"query":"кириллиц","project":"mcp"}}},
                  {"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"remember","arguments":{"project":"mcp","title":"test","body":"test","source":"test","extra":"rejected"}}},
                  {"jsonrpc":"2.0","id":6,"method":"unknown"}]
        p=subprocess.run([sys.executable,str(Path(brain.__file__)),"--db",str(self.path),"mcp"],input=("\n".join(json.dumps(x) for x in requests)+"\n").encode(),
                        capture_output=True,timeout=20,check=True)
        rs=[json.loads(line) for line in p.stdout.splitlines()]
        self.assertEqual([x["id"] for x in rs],[1,2,3,4,5,6])
        self.assertEqual(len(rs[1]["result"]["tools"]),4)
        match=json.loads(rs[3]["result"]["content"][0]["text"])[0]
        self.assertEqual(match["title"],"Ёж")
        self.assertTrue(rs[4]["result"]["isError"])
        self.assertEqual(rs[5]["error"]["code"],-32601)
    def test_backup_export(self):
        with brain.db(self.path) as c:
            brain.remember(c,"p","name","note","","test")
        with brain.db(self.path) as c:
            target=self.path.with_name("backup.sqlite")
            brain.backup(c,target)
            with self.assertRaises(FileExistsError): brain.backup(c,target)
            folder=self.path.with_name("export"); brain.export(c,folder)
            self.assertEqual(json.loads((folder/"notes.json").read_text(encoding="utf-8"))["notes"][0]["body"],"note")
        with contextlib.closing(sqlite3.connect(target)) as copy:
            self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(copy.execute("SELECT COUNT(*) FROM notes").fetchone()[0],1)
    def test_export_html_escapes_note(self):
        with brain.db(self.path) as c:
            brain.remember(c,"p","<script>test</script>","<img src=x onerror=alert(1)>","","test")
            folder=self.path.with_name("html-export");brain.export(c,folder)
            raw=(folder/"dashboard.html").read_text(encoding="utf-8")
            self.assertNotIn("<script>test</script>",raw)
            self.assertNotIn("<img src=x onerror=alert(1)>",raw)
            self.assertIn("&lt;img",raw)
    def test_default_db_outside_source(self):
        self.assertEqual(brain.DEFAULT_DB,Path.home()/".memorivet"/"memory.sqlite3")
    def test_concurrent(self):
        with brain.db(self.path): pass
        def put(i):
            with brain.db(self.path) as c:
                brain.remember(c,"p",f"title {i}",f"test {i}","","test")
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(put,range(16)))
        with brain.db(self.path) as c:
            self.assertEqual(brain.projects(c)[0]["count"],16)
if __name__=="__main__": unittest.main(verbosity=2)
