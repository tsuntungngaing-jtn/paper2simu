import json,os
from pathlib import Path
from unittest.mock import patch
import test_channel_revision as fixture
from server import adaptive_channel as ac, attended_revision as ar, improve_case as loop
from server import local_cases as local, science_workflow as wf

class Adaptive(fixture.ChannelRebuild):
    def setup_case(self,budget=2,agent=True):
        t=self.t
        root=self.root
        os.environ['LOCALAPPDATA']=str(root)
        (root/'article.txt').write_text('Synthetic test, base thickness unreported.')
        (root/'seed.cas.h5').write_bytes(b'seed')
        sha=local.fr._hash
        import hashlib
        parent=hashlib.sha256(b'mock baseline').hexdigest()
        seed=sha(root/'seed.cas.h5')
        plan=dict(t.f.plan,case_id='A',operation_id='A',paper='paper',solver='fluent',
                  case='prepared.cas.h5',case_sha256=parent)
        t.f.path.write_text(json.dumps(plan))
        t.doc.update(operation_id='A',prepared_study=True,paper_file='article.txt')
        t.doc['revision']['stop_receipt']='stop-drill/stop.json'
        t.doc['improvement'].update(research_agent=agent,max_revisions=budget,prepared=[
            dict(case='seed.cas.h5',point=dict(base_m=.0002),sha256=seed,
                 parent_sha256=parent,source='fixture',origin='NEW_FROM_PAPER')],
            after_prepared=dict(authorized=True,builder='channel',axis='base_m',excluded_values=[],
                hypothesis='thermal resistance',prediction='temperature increases',
                evidence='synthetic',falsifier='no change'))
        self.t.cmd=[s.replace('100 if Path("current.cas.h5").read_bytes().startswith(b"fixture") else 150',
            '170 if Path("current.cas.h5").read_bytes().startswith(b"fixture") else (125 if Path("current.cas.h5").read_bytes()==b"seed" else 150)') for s in t.cmd]
        from server import online_admission
        import socket
        t.write()
        (root/'reproduction-task.md').write_text('Synthetic only')
        task=root/'fixture-batch.json'
        task.write_text(json.dumps(dict(crosscheck=dict(host="LAB-FLUENT242",
            sources={k:'synthetic only' for k in ['PC7','PC8','PC10']}))))
        with patch.object(t,'baseline'):
            self.start()
        with patch.object(online_admission,"socket") as host:
            host.gethostname.return_value="LAB-FLUENT242"
            online_admission.admit(task,[t.task],wf.read,True)
            with self.assertRaisesRegex(ValueError,"PRIOR_RESERVATION_HOLD"):
                online_admission.admit(task,[t.task],wf.read,True)
        return plan

    def stop(self,p):
        from server import campaign
        from test_case_revision import synthetic_stop
        root=self.root
        base,=campaign.ledger_rows(p)
        synthetic_stop(root,base,self.t.proof)
        self.t.pin=(next(root.glob('.paper2simu-science/*/submitted.json'))).read_bytes()
        stop=root/'stop-drill'
        stop.mkdir()
        for n in ['proof.json','simulated-stop.json']:
            (stop/('stop.json' if n=='proof.json' else n)).write_bytes((root/n).read_bytes())

    def test_generated(self):
        plan=self.setup_case()
        t=self.t
        with patch.object(fixture.builder,'command',return_value=self.fake) as build,patch.object(local,'command',return_value=t.cmd) as solve:
            from server import campaign
            answer=dict(action="trial",field="base_m",value=.00028,
                        query="bulk temperature",reason="PC9K4E: verify bulk temperature weighting, test base thickness alone and reject if thermal error grows")
            with patch("server.study_stop.ensure",side_effect=self.stop),patch("server.research_agent.consult",return_value=answer) as consult:
                report,t.folder,result,compiled=campaign.one(t.task,True,True,dict(authorized=True))
            self.assertEqual(report['native_state'],'CLOSED')
            self.assertEqual(consult.call_count,1)
            r=wf.read(t.folder/'improvement.json')
            print('result',result['state'],r.get('reason'),[i['decision'] for i in r['history']])
            self.assertEqual([i['decision'] for i in r['history']],['KEEP','KEEP','REVERT'])
            self.assertEqual((build.call_count,solve.call_count),(1,3))
            self.assertEqual(r["history"][-1]["point"],{"base_m":.00028})
            self.assertTrue(r["history"][-1]["analysis"]["source_review"]["applied"])
            base,rows=loop.history(self.root,plan)
            audit=ar.audit(t.task,[base,*rows],dict(state=r['state'],native='CLOSED'))
            self.assertTrue(r["history"][-1]["analysis"]["linear_estimate"])
            self.assertIsNotNone(r["history"][-1]["observed"]["bulk"]["forecast_error"])
            self.assertEqual(audit['rounds'][-1]['selected'],rows[0]['input_sha256'])
            self.assertEqual(loop.run(compiled,True)['new_submissions'],0)
            self.assertEqual((build.call_count,solve.call_count),(1,3))
            self.assertEqual(wf.read(t.folder/"model-decisions.json")["rounds"][-1]["decision"],"REVERT")
            import copy
            changed=copy.deepcopy(t.doc)
            changed["improvement"]["after_prepared"]["excluded_values"]=[.0003]
            proposed,_=ac.propose(changed,{"base_m":[.0002,.0003]},r["history"][:2],r["history"][1])
            self.assertNotEqual(proposed,{"base_m":.0003})
            self.assertEqual(t.pin,(t.folder/'submitted.json').read_bytes())
            with self.assertRaises(ValueError):
                ac.reservation(plan,rows[1]['input_sha256'],create=True)
            for bad in [dict(readback={'additional_iterations':None}),dict(submissions=2),dict(state='SUBMITTED')]:
                with self.assertRaises(ValueError):
                    ac.check_row(dict(rows[-1],**bad),base)
            for diff in [dict(deadline_ns=0),dict(submissions=2),dict(revision_of='stale'),dict(metrics={}),dict(active_at_close=1)]:
                with self.assertRaises(ValueError):
                    ar.audit(t.task,[base,rows[0],dict(rows[-1],**diff)],dict(state=r['state'],native='CLOSED'))
            with self.assertRaises(ValueError): ac.clock(dict(base,watch_end_tick=0))
            with self.assertRaises(ValueError): ac.check_point(t.doc,{'base_m':.00025},{'base_m':.1})
            t.doc['improvement']['after_prepared']['authorized']=False
            with self.assertRaises(ValueError): ac.contract(self.root,t.doc)


    def test_exhausted_again(self):
        from server import campaign
        self.setup_case(budget=3,agent=False)
        t=self.t
        with patch.object(fixture.builder,'command',return_value=self.fake) as build,patch.object(local,'command',return_value=t.cmd) as solve,patch("server.study_stop.ensure",side_effect=self.stop),patch("server.research_agent.consult",side_effect=AssertionError):
            result,folder,follow,_=campaign.one(t.task,True,True,dict(authorized=True))
            rows=campaign.ledger_rows(t.task)
            audit=ar.audit(t.task,rows,dict(state=follow['state'],native=result['native_state']))
            self.assertEqual((build.call_count,solve.call_count),(2,4))
            self.assertEqual(len(set(x['input_sha256'] for x in rows)),4)
            self.assertEqual(len(set(x['deadline_ns'] for x in rows)),1)
            self.assertEqual([x['decision'] for x in audit['rounds']],['KEEP','KEEP','REVERT','REVERT'])
            print('multi',[(x['point'],x['decision']) for x in audit['rounds']])
            log=wf.read(folder/'model-decisions.json')
            self.assertEqual(log['rounds'][-1]['analysis']['source_review']['mode'],'LOCAL_RULES')
            self.assertEqual(log['rounds'][-1]['selected_after'],rows[1]['input_sha256'])

    def test_untrusted_agent(self):
        from server import campaign
        self.setup_case()
        t=self.t
        answer=dict(action='trial',field='base_m',value=91,query='energy balance',reason='outside')
        with patch.object(fixture.builder,'command',return_value=self.fake),patch.object(local,'command',return_value=t.cmd),patch('server.study_stop.ensure',side_effect=self.stop),patch('server.research_agent.consult',return_value=answer):
            _,folder,_,_=campaign.one(t.task,True,True,dict(authorized=True))
            last=wf.read(folder/'model-decisions.json')['rounds'][-1]
            self.assertFalse(last['analysis']['source_review']['applied'])
            self.assertEqual(last['point'],{'base_m':.0003})
            print('out of bounds suggestion rejected')

    def test_modified_template(self):
        from server import campaign
        self.setup_case()
        (self.root/'template.json').write_text('{}')
        with patch.object(local,'command',side_effect=AssertionError):
            with self.assertRaises(ValueError):
                ar.candidates(self.t.task,self.t.doc,wf.read(self.t.f.path))
            self.assertFalse(campaign.ledger_rows(self.t.task))
