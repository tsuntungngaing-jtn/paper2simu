import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from server.channel import METRICS, copy_solution, main


class ConnectionFreeze(unittest.TestCase):
    def test_copy_only_bound_artifacts(self):
        for solver, names in [('fluent',['result.cas.h5','result.dat.h5']), ('comsol',['result.mph'])]:
            with self.subTest(solver=solver), tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp)
                dest = src/'read'
                dest.mkdir()
                cfg = dict(model={},solver=solver,version='fixture',solve=True)
                metrics = dict.fromkeys(METRICS, 1.0)
                (src/'input.json').write_text(json.dumps(cfg))
                (src/'status.json').write_text(json.dumps(metrics))
                for name in names:
                    (src/name).write_bytes(name.encode())
                hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in src.iterdir() if p.is_file()}
                (src/'manifest.json').write_text(json.dumps(dict(exit_code=0,sha256=hashes)))
                self.assertEqual(metrics,copy_solution(src,dest,cfg))
                with self.assertRaises(ValueError):
                    copy_solution(src,dest,dict(cfg,version='different'))
                changed=dict(cfg,model={"other":1})
                (src/'input.json').write_text(json.dumps(changed))
                with self.assertRaisesRegex(ValueError,"changed input"):
                    copy_solution(src,dest,changed)
                (src/'input.json').write_text(json.dumps(cfg))
                (src/names[-1]).write_bytes(b'wrong')
                with self.assertRaises(ValueError):
                    copy_solution(src,dest,cfg)

    def test_fixture_timer_cannot_arm_on_read(self):
        example = Path(__file__).resolve().parents[1]/'examples/channel.json'
        with self.assertRaises(SystemExit):
            main(['comsol',str(example),'unused','--fixture-stop-after','1'])

    def test_checkpoint_precedes_results(self):
        root = Path(__file__).resolve().parents[1]
        for file, action in [('NativeComsol','NativeRecipe.results(m)'),('StandaloneComsol','if (first) quantities(m)')]:
            code = (root/'scripts'/(file+'.java')).read_text(encoding='utf8')
            self.assertNotIn("checkoutLicense",code)
            self.assertLess(code.index('m.save(checkpoint'),code.index(action))
