import unittest,json,tempfile
from pathlib import Path
from unittest.mock import patch
from server import campaign as c

class Campaign(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve(strict=True)
        self.p=self.root/'campaign.json'
        self.spec=dict(authorized=True,tasks=[])
        for n in ('a','b'):
            record=dict(task=n+'/task.json',case_id=n,paper='P',operation_id=n)
            path=self.root/record['task']
            path.parent.mkdir()
            path.write_text(json.dumps(record))
            self.spec['tasks'].append(record)
    def test_no_duplicate(self):
        self.spec['tasks']*=2
        with self.assertRaises(ValueError):c.entries(self.p,self.spec)
    def test_no_grant(self):
        self.spec['authorized']=False
        with self.assertRaises(ValueError):c.entries(self.p,self.spec)
    def test_restart(self):
        with patch.object(c,'one',side_effect=lambda p,*_:({'verdict':'PASS','native_state':'CLOSED'},p.parent,None,p)) as f:
            for _ in range(2):self.assertEqual(c.run(self.p,self.spec,True,True),0)
            self.assertEqual(f.call_count,2)
    def test_no_overlap(self):
        with patch.object(c,'one',side_effect=RuntimeError()) as f,patch.object(c,'clear_to_advance',side_effect=[True,False]):
            self.assertEqual(c.run(self.p,self.spec,True,True),2)
            self.assertEqual(f.call_count,1)


    def ledger(self,state="SUBMITTED",child=None,active=0):
        import sqlite3
        from contextlib import closing
        store=self.root/"a"/".paper2simu-local"
        store.mkdir(exist_ok=True)
        row=dict(self.spec["tasks"][0],state=state,job_root_pid=100,active_at_close=active)
        with closing(sqlite3.connect(store/"cases.sqlite3")) as db, db:
            db.execute("create table cases(paper,id,op,data)")
            db.execute("insert into cases values('p','a','a',?)",(json.dumps(row),))
            if child:
                db.execute("create table case_revisions(paper,case_id,data)")
                db.execute("insert into case_revisions values('p','a',?)",
                           (json.dumps(dict(row,state=child)),))

    def test_unresolved_before_restart(self):
        self.ledger()
        with patch.object(c,"one") as f:
            for _ in range(2):
                self.assertEqual(c.run(self.p,self.spec,True,True),2)
                self.assertEqual(c.wf.read(self.root/"campaign-results.json")["state"],"RECONCILE_ACTIVE")
            f.assert_not_called()

    def test_lost_during_dispatch(self):
        def lost(*args):
            self.ledger()
            raise RuntimeError("lost")
        with patch.object(c,"one",side_effect=lost) as f:
            self.assertEqual(c.run(self.p,self.spec,True,True),2)
            self.assertEqual(f.call_count,1)

    def test_revision_on_already_processed_case(self):
        with patch.object(c,"one",side_effect=lambda p,*_:({"verdict":"PASS","native_state":"CLOSED"},p.parent,None,p)):
            self.assertEqual(c.run(self.p,self.spec,True,True),0)
        self.ledger("CLOSED","SAVING")
        with patch.object(c,"one") as f:
            self.assertEqual(c.run(self.p,self.spec,True,True),2)
            f.assert_not_called()

    def test_terminal(self):
        self.ledger("CLOSED","TIMEOUT")
        self.assertTrue(c.clear_to_advance(self.root/"a/task.json"))

    def test_uncertain_count(self):
        self.ledger("CLOSED",active=None)
        self.assertFalse(c.clear_to_advance(self.root/"a/task.json"))

    def test_draft_exclusive(self):
        c.draft(self.p,["b/task.json","a/task.json"])
        spec=c.wf.read(self.p)
        self.assertFalse(spec["authorized"])
        self.assertEqual([x["case_id"] for x in spec["tasks"]],["b","a"])
        with self.assertRaises(FileExistsError):
            c.draft(self.p,["a/task.json"])

    def test_submission_without_ledger(self):
        folder=self.root/"a/.paper2simu-science/k"
        folder.mkdir(parents=True)
        (folder/"submitted.json").write_text("{}")
        self.assertFalse(c.clear_to_advance(self.root/"a/task.json"))

    def test_interrupted_missing_storage(self):
        with patch.object(c,"one",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                c.run(self.p,self.spec,True,True)
        with patch.object(c,"one") as f:
            self.assertEqual(c.run(self.p,self.spec,True,True),2)
            f.assert_not_called()

    def test_preserve_first_failure(self):
        def lost(*args):
            self.ledger()
            raise RuntimeError("original failure")
        with patch.object(c,"one",side_effect=lost):
            for _ in range(2):
                self.assertEqual(c.run(self.p,self.spec,True,True),2)
                self.assertIn("original failure",c.wf.read(self.root/"campaign-results.json")["pending"]["reason"])
