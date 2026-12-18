import unittest,tempfile,time
from pathlib import Path
from unittest.mock import patch
from server.round_review import brief,annotate
from server.research_agent import respond

class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.doc={'improvement':{'research_agent':True}}
        self.trial=dict(asset='abc',point={'width':1},decision='KEEP',residuals={'dp':1},
            scores={'dp':dict(actual=12,reference=10,unit='Pa',definition='pressure drop',source='Fig A',status='FAIL')})
    def brief(self):return brief(self.root,self.doc,self.trial)
    def test_signed(self):
        self.assertEqual(self.brief()['checks'][0]['signed'],'2')
        self.assertEqual(self.brief()['references'][0]['id'],'PC9K2E')
    def test_zero(self):
        self.trial['scores']['dp']['reference']=0
        self.assertIsNone(self.brief()['checks'][0]['relative'])
    def test_nan(self):
        self.trial['scores']['dp']['actual']='NaN'
        self.assertEqual(self.brief()['mode'],'REVIEW_INPUT')
    def test_unknown(self):
        self.trial['scores']['dp']['definition']='optical wavelength'
        self.assertEqual(self.brief()['mode'],'REVIEW_SOURCE')
    def test_invalid(self):
        self.trial['decision']='INVALID'
        self.assertEqual(self.brief()['mode'],'REVIEW_NATIVE')
    def test_changes(self):
        import copy
        x=copy.deepcopy(self.trial);x['point']={'width':2,'angle':4};x['scores']['dp']['actual']=9
        r=annotate(self.root,self.doc,[self.trial,x])
        self.assertEqual(r['checks'][0]['change_in_abs_gap'],'-1')
        self.assertEqual(len(r['changed']),2)
    def answer(self,reason,query='pressure drop'):
        note=dict(asset='abc',submission_ns=1,fields={'width':dict(action='ASSUMPTION',bounds=[0,3])},unresolved=[],domains=['flow'],failures=[],scores=self.trial['scores'],paper_matches=[],knowledge={})
        out=dict(history=[self.trial],best=self.trial)
        with patch('server.research_agent.consult',return_value=dict(action='trial',query=query,reason=reason,field='width',value=2)) as mock:
            respond(self.root,self.doc,self.root,{},note,out,{'width':1.5},'geometry','c',time.time_ns()+10**10,False)
            self.assertIn('round_review',mock.call_args.args[0])
        return note['agent']['applied']
    def test_linked(self):self.assertTrue(self.answer('PC9K2E test width at fixed taps, reject if discrepancy rises'))
    def test_unlinked(self):self.assertFalse(self.answer('synthetic alternative'))
    def test_wrong_card(self):self.assertFalse(self.answer('PC9K4E','bulk temperature'))
    def test_unrelated_lookup(self):self.assertFalse(self.answer('PC9K2E','bulk temperature'))
