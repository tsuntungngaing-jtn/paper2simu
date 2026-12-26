import unittest
from server.paired_sensitivity import analyse,reconcile
def case(f=lambda x:2*x+4):
    return dict(bounds={'d':[0,2]},refs={'p':10},rows=[dict(id=str(i),x={'d':v},y={'p':f(v)}) for i,v in enumerate([1,0,2,.5,1.5])])
class Test(unittest.TestCase):
    def test_linear(self):
        r=analyse(case());a=r['diagnostics']['d']
        self.assertEqual(a['flags']['p'],'SIGN_CONSISTENT')
        self.assertEqual(a['pairs'][0]['slope'],[2])
        self.assertTrue(0<=r['proposal']['x']['d']<=2)
        self.assertEqual(r['proposal']['method'],'continuous_GP_EI')
        self.assertIn('actual_delta',reconcile(r,dict(x=r['proposal']['x'],y={'p':7}),{'p':10})['p'])
    def test_turn(self):
        self.assertEqual(analyse(case(lambda x:(x-1)**2))['diagnostics']['d']['flags']['p'],'UNSTABLE_OR_FLAT')
    def test_missing(self):
        d=case();d['rows']=d['rows'][:1]
        self.assertEqual(analyse(d)['proposal']['method'],'paired_probe')
    def test_cutoff(self):
        d=case(lambda x:11.5)
        self.assertNotIn('stop',analyse(d))
        self.assertEqual(analyse(case(lambda x:11.499))['stop'],'ALL_METRICS_WITHIN_TOLERANCE')
    def test_noise(self):
        d=case();d['noise']={'p':2.2}
        self.assertEqual(analyse(d)['stop'],'HOLD_CHECK_NUMERICAL_DRIFT')
    def test_guard(self):
        for extra in [dict(roles={'d':'fixed'}),dict(refs={'p':0}),dict(bounds={'d':[0,1]}),dict(bounds={'d':[0,float('inf')]})]:
            with self.assertRaises(ValueError):analyse({**case(),**extra})
        d=case();d['rows'][2]['x']={'d':1}
        with self.assertRaises(ValueError):analyse(d)
    def test_protection(self):
        d=case();d['refs']['r']=1
        for i,r in enumerate(d['rows']):r['y']['r']=1 if i==0 else 1.3
        self.assertEqual(analyse(d)['incumbent'],'0')
    def test_rank(self):
        d=case();d['bounds']['b']=[0,1]
        for r in d['rows']:r['x']['b']=.5
        self.assertTrue(analyse(d)['identifiability_warning'])
if __name__=='__main__':unittest.main()
