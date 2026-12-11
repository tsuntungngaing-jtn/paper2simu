"""Installed entry wiring: no real Windows/role/native process in this fixture."""
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch

from server import ua_host_entry as entry
from server.pc10_host_primitives import sha_file


class InstalledHost(TestCase):
    def test_retained_claim_does_not_reopen_fresh_isolation(self):
        from server.coordination import Coordinator,initialize
        with TemporaryDirectory() as d:
            db=Path(d)/"original.db"
            initialize(db,"r")
            c=Coordinator(db,"r")
            scope={"operation_id":"op"}
            trial=dict(scope=scope,native_run_id="run")
            case=dict(case_id="case",clock_path="clock",trials=[trial])
            config=dict(project=dict(resource_id="r",cases=[case]))
            m=dict(roles={"A05":{"isolation_bootstrap":{}}},coordination_db=str(db),
                   commissioning={},host_config={})
            args=(m,config,{},"admin","writer",[],object())
            with patch.object(entry,"_role_launches",return_value={"fresh":True}) as launch:
                self.assertEqual(entry._installed_role_launches(*args,case_id="case"),{"fresh":True})
                launch.assert_called_once()
                launch.reset_mock()
                c.reserve("op",dict(scope=scope,native_run_id="run",clock_path="clock",
                    ua_contract="UA-20261208"),"original-owner","native_solve")
                retained=c.get(operation_id="op")
                self.assertIsNone(entry._installed_role_launches(*args,case_id="case"))
                launch.assert_not_called()
                self.assertEqual(c.get(operation_id="op"),retained)
                trial["native_run_id"]="replacement"
                with self.assertRaisesRegex(PermissionError,"claim binding differs"):
                    entry._installed_role_launches(*args,case_id="case")
                launch.assert_not_called()

    def test_exact_resource_binding_and_existing_composition(self):
        with TemporaryDirectory() as d:
            root=Path(d).resolve();out=root/"out";out.mkdir()
            db=root/"original.db";db.touch()
            config_path=root/"host.json"
            config=dict(project=dict(schema=entry.APPEND_SCHEMA,resource_id="original"),
                        source_sha256="a"*64)
            config_path.write_text(json.dumps(config),encoding="utf-8")
            manifest=root/"manifest.json"
            cfg=dict(schema=entry.SCHEMA,administrator_sid="admin",
                host_id=socket.gethostname().casefold(),source_sha256="a"*64,
                host_config=dict(path=str(config_path),sha256=sha_file(config_path)),
                commissioning={"path":"original-signed","sha256":"b"*64},
                index_sha256="c"*64,coordination_db=str(db),output_root=str(out),roles={})
            manifest.write_text(json.dumps(cfg),encoding="utf-8")
            pin=sha_file(manifest)
            runtime=SimpleNamespace(require_a04_gate=True,tool_role="operator",resource_id="original",
                coordination_path=str(db),executor=Mock())
            authority=object()
            with patch.object(entry,"_windows_host",return_value=True), patch.object(entry,"local_process_identity",return_value={"sid":"writer"}), \
                 patch.object(entry,"protected",side_effect=lambda p,sid:Path(p)), \
                 patch.object(entry,"canonical",side_effect=lambda p:Path(p)), \
                 patch.object(entry,"source_digest",return_value="a"*64), \
                 patch.object(entry,"validate_host_configuration"), \
                 patch.object(entry,"Runtime",return_value=runtime) as make, \
                 patch.object(entry,"read_local_resource_receipt",return_value={"roots":[str(out)]}), \
                 patch.object(entry,"open_live_authority",return_value=authority) as verify, \
                 patch.object(entry,"run_enrolled_ua_project",return_value={"status":"original"}) as run:
                with self.assertRaisesRegex(PermissionError,"resource execution host"):
                    entry.run_installed_host(manifest,pin,"admin","wrong-host")
                make.assert_not_called()
                with self.assertRaisesRegex(PermissionError,"manifest"):
                    entry.run_installed_host(manifest,"0"*64,"admin",socket.gethostname())
                make.assert_not_called()
                runtime.resource_id="other"
                with self.assertRaisesRegex(PermissionError,"strict runtime"):
                    entry.run_installed_host(manifest,pin,"admin",socket.gethostname())
                verify.assert_not_called()
                run.assert_not_called()
                runtime.resource_id="original"
                self.assertEqual(entry.run_installed_host(manifest,pin,"admin",socket.gethostname()),
                    {"status":"original"})
                run.assert_called_once_with(config_path,runtime=runtime,authority=authority,
                    administrator_sid="admin",role_launches=None,commissioning_ref=cfg["commissioning"])
                self.assertEqual(runtime.executor.shutdown.call_count,2)


    def test_discover_exact_local_task_without_opening_runtime_or_authority(self):
        from errno import EACCES
        with TemporaryDirectory() as d:
            root=Path(d).resolve();out=root/"out";out.mkdir()
            config=dict(source_sha256="a"*64,project=dict(schema=entry.APPEND_SCHEMA,
                resource_id="resource",cases=[dict(case_id="case",trials=[
                    dict(scope=dict(case_id="case",operation_id="op",resource_id="resource",
                                    route="comsol_java_mph"))])]),operations={"op":{}})
            config_path=root/"host.json"
            config_path.write_text(json.dumps(config),encoding="utf-8")
            manifest=root/"manifest.json"
            cfg=dict(schema=entry.SCHEMA,administrator_sid="admin",
                host_id=socket.gethostname().casefold(),source_sha256="a"*64,
                host_config=dict(path=str(config_path),sha256=sha_file(config_path)),
                commissioning={"path":"original-signed","sha256":"b"*64},
                index_sha256="c"*64,coordination_db=str(root/"original.db"),
                output_root=str(out),roles={})
            manifest.write_text(json.dumps(cfg),encoding="utf-8")
            pin=sha_file(manifest)
            def discover(case="case",op="op"):
                return entry.discover_installed_host(manifest,pin,"admin",case_id=case,operation_id=op)
            with patch.object(entry,"_windows_host",return_value=True), \
                 patch.object(entry,"protected",side_effect=lambda p,sid:Path(p)), \
                 patch.object(entry,"canonical",side_effect=lambda p:Path(p)), \
                 patch.object(entry,"validate_host_configuration"), \
                 patch.object(entry,"source_digest",return_value="a"*64) as source, \
                 patch.object(entry,"Runtime") as runtime, \
                 patch.object(entry,"open_live_authority") as authority, \
                 patch.object(entry,"run_enrolled_ua_project") as run:
                result=discover()
                self.assertEqual(result["status"],"FOUND_UNVERIFIED")
                self.assertEqual(result["task_origin"],"UNKNOWN")
                self.assertFalse(result["native_execution_authorized"])
                self.assertEqual(discover(op="absent")["status"],"NOT_FOUND_IN_QUERIED_SCOPE")
                self.assertEqual(discover(case="wrong")["status"],"UNKNOWN")
                # Real file lookup after the original Scheduler scope is absent.
                published=root/"published";published.mkdir()
                target=published/(pin+".json");target.write_bytes(manifest.read_bytes())
                env=dict(zip(entry.LOCAL_LOCATOR_ENV,("","","admin")))
                env["PAPER2SIMU_UA_HOST_MANIFEST_ROOT"]=str(published)
                with patch.dict(entry.os.environ,env), patch("server.local_execution_entry.discover_local_strict_task",
                       return_value=dict(status="NOT_FOUND_IN_QUERIED_SCOPE",
                                         effective_hresult="0x80070002")) as scheduler:
                    found=entry.resolve_local_strict_entry("case","op")
                    self.assertEqual(found["status"],"FOUND_UNVERIFIED")
                    self.assertEqual(found["task_origin"],"UNKNOWN")
                    self.assertEqual(found["match"]["manifest"],dict(path=str(target),sha256=pin))
                    self.assertFalse(found["native_execution_authorized"])
                    self.assertEqual(entry.resolve_local_strict_entry("case","absent")["status"],
                                     "NOT_FOUND_IN_QUERIED_SCOPE")
                    # Conflicting valid publications cannot be chosen by filename.
                    other=dict(cfg,index_sha256="e"*64)
                    raw=json.dumps(other).encode("utf-8")
                    import hashlib
                    conflict=published/(hashlib.sha256(raw).hexdigest()+".json")
                    conflict.write_bytes(raw)
                    self.assertEqual(entry.resolve_local_strict_entry("case","op")["status"],"UNKNOWN")
                    conflict.unlink()
                    # Broken pins and unreadable scope cannot prove FIRST.
                    target.write_text("{}",encoding="utf-8")
                    self.assertEqual(entry.resolve_local_strict_entry("case","op")["status"],"UNKNOWN")
                    target.write_bytes(manifest.read_bytes())
                    scheduler.return_value=dict(status="ACCESS_DENIED")
                    self.assertEqual(entry.resolve_local_strict_entry("case","op")["status"],"ACCESS_DENIED")
                source.return_value="d"*64
                self.assertEqual(discover()["status"],"DEPLOYMENT_INCOMPATIBLE")
                with patch.object(entry,"protected",side_effect=PermissionError(EACCES,"denied")):
                    self.assertEqual(discover()["status"],"ACCESS_DENIED")
                with patch.object(entry,"protected",side_effect=FileNotFoundError("missing")):
                    self.assertEqual(discover()["status"],"NOT_FOUND_IN_QUERIED_SCOPE")
                runtime.assert_not_called();authority.assert_not_called();run.assert_not_called()
                self.assertFalse((root/"original.db").exists())
                self.assertEqual(sha_file(manifest),pin)



    def test_discovered_entry_handoff_never_treats_metadata_as_authority(self):
        match=dict(status="FOUND_UNVERIFIED",case_id="case",operation_id="op",
                   manifest=dict(path="original.json",sha256="a"*64),administrator_sid="admin")
        report=dict(status="FOUND_UNVERIFIED",match=match)
        with patch("server.local_execution_entry.discover_local_strict_task",return_value=report) as discover, \
             patch.object(entry,"run_installed_host",return_value={"status":"original"}) as run:
            self.assertEqual(entry.run_discovered_host("case","op"),{"status":"original"})
            discover.assert_called_once_with("case","op")
            run.assert_called_once_with("original.json","a"*64,"admin",None,case_id="case",operation_id="op")
            run.reset_mock()
            for status in ("ACCESS_DENIED","UNKNOWN","NOT_FOUND_IN_QUERIED_SCOPE",
                           "DEPLOYMENT_INCOMPATIBLE","REQUEST_UNCONFIRMED"):
                discover.return_value=dict(report,status=status)
                with self.assertRaises(PermissionError):
                    entry.run_discovered_host("case","op")
            discover.return_value=dict(report,match=dict(match,operation_id="other"))
            with self.assertRaises(PermissionError):
                entry.run_discovered_host("case","op")
            run.assert_not_called()


    def test_original_pinned_bytes_and_operation_rechecked_before_runtime(self):
        with TemporaryDirectory() as d:
            root=Path(d).resolve()
            path=root/"private.json";raw=b'{"key":"original"}';path.write_bytes(raw)
            ref=dict(path=str(path),sha256=sha_file(path))
            with patch.object(entry,"protected",side_effect=lambda p,sid:Path(p)):
                self.assertEqual(entry._private_bytes(ref,"admin",[]),(path,raw))
                path.write_bytes(b'{"key":"changed"}')
                with self.assertRaisesRegex(PermissionError,"original private host reference"):
                    entry._private_bytes(ref,"admin",[])
                path.write_bytes(raw)
                with self.assertRaises(PermissionError):
                    entry._private_bytes(ref,"admin",[root])
            config=dict(project=dict(resource_id="r",cases=[dict(case_id="case",trials=[
                dict(scope=dict(case_id="case",operation_id="op",resource_id="r"))])]),
                operations={"op":{}})
            m=dict(source_sha256="a"*64)
            with patch.object(entry,"_load_installed_binding",return_value=(path,m,root,path,config)), \
                 patch.object(entry,"source_digest",return_value="a"*64), \
                 patch.object(entry,"Runtime") as runtime,patch.object(entry,"local_process_identity"):
                for case,operation in (("case","absent"),("other","op")):
                    with self.assertRaises(PermissionError):
                        entry.run_installed_host(path,"a"*64,"admin",case_id=case,operation_id=operation)
                runtime.assert_not_called()


    def test_missing_scheduler_can_consume_existing_local_deployment_locator(self):
        match=dict(status="FOUND_UNVERIFIED",case_id="case",operation_id="op",
                   manifest=dict(path="original.json",sha256="a"*64),administrator_sid="admin",
                   task_origin="UNKNOWN",native_execution_authorized=False)
        missing=dict(status="NOT_FOUND_IN_QUERIED_SCOPE",task_origin="UNKNOWN",
                     native_execution_authorized=False)
        env=dict(zip(entry.LOCAL_LOCATOR_ENV,("original.json","a"*64,"admin")))
        with patch.dict(entry.os.environ,env), \
             patch("server.local_execution_entry.discover_local_strict_task",return_value=missing) as scheduler, \
             patch.object(entry,"discover_installed_host",return_value=match) as locate, \
             patch.object(entry,"run_installed_host",return_value={"status":"original"}) as run:
            found=entry.resolve_local_strict_entry("case","op")
            self.assertEqual(found["status"],"FOUND_UNVERIFIED")
            self.assertEqual(found["task_origin"],"UNKNOWN")
            self.assertFalse(found["native_execution_authorized"])
            self.assertEqual(found["match"]["locator_source"],"LOCAL_DEPLOYMENT_LOCATOR")
            locate.assert_called_once_with("original.json","a"*64,"admin",case_id="case",operation_id="op")
            run.assert_not_called()
            self.assertEqual(entry.run_discovered_host("case","op"),{"status":"original"})
            run.assert_called_once_with("original.json","a"*64,"admin",None,case_id="case",operation_id="op")
            run.reset_mock();locate.reset_mock()
            for status in ("UNKNOWN","ACCESS_DENIED","DEPLOYMENT_INCOMPATIBLE","REQUEST_UNCONFIRMED"):
                scheduler.return_value=dict(missing,status=status)
                with self.assertRaises(PermissionError):
                    entry.run_discovered_host("case","op")
            run.assert_not_called();locate.assert_not_called()
            scheduler.return_value=missing
            with patch.dict(entry.os.environ,{entry.LOCAL_LOCATOR_ENV[1]:""}):
                self.assertEqual(entry.resolve_local_strict_entry("case","op")["status"],"UNKNOWN")
            locate.assert_not_called()
            for status in ("NOT_FOUND_IN_QUERIED_SCOPE","UNKNOWN","ACCESS_DENIED","DEPLOYMENT_INCOMPATIBLE"):
                locate.return_value=dict(match,status=status)
                with self.assertRaises(PermissionError):
                    entry.run_discovered_host("case","op")
            run.assert_not_called()


    def test_installed_batch_isolates_hold_and_uncertain_case_without_replay(self):
        config=dict(project=dict(schema=entry.APPEND_SCHEMA,project_id="p",plan_sha256="a"*64,
            resource_id="r",controller_root="original",expires_ns=123,
            cases=[dict(case_id=cid,trials=[]) for cid in ("a","b","c","d")]))
        binding=(Path("manifest"),dict(source_sha256="a"*64),Path("out"),Path("config"),config)
        replies=[dict(status="HOLD_ORIGINAL_NATIVE_OPERATION",operation_id="op-a"),
                 EOFError("lost original response"),dict(status="APPROVED_CASES_COMPLETED",completed=["c"]),
                 dict(status="AWAITING_APPROVED_CANDIDATES")]
        with patch.object(entry,"_load_installed_binding",return_value=binding), \
             patch.object(entry,"source_digest",return_value="a"*64), \
             patch.object(entry,"run_installed_host",side_effect=replies) as execute:
            report=entry.run_installed_batch("manifest","b"*64,"admin")
            self.assertEqual(report["status"],"BATCH_PENDING")
            self.assertEqual([r["status"] for r in report["cases"]],
                ["HOLD_ORIGINAL_NATIVE_OPERATION","ORIGINAL_CASE_UNRESOLVED",
                 "APPROVED_CASES_COMPLETED","AWAITING_APPROVED_CANDIDATES"])
            self.assertEqual(report["cases"][1]["native_execution"],"UNKNOWN")
            self.assertEqual([call.kwargs["case_id"] for call in execute.call_args_list],["a","b","c","d"])
            self.assertEqual(execute.call_count,4)
            self.assertFalse(report["native_execution_authorized"])
            execute.reset_mock()
            execute.side_effect=[dict(status="APPROVED_CASES_COMPLETED")]*4
            self.assertEqual(entry.run_installed_batch("manifest","b"*64,"admin")["status"],"BATCH_SETTLED")
            self.assertEqual(execute.call_count,4)
            execute.reset_mock()
            config["project"]["cases"][1]["case_id"]="A"
            with self.assertRaises(PermissionError):
                entry.run_installed_batch("manifest","b"*64,"admin")
            execute.assert_not_called()

    def test_multi_case_installed_entry_uses_batch_not_global_preflight(self):
        binding=(Path("manifest"),dict(source_sha256="a"*64),Path("out"),Path("config"),
            dict(project=dict(cases=[dict(case_id="a"),dict(case_id="b")])))
        with patch.object(entry,"_load_installed_binding",return_value=binding), \
             patch.object(entry,"source_digest",return_value="a"*64), \
             patch.object(entry,"Runtime") as runtime, \
             patch.object(entry,"run_installed_batch",return_value=dict(status="BATCH_PENDING")) as batch:
            self.assertEqual(entry.run_installed_host("manifest","b"*64,"admin"),
                             dict(status="BATCH_PENDING"))
            batch.assert_called_once_with("manifest","b"*64,"admin",None)
            runtime.assert_not_called()


    def test_installed_projects_isolate_ambiguous_and_failed_originals(self):
        from tempfile import TemporaryDirectory
        from server.ua_case_cycle import project_sha256
        with TemporaryDirectory() as td:
            root=Path(td)
            out=root/"output";out.mkdir()
            inbox=root/"manifests";inbox.mkdir()
            projects={}
            def make(name,project_id,source):
                path=inbox/(name*64+".json");path.touch()
                p=dict(schema=entry.APPEND_SCHEMA,project_id=project_id,plan_sha256="a"*64,
                       resource_id="r",controller_root="original",expires_ns=123,cases=[])
                projects[path]=(path,dict(source_sha256=source),out,path,dict(project=p))
                return path,project_sha256(p)
            a,ap=make("a","first","a"*64)
            b,bp=make("b","second","a"*64)
            c,cp=make("c","ambiguous","a"*64)
            d,_=make("d","ambiguous","a"*64)
            e,ep=make("e","second","b"*64)
            bad=inbox/"bad.json";bad.touch()
            def load(path,sha,admin,host):
                self.assertEqual(sha,path.stem)
                return projects[path]
            def run(path,sha,admin,host):
                if path==a:
                    raise EOFError("original response lost")
                self.assertEqual(path,b)
                return dict(status="BATCH_SETTLED",project_sha256=bp,cases=[])
            with patch.object(entry,"_windows_host",return_value=True), \
                 patch.object(entry,"protected",side_effect=lambda p,s:Path(p)), \
                 patch.object(entry,"source_digest",return_value="a"*64), \
                 patch.object(entry,"_load_installed_binding",side_effect=load), \
                 patch.object(entry,"run_installed_batch",side_effect=run) as execute:
                report=entry.scan_installed_projects(inbox,"admin")
                self.assertEqual({r["status"] for r in report["projects"]},{
                    "MANIFEST_BLOCKED","DEPLOYMENT_INCOMPATIBLE","AMBIGUOUS_CURRENT_MANIFEST",
                    "ORIGINAL_PROJECT_UNRESOLVED","BATCH_SETTLED"})
                self.assertEqual([call.args[0] for call in execute.call_args_list],[a,b])
                unknown=next(r for r in report["projects"] if r["status"]=="ORIGINAL_PROJECT_UNRESOLVED")
                self.assertEqual(unknown["native_execution"],"UNKNOWN")
                self.assertFalse(report["native_execution_authorized"])


    def test_installed_scan_selects_only_unique_append_continuation(self):
        # A13: manifest publication is immutable, so a normal append leaves
        # its predecessor in the same inbox. Selection is not authorization.
        import copy
        from server.ua_case_cycle import project_sha256
        with TemporaryDirectory() as td:
            root=Path(td)
            inbox=root/"manifests";inbox.mkdir()
            out=root/"out";out.mkdir()
            project=dict(schema=entry.APPEND_SCHEMA,project_id="original",
                         plan_sha256="a"*64,resource_id="r",controller_root="original",
                         expires_ns=123,cases=[dict(case_id="case",spec={"contract":"original"},
                            trials=[{"scope":{"operation_id":"one"}}],sealed=False)])
            old=dict(project=project,operations={"one":{"preparation":"original"}},
                     schema="host",source_sha256="a"*64)
            new=copy.deepcopy(old)
            new["project"]["cases"][0]["trials"].append({"scope":{"operation_id":"two"}})
            new["operations"]["two"]={"preparation":"new"}
            pid=project_sha256(project)
            self.assertEqual(project_sha256(new["project"]),pid)
            base=dict(schema=entry.SCHEMA,administrator_sid="admin",host_id="local",
                      source_sha256="a"*64,commissioning={"path":"original"},
                      index_sha256="b"*64,coordination_db="original.sqlite",output_root=str(out),
                      roles={})
            records={}
            def add(letter,cfg):
                path=inbox/(letter*64+".json");path.touch()
                m=dict(base,host_config={"path":letter,"sha256":letter*64})
                records[path]=(path,m,out,path,cfg)
                return path
            # Put the successor first lexicographically: names and mtimes
            # are not an authority or a version order.
            newer=add("a",new);older=add("f",old)
            def load(path,sha,admin,host):
                self.assertEqual(sha,path.stem)
                return records[path]
            def run(path,sha,admin,host):
                self.assertEqual(path,newer)
                raise EOFError("lost original successor response")
            with patch.object(entry,"_windows_host",return_value=True), \
                 patch.object(entry,"protected",side_effect=lambda p,s:Path(p)), \
                 patch.object(entry,"source_digest",return_value="a"*64), \
                 patch.object(entry,"_load_installed_binding",side_effect=load), \
                 patch.object(entry,"run_installed_batch",side_effect=run) as execute:
                report=entry.scan_installed_projects(inbox,"admin")
                self.assertEqual({r["status"] for r in report["projects"]},
                    {"RETAINED_ADDITIVE_PREDECESSOR","ORIGINAL_PROJECT_UNRESOLVED"})
                self.assertEqual([call.args[0] for call in execute.call_args_list],[newer])
                self.assertTrue(older.exists())
                execute.reset_mock()
                # A same-project fork must not be chosen by length or name.
                fork=copy.deepcopy(old)
                fork["project"]["cases"][0]["trials"].append({"scope":{"operation_id":"three"}})
                fork["operations"]["three"]={"preparation":"other"}
                fork_path=add("b",fork)
                self.assertEqual(entry.scan_installed_projects(inbox,"admin")["projects"][0]["status"],
                                 "AMBIGUOUS_CURRENT_MANIFEST")
                execute.assert_not_called()
                fork_path.unlink()
                # Changing an old operation composition is not append-only.
                altered=copy.deepcopy(new)
                altered["operations"]["one"]["preparation"]="altered"
                records[newer]=(newer,records[newer][1],out,newer,altered)
                self.assertEqual(entry.scan_installed_projects(inbox,"admin")["projects"][0]["status"],
                                 "AMBIGUOUS_CURRENT_MANIFEST")
                execute.assert_not_called()
                # An original sealed inventory cannot be reopened or extended.
                sealed=copy.deepcopy(old)
                sealed["project"]["cases"][0]["sealed"]=True
                records[older]=(older,records[older][1],out,older,sealed)
                records[newer]=(newer,records[newer][1],out,newer,new)
                self.assertEqual(entry.scan_installed_projects(inbox,"admin")["projects"][0]["status"],
                                 "AMBIGUOUS_CURRENT_MANIFEST")
                execute.assert_not_called()
