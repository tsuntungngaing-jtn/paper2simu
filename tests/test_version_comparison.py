"""Ordinary R7 CLI with an expired historical point and synthetic Windows Jobs."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile

import test_case_revision as fx
from server import case_flow, local_cases as local, science_workflow as wf
from server import version_comparison as vc


@unittest.skipUnless(os.name == "nt", "Windows synthetic Job")
class Compare(unittest.TestCase):
    def setUp(self):
        r = self.r = fx.Revisions()
        r.setUp()
        self.addCleanup(r.doCleanups)
        self.fluent=self._testMethodName.startswith("test_numerical_") or self._testMethodName in (
            "test_legacy_sibling","test_fyp_compare","test_fyp_compare_mcp")
        if self.fluent:
            r.f.write(dict(r.f.plan,case_id="P008"))
        r.baseline(not self.fluent)
        r.adjust(-5)
        self.root = r.f.root
        self.home = self.root / vc.HOME
        (self.home/"authorizations").mkdir(parents=True)
        self.original = dict(r.base)
        self.archive = self.root/"selected.zip"
        source = Path(__file__).resolve().parents[1]
        with zipfile.ZipFile(self.archive,"w") as z:
            for d in ("server","scripts"):
                for p in (source/d).rglob("*.py"):
                    z.write(p,"paper2simu/"+p.relative_to(source).as_posix())
            for name in ("paper2simu/SKILL.md","RELEASE_MANIFEST.json"):
                z.write(source/name,"paper2simu/"+name)
        if os.environ.get("P2S_TEST_ZIP"):
            self.archive.write_bytes(Path(os.environ["P2S_TEST_ZIP"]).read_bytes())
        self.prepare("r7-p008")

    def prepare(self,exp):
        d = self.folder = self.home/exp
        d.mkdir()
        self.task = d/"science.json"
        self.plan = d/"plan.json"
        self.auth = self.home/"authorizations"/(exp+".json")
        (d/"paper.txt").write_text("Synthetic P008 drawing and table")
        asset = self.asset = d/("new.cas.h5" if self.fluent else "recipe.java")
        asset.write_bytes(b"fresh paper build "+exp.encode())
        key = dict(paper="paper",case_id="P008",operation_id="p008")
        plan = dict(key,experiment_id=exp,recipe=asset.name,origin="NEW_FROM_PAPER",
                    case_sha256=local.fr._hash(asset),root="fixture-root")
        if self.fluent:
            plan=dict({**self.r.f.plan,**key},experiment_id=exp,origin="NEW_FROM_PAPER",
                      case_sha256=local.fr._hash(asset))
        self.plan.write_text(json.dumps(plan))
        metric = dict(mean_temperature_K=dict(reference=300,definition="mean",unit="K",source="T1"))
        if self.fluent:
            metric["bulk"]=metric.pop("mean_temperature_K")
        ref = dict(round_id="R7",authorization_ref="explicit synthetic comparison only",
                   built_sha256=local.fr._hash(asset),paper_sha256=local.fr._hash(d/"paper.txt"),
                   version_sha256=local.fr._hash(self.archive))
        grant = dict(ref,authorized=True,independent_version_experiment=True,experiment_id=exp,
                     cases=[key],pair_key=["paper","p008"],metrics_sha256=wf.digest(metric),
                     parent=vc._parent_key(self.original))
        self.auth.write_text(json.dumps(grant))
        doc = dict(key,plan="plan.json",paper_file="paper.txt",metrics=metric,
                   round_evidence=dict(ref,case_source="p1",metrics_source="T1",
                                       package=str(self.archive),selection="../authorizations/"+self.auth.name),
                   inputs=dict(x=dict(options=[dict(kind="reported",value=1,source="p1")])),
                   model=dict(required=["wall"],built=dict(wall="new")),physics=dict(wall="flux"))
        self.task.write_text(json.dumps(doc))

    def cli(self):
        output=subprocess.run([sys.executable,"-I","-B","-X","utf8",
            str(fx.fixtures.ROOT/"scripts/case_flow.py"),"compare",str(self.task)],
            capture_output=True,text=True,encoding="utf8",timeout=15)
        return output.returncode,json.loads(output.stdout)

    def start(self):
        with patch.object(local,"command",return_value=self.r.cmd) as launch:
            result=case_flow.run("compare",self.task,True)
            self.assertEqual(result["state"],"CLOSED",result)
            self.assertEqual(result["new_submissions"],1)
            self.assertEqual(result["deadline_ns"]-result["first_submit_ns"],local.FOUR_HOURS_NS)
            self.assertGreater(result["first_submit_ns"],self.original["deadline_ns"])
            launch.assert_called_once()
        return result

    def test_cli(self):
        code,receipt=self.cli()
        self.assertEqual(code,0,receipt)
        self.assertIsNone(receipt["first_submit_ns"])
        self.assertFalse(vc._ledger(self.folder).exists())
        self.assertEqual(case_flow.run("revise",self.r.task,True)["state"],"EXPIRED")
        with self.assertRaises(ValueError):
            case_flow.run("new",self.r.task)
        with self.assertRaises(ValueError):
            local.run(self.plan)
        first=self.start()
        self.assertEqual(case_flow.run("resume",self.task)["deadline_ns"],first["deadline_ns"])
        code,receipt=self.cli()
        self.assertEqual(receipt["state"],"REPLAY")
        self.assertEqual(receipt["new_submissions"],0)
        self.assertEqual(receipt["deadline_ns"],first["deadline_ns"])
        with sqlite3.connect(self.r.db) as db:
            self.assertEqual(json.loads(db.execute("select data from cases").fetchone()[0]),self.original)
        self.prepare("new-label")
        with self.assertRaisesRegex(ValueError,"duplicate"):
            case_flow.run("compare",self.task,True)

    def frozen(self):
        doc=wf.read(self.task)
        manifest=self.folder/"fyp.json"
        case=dict(case_id=doc["case_id"],operation_id=doc["operation_id"],
                  reference=dict(case_id=doc["case_id"],source="fixture",
                                 metrics_sha256=wf.digest(doc["metrics"])))
        manifest.write_text(json.dumps(dict(paper=doc["paper"],cases={self.task.name:case})))
        return manifest

    def test_fyp_compare(self):
        import contextlib, io
        from server import fyp
        self.frozen()
        def execute():
            buf=io.StringIO()
            with contextlib.redirect_stdout(buf):
                code=case_flow.main(["compare",str(self.task),"--execute"])
            return code,json.loads(buf.getvalue())
        with patch.object(local,"command",return_value=self.r.cmd) as launch:
            self.assertEqual(self.cli()[1]["state"],"COMPARISON_READY")
            with self.assertRaisesRegex(ValueError,"require compare"):
                fyp.dispatch(case_flow.run,"new",self.task,True,None)
            grant=wf.read(self.auth)
            self.auth.write_text(json.dumps(dict(grant,authorized=False)))
            self.assertEqual(execute()[0],2)
            launch.assert_not_called()
            self.assertFalse(vc._ledger(self.folder).exists())
            self.auth.write_text(json.dumps(grant))
            code,out=execute()
            self.assertNotEqual(code,2,out)
            self.assertEqual(out["native"]["new_submissions"],1)
            self.assertEqual(out["native"]["state"],"CLOSED")
            self.assertEqual(out["case"]["deadline_ns"]-out["case"]["first_submit_ns"],local.FOUR_HOURS_NS)
            code,replay=execute()
            if out["case"]["complete"]:
                self.assertIn("no resubmission",replay["error"])
            else:
                self.assertEqual(replay["native"]["new_submissions"],0,replay)
                self.assertEqual(replay["case"]["deadline_ns"],out["case"]["deadline_ns"])
            launch.assert_called_once()

    def test_fyp_compare_mcp(self):
        self.managed_comparison(False)

    def test_numerical_mcp(self):
        self.managed_comparison(True)

    def test_numerical_veto(self):
        self.managed_comparison("veto")

    def test_numerical_no_axis(self):
        self.managed_comparison("no-axis")

    def test_numerical_budget(self):
        self.managed_comparison("budget")

    def test_numerical_omitted_plan(self):
        self.managed_comparison("omitted")

    def managed_comparison(self,verify):
        import asyncio
        from server import managed_workflow as m, study_stop
        from test_improve_case import Loop
        t=Loop()
        t.setUp()
        self.addCleanup(t.doCleanups)
        doc=wf.read(self.task)
        for key in ("inputs","metrics","diagnosis","revision","improvement"):
            doc[key]=t.doc[key]
        doc["metrics"]["bulk"]=doc["metrics"].pop("mean_temperature_K")
        doc["improvement"]["trial_policy"]="response-v1"
        doc["ordinary_recovery"]=True
        doc["revision"]["stop_receipt"]="stop-drill/stop.json"
        pool=doc["improvement"]["prepared"]=[]
        for index,point in enumerate((0.2,0.8)):
            candidate=self.folder/f"candidate{index}.cas.h5"
            candidate.write_bytes(b"new" if index==0 else b"other")
            pool.append(dict(point={"r":point},case=candidate.name,sha256=local.fr._hash(candidate),
                             source="fixture",origin="NEW_FROM_PAPER",parent_sha256=local.fr._hash(self.asset)))
        if verify:
            from test_numerical_verification import slab
            cfg=doc["improvement"]
            cfg["corrections"]=[dict({k:v for k,v in c.items() if k!="point"},domain="numerics")
                                for c in reversed(cfg.pop("prepared"))]
            p=doc["numerical_verification"]=slab(local.fr._hash(self.asset),*[c["sha256"] for c in pool])
            self.plan.write_text(json.dumps(dict(wf.read(self.plan),reports=["bulk",*p["signals"]])))
            p["experiments"]={c["sha256"]:dict(hypothesis="coarse grid",alternative="wall report",
                prediction="signed residual falls",falsifier="residual unchanged or larger",
                review="synthetic review",source="synthetic grid study",axis="space",veto=i!=0,addresses="balance/power")
                for i,c in enumerate(pool)}
            if verify=="veto":
                p["veto"]=True
            if verify=="no-axis":
                cfg["max_revisions"]=0
            if verify=="omitted":
                doc.pop("numerical_verification")
                doc["trial_policy"]="response-v1"
            if verify=="budget":
                cfg["trial_costs"]={c["sha256"]:dict(elapsed_s=14400,source="synthetic cost",
                    prediction="recover signed balance",falsifier="residual unchanged") for c in pool}
        self.task.write_text(json.dumps(doc))
        self.auth.write_text(json.dumps(dict(wf.read(self.auth),metrics_sha256=wf.digest(doc["metrics"]))))
        self.frozen()
        def drill(path):
            base,=local.run(self.plan,status=True)
            folder=self.folder/"stop-drill"
            folder.mkdir()
            fx.synthetic_stop(folder,base,wf.read(self.r.proof))
            (folder/"proof.json").rename(folder/"stop.json")
        script = fx.fixtures.FLUENT.replace(
            "session.rp_vars.return_value=12",
            """session.rp_vars.side_effect=[0,3] if sys.argv[2]=="solve" else [3,3]
def register(cb):
    session.settings.solution.run_calculation.iterate.side_effect=lambda **kwargs: cb("! 3 solution is converged")
    return 1
session.transcript.register_callback.side_effect=register""",
        ).replace(
            '{"bulk":[298]}',
            '{"bulk":[100 if Path("current.cas.h5").read_bytes()==b"new" else 150]}',
        )
        if verify:
            script=script.replace('{"bulk":[100 if Path("current.cas.h5").read_bytes()==b"new" else 150]}',
                '{"bulk":[100.02 if Path("current.cas.h5").read_bytes()==b"new" else 100],"setpoint":[90],"wall":[90],"left":[10 if Path("current.cas.h5").read_bytes()==b"new" else 12],"right":[-10]}')
        cmd=[sys.executable,"-I","-B","-c",script,str(fx.fixtures.ROOT),"solve",script]
        with (patch.object(m,"boot_marker",return_value=dict(record=1,started_ns=1)),
              patch.object(study_stop,"ensure",drill),
              patch.object(local,"command",return_value=cmd) as launch):
            wf.run(self.task,False,True)
            file=self.root/"host.json"
            key=m.prepare(self.task,file,drill=True)
            service=m.Service(file,key)
            self.addCleanup(service.disconnect)
            api=m.create(service)
            args=dict(operation_id="p008",enrollment_sha256=key)
            self.assertIn("QUEUED_ONLY",str(asyncio.run(api.call_tool("workflow_run",args))))
            result=service.future.result(timeout=80)
            if isinstance(verify,str):
                rows=m.campaign.ledger_rows(self.task)
                self.assertEqual(len(rows),1,str(result)[:800])
                self.assertFalse(result["scientific_pass"])
                self.assertFalse(result["case"]["complete"])
                self.assertEqual(result["case"]["verification"]["paper_scores"]["bulk"]["status"],"PASS")
                self.assertEqual(result["native"]["state"],{"veto":"DIAGNOSE","budget":"INSUFFICIENT_TIME","omitted":"DIAGNOSE",
                    "no-axis":"DIAGNOSE_ONLY"}[verify])
                calls=launch.call_count
                asyncio.run(api.call_tool("workflow_status",args))
                self.assertEqual(launch.call_count,calls)
                self.assertEqual(rows,m.campaign.ledger_rows(self.task))
                return
            if verify:
                self.assertEqual(result["state"],"CONDITIONAL_PASS",str(result)[-2500:])
                first,last=result["case"]["rounds"]
                self.assertEqual(first["scores"]["bulk"]["status"],"PASS")
                self.assertEqual(first["verification"]["status"],"CONFLICT")
                self.assertEqual(last["verification"]["status"],"SUPPORTED")
                self.assertEqual(last["asset"],pool[0]["sha256"])
                self.assertEqual(first["decision"],"REVERT")
                from server.next_review import archive
                replay=archive(self.task)
                self.assertEqual(replay["retained"],last["asset"])
                self.assertEqual([t["decision"] for t in replay["attempts"]],["REVERT","KEEP"])
                self.assertFalse(replay["execution_authorized"])
                from server.numerical_verification import archive_matches
                base,child=m.campaign.ledger_rows(self.task)
                self.assertFalse(archive_matches(doc,base,[],dict(first["verification"],status="SUPPORTED")))
                p["balances"]["power"]["budget"]["absolute"]=5
                self.assertFalse(archive_matches(doc,base,[child],last["verification"]))
            self.assertEqual(result["state"],"CONDITIONAL_PASS",str(result)[:1200])
            rows=m.campaign.ledger_rows(self.task)
            self.assertGreater(len(rows),1)
            self.assertTrue(all(r["deadline_ns"]==rows[0]["deadline_ns"] and
                                r["workflow_owner"]==key and r["active_at_close"]==0 for r in rows))
            self.assertTrue(result["case"]["complete"])
            self.assertEqual(result["case"]["rounds"][-1]["decision"],"KEEP")
            self.assertEqual(result["case"]["owner"],key)
            self.assertTrue(result["workflow_complete"])
            self.assertTrue(all(r["terminal_sha256"] for r in rows))
            from scripts import managed_queue
            # A fresh stdio host reads the sealed result, never the simulated
            # vendor command from this process. It must not issue a second Job.
            self.assertEqual(asyncio.run(managed_queue.supervise([(file,key)],once=True)),0)
            calls=launch.call_count
            asyncio.run(api.call_tool("workflow_status",args))
            asyncio.run(api.call_tool("workflow_run",args))
            service.future.result(timeout=30)
            self.assertEqual(launch.call_count,calls)
            self.assertEqual(rows,m.campaign.ledger_rows(self.task))

    def test_bound(self):
        original=wf.read(self.auth)
        for k,v in dict(independent_version_experiment=False,authorized=False,
                        parent={},pair_key=["paper","wrong"],metrics_sha256="bad",
                        authorization_ref="different",built_sha256="bad",experiment_id="other").items():
            with self.subTest(k=k),self.assertRaises(ValueError):
                self.auth.write_text(json.dumps(dict(original,**{k:v})))
                case_flow.run("compare",self.task)
        self.auth.write_text(json.dumps(original))
        self.archive.write_bytes(b"different")
        self.assertEqual(self.cli()[0],2)

    def test_old_input(self):
        self.asset.write_bytes(b"test double only")
        h=local.fr._hash(self.asset)
        self.assertEqual(h,self.original["input_sha256"])
        for path,k in [(self.task,"round_evidence"),(self.auth,None),(self.plan,None)]:
            row=wf.read(path)
            (row[k] if k else row)["case_sha256" if path==self.plan else "built_sha256"]=h
            path.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError,"reused"):
            case_flow.run("compare",self.task)

    def test_owner(self):
        with vc._mutex(self.home, local.selected(self.plan)[0]):
            self.assertEqual(self.cli()[0],2)
            with self.assertRaises(sqlite3.OperationalError):
                case_flow.run("revise",self.r.task,True)
        with sqlite3.connect(self.r.db) as db:
            db.execute("update cases set data=?",(json.dumps(dict(self.original,state="SUBMITTED")),))
        code,result=self.cli()
        self.assertEqual(code,2)
        self.assertIn("baseline, state=SUBMITTED",result["error"])
        self.assertIn(str(self.original["deadline_ns"]),result["error"])
        self.assertIn("missing=terminal_state",result["error"])

    def test_simultaneous(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        entered, done = threading.Event(), threading.Event()
        def hold(*args):
            entered.set()
            if not done.wait(10):
                raise RuntimeError("fixture timeout")
            return self.r.cmd
        with patch.object(local,"command",side_effect=hold) as launch, ThreadPoolExecutor(1) as pool:
            first=pool.submit(case_flow.run,"compare",self.task,True)
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.cli()[0],2)
                with self.assertRaises(sqlite3.OperationalError):
                    case_flow.run("compare",self.task,True)
            finally:
                done.set()
            self.assertEqual(first.result()["new_submissions"],1)
            launch.assert_called_once()

    def test_revision(self):
        first=self.start()
        base=local.run(self.plan,True)[0]
        proof=wf.read(self.r.proof)
        fx.synthetic_stop(self.folder,base,proof)
        new=self.folder/"child.java"
        new.write_bytes(b"correction from paper")
        task=self.folder/"child.json"
        stamp=local.fr._hash(new)
        (self.folder/"child-plan.json").write_text(json.dumps(
            dict(wf.read(self.plan),recipe=new.name,case_sha256=stamp)))
        task.write_text(json.dumps(dict(wf.read(self.task),plan="child-plan.json",
            revision=dict(authorized=True,reason="synthetic correction",parent_sha256=base["input_sha256"],
                          input_sha256=stamp,stop_receipt="proof.json"))))
        with patch.object(local,"command",return_value=self.r.cmd) as launch:
            r=case_flow.run("revise",task,True)
            self.assertEqual(r["state"],"CLOSED",r)
            self.assertEqual(r["deadline_ns"],first["deadline_ns"])
            self.assertEqual(case_flow.run("revise",task,True)["new_submissions"],0)
            launch.assert_called_once()
        with patch("server.case_revision.time.time_ns",return_value=first["deadline_ns"]):
            new.write_bytes(b"new point after deadline")
            pl=self.folder/"child-plan.json"
            pl.write_text(json.dumps(dict(wf.read(pl),case_sha256=local.fr._hash(new))))
            self.assertEqual(case_flow.run("revise",task,True)["state"],"EXPIRED")

    def test_legacy_sibling(self):
        import time
        from server import legacy_pair as legacy
        root=self.home/"old"
        run=root/".paper2simu-local"/"run-synthetic"
        run.mkdir(parents=True)
        plan,=local.selected(self.plan)
        asset=run/"current.cas.h5"
        asset.write_bytes(b"historical")
        old=dict(plan,experiment_id="old",case_sha256=local.fr._hash(asset))
        staged=dict(old,case=str(root/old["case"]),round=1)
        ready=dict(pid=77,version="Ansys Fluent 2024 R2")
        end=self.original["deadline_ns"]
        row=dict(self.original,state="SUBMITTED",folder=str(run),ready=ready,
                 input_sha256=old["case_sha256"],plan_sha256=local.fr.content_digest(old))
        for k in ("guard","finished_ns","terminal_sha256","exit_code","active_at_close","workflow_boot",
                  "saved","readback","returned"):
            row.pop(k,None)
        release=dict(operation_id=row["operation_id"],deadline_ns=end)
        for name,obj in (("release",release),("ready",ready),("plan",staged)):
            (run/(name+".json")).write_text(json.dumps(obj))
        (run/"fluent-x.trn").write_bytes(
            f'Current Directory: "{run}"\nHost spawning Node 0 on machine "NODE" (win64).'.encode())
        with sqlite3.connect(vc._ledger(root)) as db:
            db.execute("CREATE TABLE cases(paper TEXT,id TEXT,op TEXT,data TEXT,PRIMARY KEY(paper,id))")
            local.store(db,old,row)
        reg=self.home/"registry"/vc._pair(plan)
        reg.mkdir(parents=True)
        record=dict(experiment_id="old",parent=vc._parent_key(self.original),built_sha256=row["input_sha256"],round_id="old",
                    code_sha256="1"*64,version_sha256="0"*64,identity=list(local.identity(old)),
                    snapshot=dict(plan_sha256=wf.digest(old)))
        (reg/"old.json").write_text(json.dumps(record))
        time.sleep(.03)
        stamp=time.time_ns()
        boot=dict(record=2,started_ns=stamp)
        before=vc._ledger(root).read_bytes()
        with (patch.object(legacy,"kernel",return_value=("NODE",boot,stamp)) as kernel,
              patch.object(legacy,"time") as clock,
              patch.object(legacy,"live_birth",return_value=None) as live):
            clock.time_ns.return_value=stamp+1
            for bad in (("NODE",boot,end),("NODE",dict(record=0,started_ns=stamp),stamp),
                        ("OTHER",boot,stamp),("NODE",dict(record=1,started_ns=end),stamp)):
                kernel.return_value=bad
                with self.assertRaises(ValueError):
                    case_flow.run("compare",self.task)
            kernel.return_value=("NODE",boot,stamp)
            live.return_value=row["job_created"]
            with self.assertRaisesRegex(ValueError,"active"):
                case_flow.run("compare",self.task)
            live.return_value=None
            for changed in (dict(guard={}),dict(submissions=2),dict(ready=dict(pid=3)),
                            dict(plan_sha256="wrong"),dict(deadline_ns=end+1)):
                with self.assertRaises(ValueError):
                    legacy.inspect(root,dict(row,**changed),record)
            result=case_flow.run("compare",self.task)
            self.assertEqual(result["legacy_nonoverlap"][0]["legacy_state"],"SUBMITTED")
            with patch.object(local,"command",return_value=self.r.cmd) as launch:
                first=case_flow.run("compare",self.task,True)
                self.assertEqual(first["state"],"CLOSED",first)
                self.assertEqual(first["deadline_ns"]-first["first_submit_ns"],local.FOUR_HOURS_NS)
                self.assertEqual(case_flow.run("compare",self.task,True)["state"],"REPLAY")
                launch.assert_called_once()
            from server import campaign, comparison_audit
            from scripts.history_stdio import History
            from server.managed_workflow import create
            import asyncio
            task=root/"science.json"
            task.write_text(json.dumps(old))
            prior=reg/"r7-p008.json"
            pin=local.fr._hash(prior)
            cmd=[sys.executable,"-B",str(Path(__file__).resolve().parents[1]/"scripts/managed_queue.py"),
                 "--pair-audit",str(prior),"0"*64]
            proc=subprocess.run(cmd,capture_output=True,text=True,timeout=60)
            self.assertEqual(proc.returncode,3,proc.stderr)
            self.assertIn("digest changed",json.loads(proc.stdout)["reason"])
            # A shared original project has more than one frozen case. Exercise
            # both the on-wire veto and the positive FastMCP tools below.
            parent=vc._ledger(self.root)
            other=dict(self.original,case_id="other",operation_id="other-op",job_root_pid=901,
                       input_sha256="7"*64)
            with sqlite3.connect(parent) as db:
                db.execute("INSERT INTO cases VALUES(?,?,?,?)",(*local.identity(other),json.dumps(other)))
                db.execute("CREATE TABLE IF NOT EXISTS case_revisions(paper TEXT,case_id TEXT,"
                           "input_sha256 TEXT,data TEXT,PRIMARY KEY(paper,case_id,input_sha256))")
                for idx,origin in enumerate((self.original,other)):
                    revision=dict(origin,revision_of=origin["input_sha256"],job_root_pid=902+idx,
                                  input_sha256=str(8+idx)*64)
                    db.execute("INSERT INTO case_revisions VALUES(?,?,?,?)",
                               (*local.identity(origin)[:2],revision["input_sha256"],json.dumps(revision)))
            def change(table,where,item):
                with sqlite3.connect(parent) as db:
                    db.execute("UPDATE "+table+" SET data=? WHERE "+where,(json.dumps(item),))
            change("case_revisions","case_id='other'",dict(revision,state="SUBMITTED"))
            proc=subprocess.run(cmd[:-1]+[pin],capture_output=True,text=True,timeout=60)
            self.assertEqual(proc.returncode,3,proc.stderr)
            blocked=json.loads(proc.stdout)
            self.assertIn("unresolved parent",blocked["reason"])
            self.assertIn("other-op",blocked["reason"])
            self.assertEqual(blocked["new_submissions"],0)
            change("case_revisions","case_id='other'",dict(revision,revision_of="wrong"))
            self.assertFalse(campaign.clear_to_advance(task))
            change("case_revisions","case_id='other'",revision)
            change("cases","id='other'",dict(other,active_at_close=1))
            self.assertFalse(campaign.clear_to_advance(task))
            change("cases","id='other'",other)
            with sqlite3.connect(parent) as db:
                db.execute("ALTER TABLE cases RENAME TO original_cases")
                db.execute("CREATE TABLE cases AS SELECT * FROM original_cases")
                db.execute("INSERT INTO cases SELECT * FROM original_cases WHERE id!='other'")
            with self.assertRaisesRegex(ValueError,"duplicate comparison"):
                comparison_audit.audit(prior,pin)
            with sqlite3.connect(parent) as db:
                db.execute("DROP TABLE cases")
                db.execute("ALTER TABLE original_cases RENAME TO cases")
            original_bytes=parent.read_bytes()
            receipt=comparison_audit.audit(prior,pin)
            self.assertEqual(receipt["legacy_state"],"SUBMITTED")
            self.assertEqual(receipt["consumer_state"],"CLOSED")
            self.assertEqual(receipt["deadline_ns"],end)
            self.assertEqual(receipt["consumer_deadline_ns"],first["deadline_ns"])
            self.assertFalse(receipt["new_submissions"])
            self.assertTrue(campaign.clear_to_advance(task))
            self.assertFalse(receipt["case_complete"])
            self.assertFalse(receipt["release_authorized"])
            api=create(History(prior,pin,None))
            for tool in ("workflow_status","workflow_run"):
                reply=asyncio.run(api.call_tool(tool,dict(operation_id="history-"+pin,enrollment_sha256=pin)))
                self.assertEqual(json.loads(reply[0].text)["state"],"LEGACY_NONOVERLAP_ONLY")
            spec=dict(authorized=True,tasks=[dict(old,task="old/science.json")])
            with patch.object(campaign,"one") as invoke:
                for _ in range(2):
                    self.assertEqual(campaign.run(self.home/"batch.json",spec,True,True),1)
                invoke.assert_not_called()
            self.assertEqual(parent.read_bytes(),original_bytes)
            self.assertEqual(receipt["parent_pid"],self.original["job_root_pid"])
            file=vc._ledger(self.folder)
            with sqlite3.connect(file) as db:
                raw,=db.execute("SELECT data FROM cases").fetchone()
                db.execute("UPDATE cases SET data=?",(json.dumps(dict(json.loads(raw),active_at_close=1)),))
            self.assertFalse(campaign.clear_to_advance(task))
            with sqlite3.connect(file) as db:
                db.execute("UPDATE cases SET data=?",(raw,))
            self.assertTrue(campaign.clear_to_advance(task))
            kernel.side_effect=PermissionError("System log denied")
            self.assertFalse(campaign.clear_to_advance(task))
            denial=History(prior,pin,None).call("history-"+pin,pin,True)
            self.assertEqual(denial["state"],"HOLD_RECONCILE")
            self.assertIn("System log denied",denial["reason"])
            kernel.side_effect=None
            live.return_value=row["job_created"]
            self.assertFalse(campaign.clear_to_advance(task))
            live.return_value=None
            with self.assertRaisesRegex(ValueError,"digest changed"):
                comparison_audit.audit(prior,"0"*64)
            saved=prior.read_bytes()
            modified=wf.read(prior)
            modified["legacy_nonoverlap"][0]["row_sha256"]="0"*64
            prior.write_text(json.dumps(modified))
            self.assertFalse(campaign.clear_to_advance(task))
            prior.write_bytes(saved)
            (run/"fluent-x.trn").write_bytes(b"replaced transcript")
            self.assertFalse(campaign.clear_to_advance(task))
            self.assertEqual(vc._ledger(root).read_bytes(),before)
            # A different authorized version references the unique consumer.
            (run/"fluent-x.trn").write_bytes(
                f'Current Directory: "{run}"\nHost spawning Node 0 on machine "NODE" (win64).'.encode())
            stamp=time.time_ns()+10**9
            kernel.return_value=("NODE",dict(record=3,started_ns=stamp),stamp)
            clock.time_ns.return_value=stamp+1
            self.prepare("other-experiment")
            grant=wf.read(self.auth)
            doc=wf.read(self.task)
            grant["round_id"]=doc["round_evidence"]["round_id"]="R8"
            grant["version_sha256"]=doc["round_evidence"]["version_sha256"]="a"*64
            self.auth.write_text(json.dumps(grant))
            self.task.write_text(json.dumps(doc))
            with patch.object(vc,"_version",return_value="different-code"):
                ready=case_flow.run("compare",self.task)
                self.assertEqual(ready["legacy_consumer"],pin)
                self.assertNotIn("legacy_nonoverlap",ready)
                self.assertEqual(ready["state"],"COMPARISON_READY")
                self.assertEqual(vc._ledger(root).read_bytes(),before)
                prior.write_text(json.dumps(modified))
                with self.assertRaisesRegex(ValueError,"proof changed"):
                    case_flow.run("compare",self.task)
                prior.write_bytes(saved)
                with patch.object(local,"command",return_value=self.r.cmd) as launch:
                    child=case_flow.run("compare",self.task,True)
                    self.assertEqual(child["state"],"CLOSED")
                    self.assertEqual(child["deadline_ns"]-child["first_submit_ns"],local.FOUR_HOURS_NS)
                    self.assertEqual(case_flow.run("compare",self.task,True)["state"],"REPLAY")
                    launch.assert_called_once()
                self.assertEqual(local.fr._hash(prior),pin)
                self.assertEqual(vc._ledger(root).read_bytes(),before)
