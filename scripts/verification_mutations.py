"""Targeted mutation regression on isolated copies of the actual Python gates.
This is not a full mutmut campaign. Every designated mutant must be killed.
"""
from pathlib import Path
import argparse
import json
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
MUTANTS={
    'skip_receipt_hash':('verification_gate.py',"if not hash_ok(ref.get('sha256')) or digest(data)!=ref['sha256']:","if False:"),
    'skip_artifact_hash':('verification_gate.py',"if art==p or not hash_ok(r.get('artifact_sha256')) or digest(art.read_bytes())!=r['artifact_sha256']:","if False:"),
    'skip_freshness':('verification_gate.py',"if not observed<=now<expires:","if False:"),
    'skip_missing_receipts':('verification_gate.py',"if missing: raise ValueError('Missing receipts: '+','.join(sorted(missing)))","if False: raise ValueError('Missing receipts')"),
    'ignore_hold':('verification_gate.py',"record.get('decision')!='NEW' or ","False or "),
    'ignore_veto':('check_multi_agent_v051.py',"if s.get(\"active_veto\") is not False:","if False:"),
    'keep_stale_acceptance':('verification_state.py',"revision=s.revision+1,review=-1,solved=-1,accepted=-1)","revision=s.revision+1,review=-1,solved=-1,accepted=s.accepted)"),
    'allow_duplicate_writer':('verification_state.py',"and s.writer=='NONE' and s.job=='IDLE' and s.time>0:","and s.job=='IDLE' and s.time>0:")
}

# Actual source mutations in the local entry resolver. Reuse its existing
# controlled boundary regression tests; do not mutate production files.
ENTRY_MUTANTS = {
    'original_intake_watcher_wrong_mode': ('local_execution_entry.py',
        '"project_intake":{"--watch-projects","--administrator-sid","--poll-seconds"},',
        '"project_intake":{"--watch-manifests","--administrator-sid","--poll-seconds"},'),
    'enrolled_service_ignore_definition_pin': ('local_execution_entry.py',
        'require(hashlib.sha256(task.Xml.encode("utf-8")).hexdigest()==entry["definition_sha256"],',
        'require(True,'),
    'ignore_inner_scheduler_code': ('local_execution_entry.py',
        'effective = inner if outer == 0x80020009 and inner is not None else outer',
        'effective = outer'),
    'conflate_connect_with_missing_registration': ('local_execution_entry.py',
        'elif stage in {"folder", "task"} and effective in {0x80070002, 0x80070003}:',
        'elif effective in {0x80070002, 0x80070003}:'),
    'misclassify_lost_instance_response': ('local_execution_entry.py',
        'if stage in {"run", "instance"}:', 'if stage == "run":'),
    'run_during_read_only_discovery': ('local_execution_entry.py',
        'report, _, _, _ = _lookup(policy_sha256)\n    return report',
        'report, task, _, _ = _lookup(policy_sha256)\n    if task is not None:\n        task.Run(None)\n    return report'),
    'hide_missing_strict_component': ('local_execution_entry.py',
        '"MISSING_COMPONENTS" if missing else "PRESENT_UNVERIFIED"',
        '"PRESENT_UNVERIFIED"'),
}

# Protocol and clock publication mutants exercise independent decision
# separation and recoverable FIRST initialization, not merely return codes.
LIVE_MUTANTS = {
    'live_client_ignore_original_receipt_drift': ('ua_live_authority.py',
        'and all(read(refs[k])==v for k,v in retained.items()))',
        'and read(refs["project_grant_trust"])==retained["project_grant_trust"])'),
    'live_client_ignore_commissioning_expiry': ('ua_live_authority.py',
        'return (now_ns()<original["statement"]["expires_ns"]',
        'return (True'),
    'live_stable_rebind_during_exchange': ('ua_live_authority.py',
        'return (local_process_identity(os.getpid())==instance',
        'return (_matches_live_instance(enrollment,local_process_identity(os.getpid()))'),
    'stable_pipe_ignore_instance_change': ('a04_pipe_host.py',
        'check(observe_pipe_server(handle)==actual,"live pipe server instance changed")',
        'check(True,"live pipe server instance changed")'),
    'worker_fact_ignore_actual_instance': ('ua_live_authority.py',
        'and observe_process(worker["pid"])==worker,',
        ','),
    'resource_fact_ignore_exclusion_inventory': ('ua_live_authority.py',
        'and obs["excluded_entries"]==sorted(e["entry_id"] for e in admission["excluded_entries"])',
        ''),
    'first_clock_accept_wrong_contract': ('ua_live_authority.py',
        'return (content_digest(payload)==content_digest(expected)',
        'return (True'),
    'clock_fact_ignore_writer_instance': ('ua_live_authority.py',
        'require(raw["host"]=={k:peer[k] for k in ("sid","pid","birth_ns")},',
        'require(True,'),
    'clock_fact_skip_retained_observation': ('ua_live_authority.py',
        'raw=verify_retained_clock_observation(receipt,payload,trial,case["clock_contract_sha256"],\n                                                  sid,now_ns=now_ns,protect=protect)',
        'raw=json.loads(receipt.read_bytes())'),
    'host_config_default_allow': ('ua_live_authority.py',
        'return isinstance(actual,dict) and content_digest(payload)==content_digest(actual)',
        'return True'),
    'host_config_external_dependency': ('ua_live_authority.py',
        'if kind!="ua_production_host_configuration":',
        'if True:'),
    'host_config_ignore_pinned_bytes': ('ua_live_authority.py',
        'actual=read_ref(ref,administrator_sid,protect=protect)',
        'actual=json.loads(path.read_bytes())'),
    'live_default_allow': ('ua_live_authority.py',
        'decision="ALLOW" if verdict is True else "DENY" if verdict is False else "HOLD"',
        'decision="ALLOW"'),
    'live_ignore_peer_drift': ('ua_live_authority.py',
        'require(observe_peer()==peer and self._recheck() is True,',
        'require(self._recheck() is True,'),
    'live_ignore_enrollment_revocation': ('ua_live_authority.py',
        'require(observe_peer()==peer and self._recheck() is True,',
        'require(observe_peer()==peer,'),
    'live_ignore_request_scope': ('ua_live_authority.py',
        'and request["protocol"]==PROTOCOL and request["scope"]==self.scope',
        'and request["protocol"]==PROTOCOL'),
    'live_accept_unenrolled_key': ('ua_live_authority.py',
        'and key.public_bytes(Encoding.Raw,PublicFormat.Raw)==\n                    private_key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw),',
        ','),
}
ROUTE_MUTANTS = {
    'strict_route_ignore_installed_adapter': ('native_first.py',
        'if installed is not None and route not in installed:', 'if False:'),
}
STRICT_ENTRY_MUTANTS = {
    'strict_entry_ignore_publication_directory': ('ua_host_entry.py',
        '        found=discover_published_strict_entry(root,supplied[2],case_id,operation_id)',
        '        return report'),
    'strict_entry_select_conflicting_publications': ('ua_host_entry.py',
        '        if len(candidates)!=1:',
        '        candidates=candidates[:1]\n        if len(candidates)!=1:'),
    'manifest_successor_ignore_original_operation': ('ua_host_entry.py',
        'and all(new["operations"].get(k)==v for k,v in old["operations"].items()))',
        'and True)'),
    'manifest_successor_ignore_sealed_original': ('ua_host_entry.py',
        'or y[:len(x)]!=x or (before["sealed"] and after!=before)):',
        'or y[:len(x)]!=x):'),

    'installed_scan_accept_ambiguous_manifest': ('ua_host_entry.py',
        '            if len(successors)!=1:\n                reports.append',
        '            if not successors:\n                successors=paths[:1]\n            if len(successors)!=1:\n                reports.append'),
    'strict_batch_stop_after_first_case': ('ua_host_entry.py',
        '    for cid in ids:\n        try:', '    for cid in ids[:1]:\n        try:'),
    'strict_batch_confuse_exception_with_not_run': ('ua_host_entry.py',
        'error_type=type(exc).__name__,error=str(exc),\n                                native_execution="UNKNOWN"))',
        'error_type=type(exc).__name__,error=str(exc),\n                                native_execution="NOT_RUN"))'),
    'strict_entry_block_existing_deployment_locator': ('ua_host_entry.py',
        'if scheduler_status not in {"NOT_FOUND_IN_QUERIED_SCOPE","BACKEND_UNAVAILABLE"}:',
        'if True:'),
    'strict_entry_bypass_uncertain_scheduler': ('ua_host_entry.py',
        'if scheduler_status not in {"NOT_FOUND_IN_QUERIED_SCOPE","BACKEND_UNAVAILABLE"}:',
        'if False:'),
    'strict_entry_ignore_locator_result': ('ua_host_entry.py',
        'status=match["status"]\n    return dict(result,status=status,match=dict(match,locator_source="LOCAL_DEPLOYMENT_LOCATOR"),',
        'status="FOUND_UNVERIFIED"\n    return dict(result,status=status,match=dict(match,status=status,locator_source="LOCAL_DEPLOYMENT_LOCATOR"),'),
    'strict_entry_ignore_pinned_bytes': ('ua_host_entry.py',
        'require(hashlib.sha256(raw).hexdigest()==ref["sha256"],',
        'require(True,'),
    'strict_entry_execute_uncertain_lookup': ('ua_host_entry.py',
        'require(report.get("status")=="FOUND_UNVERIFIED",',
        'require(True,'),
    'strict_entry_ignore_operation_identity': ('ua_host_entry.py',
        'require(_match_original_operation(config,case_id,operation_id) is not None,',
        'require(True,'),
}
SITE_LOCATOR_MUTANTS = {
    'site_unavailable_scheduler_ignores_durable_locator': ('ua_host_entry.py',
        'if scheduler_status not in {"NOT_FOUND_IN_QUERIED_SCOPE","BACKEND_UNAVAILABLE"}:',
        'if scheduler_status!="NOT_FOUND_IN_QUERIED_SCOPE":'),
    'site_unavailable_scheduler_uses_transient_hints': ('ua_host_entry.py',
        '    if scheduler_status=="BACKEND_UNAVAILABLE":', '    if False:'),
    'site_ignore_persisted_locator': ('ua_host_entry.py',
        '    if site is not None:', '    if False:'),
    'site_replace_original_locator': ('ua_site_locator.py',
        'require(original is None or original==value,"conflicting original machine site locator; reconcile")\n            if original is None:',
        'if True:'),
    'site_hide_scheduler_failure': ('ua_host_entry.py',
        'failure["entry_discovery"]=exc.entry_discovery', 'pass'),
}
SITE_PROVISION_MUTANTS = {
    'site_never_register_task': ('ua_site_provision.py',
        'folder.RegisterTaskDefinition(name,definition,2|32,spec["service_sid"],secret,logon,\n                        _sddl(admin,{spec["service_sid"],*intake_sids}))',
        'pass'),
    'site_ignore_original_definition_conflict': ('ua_site_provision.py',
        'require(_xml_identity(task.Xml)==expected and actual_logon==logon,',
        'require(actual_logon==logon,'),
    'site_ignore_definition_pin': ('ua_site_provision.py',
        'require(hashlib.sha256(raw).hexdigest()==ref["sha256"],"original task definition changed")',
        'require(True,"original task definition changed")'),
}
NATIVE_REVIEW_MUTANTS = {
    'native_review_serialize_distinct_providers': ('ua_native_review.py',
        'if dispatch and len({gateways[role].enrollment["provider_instance"] for role in bindings})==len(bindings):',
        'if False:'),
    'native_review_ignore_independent_denial': ('ua_native_review.py',
        'and decision["decision"]=="ALLOW",',
        ','),
}
PUBLICATION_RECOVERY_MUTANTS = {
    'delegate_ignore_original_archive': ('ua_node_delegation.py',
        'value=_read_original_publication(target,archive,validate,sid,protect)\n        if value is None:',
        'value=None\n        if value is None:'),
}
PUBLICATION_PROGRESS_MUTANTS = {
    'publication_require_retired_lane': ('ua_node_delegation.py',
        'if original_only or (purpose!="RESOURCE" and has_original):',
        'if original_only:'),
    'publication_never_restore': ('ua_node_delegation.py',
        '        request.update(live_authority=live)\n        return result("AWAITING_DELEGATE",publish_immutable_request(inbox,request,administrator_sid,protect=protect))',
        '        return None'),
    'publication_retry_disappeared_original': ('ua_node_delegation.py',
        'require(original_only and not has_original,"observed original signed publication disappeared; reconcile")',
        'require(original_only,"observed original signed publication disappeared; reconcile")'),
    'publication_ignore_original_signatures': ('ua_node_delegation.py',
        '            delegated_packet_signers(actual,trust,statement,node)\n            return True',
        '            return True'),
}

LIVE_CONTEXT_MUTANTS = {
    'trial_inventory_ignore_exact_transition': ('ua_live_authority.py',
        'require(payload==expected and old!=current,"exact original append transition required")',
        'require(old!=current,"exact original append transition required")'),
    'native_review_context_ignore_veto': ('ua_live_authority.py',
        'require(audit.get("response",{}).get("decision")=="ALLOW",',
        'require(True,'),
}
LIVE_RECOVERY_MUTANTS = {
    'scientific_ignore_original_intent': ('host_gateway.py',
        'saved[0]!=canonical(intent) or saved[1] is not None or saved[2] is not None:',
        'saved[1] is not None or saved[2] is not None:'),
    'scientific_accept_wrong_project_live_payload': ('ua_scientific_gateway.py',
        'if payload!=expected or not recheck():',
        'if not recheck():'),
}
SCIENCE_MUTANTS = {
    'scientific_live_dispatch_unprepared': ('ua_scientific_gateway.py',
        'if receipt_only:\n                # The fixed live pipe',
        'if False:\n                # The fixed live pipe'),
    'scientific_ignore_conflicting_findings': ('ua_scientific_gateway.py',
        'require(decision["decision"]==expected,"scientific decision contradicts its own findings")',
        'require(True,"scientific decision contradicts its own findings")'),
    'scientific_ignore_finding_locator': ('ua_scientific_gateway.py',
        'require(bool(row["evidence_sha256"]) and bool(row["locator"].strip()),',
        'require(True,'),

    'scientific_ignore_output_scope': ('ua_scientific_gateway.py',
        'and decision["scope_sha256"]==key',
        ''),
    'scientific_ignore_provider_receipt_authority': ('ua_scientific_gateway.py',
        'require(gateway.authority.verify("round12_worker_receipt",receipt) is True,',
        'require(True,'),
    'scientific_live_ignore_prepared_receipt': ('ua_scientific_gateway.py',
        'require(_prepared_receipts.get(key)==content_digest(receipt),',
        'require(True,'),
    'scientific_live_repeat_provider_readback': ('ua_scientific_gateway.py',
        'if receipt_only and _prepared_receipts is not None:',
        'if False:'),
}
NODE_MUTANTS = {
    'original_intake_response_loss_stops_scan': ('ua_host_entry.py',
        '        except EOFError as exc:\n            # The original publication/turn may already exist.',
        '        except TimeoutError as exc:\n            # The original publication/turn may already exist.'),
    'original_delegate_response_loss_stops_scan': ('ua_node_delegation.py',
        '        except EOFError as exc:\n            # The original publication/turn may already exist.',
        '        except TimeoutError as exc:\n            # The original publication/turn may already exist.'),
    'original_review_response_loss_stops_scan': ('ua_gateway_bootstrap.py',
        '        except EOFError as exc:\n            # The original publication/turn may already exist.',
        '        except TimeoutError as exc:\n            # The original publication/turn may already exist.'),
    'native_role_ignore_exact_launch': ('ua_gateway_bootstrap.py',
        'return payload==dict(role=role,project_sha256=s["project_sha256"],\n                        configuration=cfg,enrollment=e,roster=roster)',
        'return True'),
    'deployment_rebind_ignore_original_project': ('ua_host_entry.py',
        'require(new["project"]==project and all(new.get(k)==old.get(k) for k in (',
        'require(all(new.get(k)==old.get(k) for k in ('),
    'deployment_overwrite_original_commissioning_slot': ('ua_node_delegation.py',
        '    return variant\n\n\ndef read_project_artifact', '    return base\n\n\ndef read_project_artifact'),
    'scientific_roster_replace_original_task': ('ua_scientific_gateway.py',
        'require(prior is None or prior==task,"original scientific review task cannot be replaced")',
        'require(True,"original scientific review task cannot be replaced")'),
    'science_project_index_ignore_linkage': ('ua_scientific_gateway.py',
        'require(gateway.authority.verify("ua_scientific_project_index",dict(\n                    plan_sha256=gateway.authority.plan_sha256,project_index_sha256=project,\n                    isolation_index_sha256=isolation)) is True,',
        'require(True,'),
    'review_lane_ignore_exact_slot': ('ua_gateway_bootstrap.py',
        'and review_ref["path"]==str(path),"exact signed project review publication slot required")',
        ',"exact signed project review publication slot required")'),
    'scientific_bootstrap_ignore_signature': ('ua_gateway_bootstrap.py',
        '_signer(packet["review"],"independent_reviewer",trust,s)',
        'pass'),
    'project_review_ignore_scientific_deny': ('ua_scientific_gateway.py',
        'require(evaluator.verify(kind,statement) is True,"actual independent scientific project review not ALLOW")',
        'require(True,"actual independent scientific project review not ALLOW")'),
    'delegate_inbox_ignore_exact_request': ('ua_node_delegation.py',
        'and request_ref.get("path")==str(inbox/(request_ref["sha256"]+".json")),',
        ','),
    'delegate_publication_ignore_exact_slot': ('ua_node_delegation.py',
        'require(Path(ref["path"])==expected and str(ref["path"])==str(expected),',
        'require(True,'),
    'delegate_publication_ignore_resource_derivation': ('ua_node_delegation.py',
        'require(value==derived,"derived project resource receipt differs from original delegation")',
        'require(True,"derived project resource receipt differs from original delegation")'),
    'delegate_publication_ignore_conflict': ('ua_node_delegation.py',
        'require(validate(actual) is True,"conflicting original delegated artifact")',
        'require(True,"conflicting original delegated artifact")'),
    'node_delegate_ignore_first_scope': ('ua_node_delegation.py',
        '(case["clock_origin"]=="FIRST" and statement["allow_first"]))',
        '(case["clock_origin"]=="FIRST"))'),
    'node_delegate_ignore_resource_receipt': ('ua_node_delegation.py',
        'require(resource==derived,"derived project resource receipt differs from original delegation")',
        'require(True,"derived project resource receipt differs from original delegation")'),
    'node_delegate_ignore_writer_identity': ('ua_node_delegation.py',
        'and all(row["sid"]!=statement["delegate_sid"] for row in rows),',
        ','),
}
PROVIDER_RECOVERY_MUTANTS = {
    'provider_wait_ignore_persisted_terminal': ('codex_app_server.py',
        'if status in {"completed","failed","interrupted"}:',
        'if status in {"completed","failed","interrupted"} and self.events:'),
    'provider_wait_accept_pending_as_terminal': ('codex_app_server.py',
        'if status in {"completed","failed","interrupted"}:',
        'if status in {"completed","failed","interrupted","inProgress"}:'),
}

CLOCK_MUTANTS = {
    'clock_publish_before_commit': ('persistent_native_clock.py',
        '        staged=Path(name)\n        try:',
        '        staged=Path(name)\n        self.path.touch(exist_ok=False)\n        try:'),
    'clock_overwrite_racing_original': ('persistent_native_clock.py',
        '                os.link(staged,self.path)\n                staged.unlink()',
        '                os.replace(staged,self.path)'),
}


def run(root=ROOT):
    root=Path(root).resolve(); results=[]
    with tempfile.TemporaryDirectory(prefix='p2s-mutation-') as tmp:
        copy=Path(tmp)/'repo'
        shutil.copytree(root,copy,ignore=shutil.ignore_patterns('.git','.venv','runtime','runs','__pycache__','.pytest_cache','.hypothesis','dist','build'))
        campaigns = (
            ("scripts", ["tests/test_verification_gate.py"], MUTANTS),
            ("server", ["tests/test_pc10_delegated_run.py"], ENTRY_MUTANTS),
            ("server", ["tests/test_ua_live_authority.py"], LIVE_MUTANTS),
            ("server", ["tests/test_ua_live_authority.py"], LIVE_CONTEXT_MUTANTS),
            ("server", ["tests/test_ua_node_delegation.py"], NODE_MUTANTS),
            ("server", ["tests/test_ua_node_delegation.py"], PUBLICATION_RECOVERY_MUTANTS),
            ("server", ["tests/test_ua_publication_progress.py"], PUBLICATION_PROGRESS_MUTANTS),
            ("server", ["tests/test_ua_scientific_gateway.py"], SCIENCE_MUTANTS),
            ("server", ["tests/test_ua_scientific_gateway.py"], LIVE_RECOVERY_MUTANTS),
            ("server", ["tests/test_ua_gateway_review.py"], NATIVE_REVIEW_MUTANTS),
            ("server", ["tests/test_ua_host_entry.py"], STRICT_ENTRY_MUTANTS),
            ("server", ["tests/test_ua_site_locator.py"], SITE_LOCATOR_MUTANTS),
            ("server", ["tests/test_ua_site_provision.py"], SITE_PROVISION_MUTANTS),
            ("server", ["tests/test_native_first.py"], ROUTE_MUTANTS),
            ("server", ["tests/test_native_clock_terminal_settlement.py"], CLOCK_MUTANTS),
            ("server", ["tests/test_round12_app_protocol.py"], PROVIDER_RECOVERY_MUTANTS),
        )
        for directory, test, mutants in campaigns:
            cmd=[sys.executable,'-m','pytest','-q',*test]
            base=subprocess.run(cmd,cwd=copy,capture_output=True,text=True,timeout=120)
            if base.returncode: raise RuntimeError('Baseline failed: '+base.stdout[-3000:]+' '+base.stderr[-1000:])
            for name,(file,before,after) in mutants.items():
                p=copy/directory/file;original=p.read_text(encoding='utf-8')
                if original.count(before)!=1: raise RuntimeError('Mutation anchor missing or ambiguous: '+name)
                try:
                    changed=original.replace(before,after,1)
                    compile(changed,str(p),'exec')
                    p.write_text(changed,encoding='utf-8')
                    shutil.rmtree(p.parent/'__pycache__',ignore_errors=True)
                    result=subprocess.run(cmd,cwd=copy,capture_output=True,text=True,timeout=120)
                    status='KILLED' if result.returncode==1 and 'failed' in result.stdout else 'SURVIVED' if result.returncode==0 else 'ERROR'
                    results.append({'id':name,'status':status,'summary':result.stdout.splitlines()[-1] if result.stdout else result.stderr[-250:]})
                finally:
                    p.write_text(original,encoding='utf-8'); shutil.rmtree(p.parent/'__pycache__',ignore_errors=True)
    return {'status':'TARGETED_MUTATIONS_PASS' if all(r['status']=='KILLED' for r in results) else 'FAIL','mutants':results,'count':len(results),'killed':sum(r['status']=='KILLED' for r in results),'full_mutmut_campaign':'NOT_RUN'}

if __name__=='__main__':
    r=run();print(json.dumps(r,indent=2));raise SystemExit(0 if r['status']=='TARGETED_MUTATIONS_PASS' else 1)
