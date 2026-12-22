from pathlib import Path
import tempfile,json,unittest
from server import checkpoint_continue as cc
class Proof(unittest.TestCase):
 def test_early(self):
    with tempfile.TemporaryDirectory() as d:
        d=Path(d)
        for start,n in [(90,243),(450,523)]:
            row=dict(supervisor_pid=22,job_root_pid=11,deadline_ns=70)
            a=dict(before=start,after=n,pid=1,pair={'a':'hash'})
            b=dict(before=n,after=n,pid=2,opened_pair=a['pair'])
            saved=dict(valid=True,count=n,last=n,points=[start,n])
            lines=[f'{i} 1e-4 2e-5 3e-9 0:00:00 {1000-i}' for i in range(start+1,n+1)]+[f'! {n} solution is converged']
            def verify(lines=lines,row=row,b=b):
                for k,v in dict(before=saved,after=saved,intent=dict(original_job=11,supervisor=22,deadline_ns=70,step=start),residuals=dict(start=start,lines=lines)).items():
                    (d/(k+'.json')).write_text(json.dumps(v))
                cc.confirm_early(d,row,a,b,1000)
            verify()
            for bad in [lines[:-1],lines[1:],lines[:2]+lines[3:],lines+lines[-1:],lines[:1]+['junk']+lines[1:]]:
                with self.assertRaises(ValueError):verify(bad)
            with self.assertRaises(ValueError):verify(row=dict(row,deadline_ns=99))
            with self.assertRaises(ValueError):verify(b=dict(b,opened_pair={}))
import test_adaptive_channel as template
from unittest.mock import patch
class Empty(template.Adaptive):
 def test_exhausted(self):
    original=template.ac.propose
    def depleted(doc,bounds,history,best):
        if len(history)>1:return None,'EXHAUSTED'
        return original(doc,bounds,history,best)
    with patch.object(template.ac,'propose',side_effect=depleted):
        super().test_generated()


 def test_cli_lost(self):
    from server import campaign,local_cases,science_workflow
    original=template.ac.propose
    def depleted(doc,bounds,history,best):
        if len(history)>1:return None,'EXHAUSTED'
        return original(doc,bounds,history,best)
    self.setup_case()
    with patch.object(template.ac,'propose',side_effect=depleted),patch.object(template.fixture.builder,'command',return_value=self.fake) as build,patch.object(local_cases,'command',return_value=self.t.cmd) as solve,patch('server.study_stop.ensure',side_effect=self.stop),patch('server.research_agent.consult',side_effect=OSError('offline')):
        _,folder,_,_=campaign.one(self.t.task,True,True,dict(authorized=True))
        state=science_workflow.read(folder/'improvement.json')
        self.assertEqual(state['state'],'HOLD_AGENT_REVIEW')
        self.assertEqual(state['agent_review']['mode'],'LOCAL_RULES')
        self.assertFalse(state['agent_review']['applied'])
        self.assertEqual(state['agent_review']['next_action'],'RETRY_REQUIRED_CONSULTATION')
        self.assertEqual((build.call_count,solve.call_count),(0,2))
