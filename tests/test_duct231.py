import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from server import duct231, fluent_round as fr


def session_fixture():
    from types import SimpleNamespace
    session = MagicMock()
    session.get_fluent_version.return_value = "23.1.0"
    settings = session.settings
    setup = settings.setup
    setup.models.viscous.model.return_value = 'laminar'
    setup.models.energy.enabled.return_value = False
    setup.cell_zone_conditions.return_value = {'fluid':{'duct-air':{'material':'air'}}}
    setup.boundary_conditions.return_value = {
        'wall':{'walls':dict(motion_bc='Stationary Wall',shear_bc='No Slip')},
        'velocity_inlet':{'inlet':dict(vmag=dict(value=1.5))},
        'pressure_outlet':{'outlet':dict(gauge_pressure=dict(value=0))}}
    setup.materials.fluid['air'].return_value = dict(density=dict(value=1),viscosity=dict(value=.00001))
    settings.solution.methods.p_v_coupling.flow_scheme.return_value = 'SIMPLE'
    settings.solution.initialization.set_defaults.return_value = {
        k:0 for k in ['x-velocity','y-velocity','z-velocity','pressure']}
    reports = settings.solution.report_definitions
    reports.surface.get_object_names.return_value = []
    rows = {}
    def item(name):
        if name not in rows:
            fields = rows[name] = MagicMock()
            for field in (fields.surface_names, fields.report_type, fields.field):
                field.get_state.side_effect = lambda x=field:x.set_state.call_args.args[0]
        return rows[name]
    reports.surface.__getitem__.side_effect = item
    reports.compute.return_value = [{'round-pin':[12,0]},{'round-pout':[2,0]}]
    return session


class DuctTests(unittest.TestCase):
    def setUp(self):
        self.plan = dict(profile=duct231.PROFILE, reports=duct231.REPORTS,iterations=1500,
                         operation_id='synthetic',duct=dict(Dh_m=.001,Re=100,rho=1,mu=.00001,
                                                           U_m_s=1.5,xi_out=10))

    def test_zero_and_reports(self):
        if os.name!="nt":
            from contextlib import contextmanager
            @contextmanager
            def locked_fixture(path):
                before=path.read_bytes()
                try:
                    yield
                finally:
                    self.assertEqual(path.read_bytes(),before)
            lock=patch("server.windows_job.lock_input",locked_fixture)
            lock.start()
            self.addCleanup(lock.stop)
        first,second = session_fixture(),session_fixture()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            case=root/'current.cas.h5'
            case.write_bytes(b'mock')
            fr.publish(root/'plan.json',dict(self.plan,case_sha256=fr._hash(case)))
            fr.publish(root/'release.json',dict(operation_id='synthetic',deadline_ns=10**20))
            fr.publish(root/'settled.json',dict(recorded=True))
            fr.publish(root/'observed.json',{})
            def save(path):
                self.assertEqual(path,'result.cas.h5')
                (root/path).write_bytes(b'case')
                (root/'result.dat.h5').write_bytes(b'data')
            first.tui.file.write_case_data.side_effect=save
            with patch.object(Path,'cwd',return_value=root), patch.object(fr,'launch',side_effect=[first,second]), patch.object(fr.subprocess,'run'):
                fr.worker('solve')
                fr.worker('reopen')
            first.tui.solve.initialize.initialize_flow.assert_called_once()
            first.settings.solution.initialization.hybrid_initialize.assert_not_called()
            first.settings.solution.run_calculation.iterate.assert_called_once_with(iter_count=1500)
            second.settings.solution.run_calculation.iterate.assert_not_called()
            self.assertAlmostEqual(fr.read(root/'readback.json')['endpoints']['fappRe'],1/3)

            receipt=fr.read(root/'readback.json')
            self.assertIsNone(receipt['additional_iterations'])
            self.assertFalse(receipt['endpoints']['figure_acceptance'])

    def test_report_scope(self):
        for extra in ["round-pin","whole-figure"]:
            with self.assertRaises(ValueError):
                duct231.endpoints([{"round-pin":[1],"round-pout":[0]},{extra:[2]}],self.plan["duct"])

    def test_wrong_energy(self):
        session=session_fixture()
        session.settings.setup.models.energy.enabled.return_value=True
        with self.assertRaises(ValueError):
            duct231.initialize(session,self.plan)

    def test_nonzero_initial(self):
        session=session_fixture()
        session.settings.solution.initialization.set_defaults.return_value['z-velocity']=1
        with self.assertRaises(ValueError):
            duct231.initialize(session,self.plan)

    def test_bad_pressure(self):
        with self.assertRaises(ValueError):
            duct231.endpoints([{'round-pin':[float('nan')]},{'round-pout':[0]}],self.plan['duct'])
