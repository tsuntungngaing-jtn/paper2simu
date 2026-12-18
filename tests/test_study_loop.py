"""Offline Windows Job test: numerical recovery, then physical selection and replay."""
import os
from unittest.mock import patch
import pytest
import test_program as fx
from server import corrective, science_workflow as wf, improve_case as loop


def test_cap_does_not_justify_fitting_or_replacing_missing_evidence():
    row = dict(returned=dict(iteration_limit=5), state="CLOSED", exit_code=0)
    e = dict(termination="LIMIT_UNCONFIRMED", actual_iterations=5,
             reopen_iterations="MEASURED_ZERO", save="VERIFIED", reopen="VERIFIED")
    t = dict(events=e, point={"x":1})
    note = dict(unresolved=[], locked={"x":1})
    assert corrective.numerical_retry(row,t,note,5)
    for edit in [dict(termination="UNKNOWN"),dict(reopen_iterations="UNKNOWN"),
                 dict(actual_iterations=None),dict(save="FAILED")]:
        assert not corrective.numerical_retry(row,dict(t,events={**e,**edit}),note,5)
    assert not corrective.numerical_retry(row,dict(t,diagnosis=["imbalance"]),note,5)
    assert not corrective.numerical_retry(row,t,dict(note,locked={"x":2}),5)


@pytest.mark.skipif(os.name!="nt",reason="Windows Jobs")
def test_real_job_simulated_vendor_replays_without_release():
    c,_,_ = fx.old.fixture(fx.old.PIN)
    try:
        t = c.t
        root = t.f.root
        t.doc.pop("template")
        t.doc.pop("template_type")
        t.doc.update(study={"intent":"offline"}, inputs=fx.INPUTS,
                     construction=dict(fx.SPEC,iterations=3,cad_backend="structured"),
                     model=dict(required=["beds"],built={"beds":"parallel"}))
        (root/"paper.txt").write_text("\f".join(["","","Fig. 2","Water","","","Fig. 8"]))
        t.f.write(dict(fx.local.selected(t.f.path)[0],iterations=3))
        t.write()
        fake = [s.replace("s=session.settings", """s=session.settings
s.setup.models.viscous.model.get_state.return_value="k-epsilon"
s.setup.models.viscous.k_epsilon_model.get_state.return_value='realizable'""")
                .replace("b'fixture'+Path('channel.msh').read_bytes()","Path('input.json').read_bytes()") for s in c.fake]
        cmd = [s.replace('cb("! 3 solution is converged")',
                         'cb("! 3 solution is converged" if kwargs["iter_count"]>3 else "cap")')
               .replace('Path("current.cas.h5").read_bytes() != (Path.cwd().parents[1]/"baseline"/"prepared.cas.h5").read_bytes()',
                        '(__import__("json").loads(Path("current.cas.h5").read_bytes())["model"]["program"]["parameters"]["bore"]!=.4)')
               for s in t.cmd]
        reply = dict(action="trial",field="bore",value=.3,query="mass flow",reason="synthetic")
        with patch.object(fx.author,"generate",return_value=fx.ANSWER), \
             patch.object(fx.author.research_agent,"consult",return_value=reply), \
             patch.object(fx.builder,"command",return_value=fake) as builds, \
             patch.object(fx.local,"command",return_value=cmd) as solves:
            report,_ = wf.run(t.task,True,True)
            base,_ = loop.history(root,fx.local.selected(t.f.path)[0])
            assert report["native_state"]=="CLOSED", (base.get("error"), [p.read_text(errors="replace")[-300:] for p in root.rglob("*.log")])
            fx.synthetic_stop(root,base,t.proof)
            result = loop.run(t.task,True)
            assert result["state"]=="CONDITIONAL_PASS", (result["state"],result.get("reason"))
            a,b,d = result["history"]
            assert a["decision"]=="INVALID" and "residuals" not in a
            assert a["point"]==b["point"]!=d["point"]
            assert [x["iteration_cap"] for x in (a,b,d)]==[3,6,6]
            assert result["best"]==d and result["deadline_ns"]==base["deadline_ns"]
            replay=loop.run(t.task,True)
            assert replay["new_submissions"]==0 and replay["best"]==d
            assert builds.call_count==solves.call_count==3
    except Exception:
        # Preserve the synthetic worker failure before TemporaryDirectory cleanup.
        if os.getenv("P2S_TEST_FAILURE_DIR"):
            import shutil, tempfile, traceback
            from pathlib import Path
            try:
                out=Path(tempfile.mkdtemp(prefix="study-",dir=os.environ["P2S_TEST_FAILURE_DIR"]))
                (out/"trace.txt").write_text(traceback.format_exc(),encoding="utf8")
                for f in root.rglob("*"):
                    if f.is_file() and not f.is_symlink() and f.suffix in (".log",".sqlite3",".json"):
                        dst=out/f.relative_to(root)
                        dst.parent.mkdir(parents=True,exist_ok=True)
                        shutil.copyfile(f,dst)
            except Exception:
                traceback.print_exc()
        raise
    finally:
        c.doCleanups()
