"""Offline geometry and input invariants. No solver starts here."""
import json
from pathlib import Path
import tempfile
import unittest
from server.channel import compile_case, heat_diagnostics
from server.channel_mesh import write_mesh


class Channel(unittest.TestCase):
    def setUp(self):
        self.raw=json.loads((Path(__file__).resolve().parents[1]/"examples/channel.json").read_bytes())

    def test_reference(self):
        p=compile_case(self.raw)
        self.assertAlmostEqual(p["mass_kg_s"],6.675e-5)
        self.assertAlmostEqual(p["power_w"],.06)
        self.assertAlmostEqual(p["velocity_m_s"],.13390170511534605)
        self.assertNotIn("dh_m",self.raw)

    def test_bulk_energy_uses_measured_outlet_flow(self):
        p = compile_case(self.raw)
        receipt = dict(inlet_k=298.15, outlet_bulk_k=298.35, outlet_area_k=299.,
                       inlet_kg_s=6.675e-5, outlet_kg_s=6.5e-5, applied_w=.06)
        d = heat_diagnostics(p, receipt)
        self.assertAlmostEqual(d["bulk_rise_k"], .2)
        self.assertAlmostEqual(d["advected_rise_w"], 6.5e-5 * 4180 * .2)
        self.assertAlmostEqual(d["ideal_rise_at_target_flow_k"], .06 / (6.675e-5 * 4180))
        self.assertAlmostEqual(d["mass_difference_kg_s"], 1.75e-6)

    def test_rejections(self):
        for diff in [dict(base_m=0),dict(re=True),dict(cells=[2,2,0,1]),
                     dict(iterations=-1),dict(command="unused"),dict(re=float("inf"))]:
            with self.assertRaises(ValueError):
                compile_case(dict(self.raw,**diff))

    def test_structured_mesh(self):
        for nx,ny,nf,ns in [(2,3,4,1),(36,8,6,3)]:
            p=compile_case(dict(self.raw,cells=[nx,ny,nf,ns]))
            with tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/"channel.msh"
                info=write_mesh(p,path)
                nz=nf+ns
                self.assertEqual(info["cells"],nx*ny*nz)
                self.assertEqual(info["nodes"],(nx+1)*(ny+1)*(nz+1))
                self.assertEqual(info["faces"],3*nx*ny*nz+nx*ny+ny*nz+nx*nz)
                text=path.read_text()
                self.assertIn(" solid base)",text)
                self.assertIn(" wall contact)",text)
                self.assertIn(" wall heater)",text)
                with self.assertRaises(FileExistsError):
                    write_mesh(p,path)
