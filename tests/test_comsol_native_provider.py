"""Offline MPh protocol fixtures; never initialize a JVM or consume a seat."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
import numpy as np
from server.comsol_native_provider import read_saved_scalar
from server.review_authority import ReviewAuthority

class Node:
    def __init__(self, tag, bound=None, empty=False):
        self._tag=tag
        self.bound=bound
        self.java=Mock()
        self.java.isEmpty.return_value=empty
    def tag(self): return self._tag
    def properties(self): return {"solution":self.bound}
    def property(self,key): return self.bound

class Model:
    def __init__(self):
        self.dataset=Node("dset1","sol1")
        self.solution=Node("sol1")
        self.evaluate=Mock(return_value=np.array([42.]))
        self.solve=Mock(side_effect=AssertionError("solve attempted"))
        self.save=Mock(side_effect=AssertionError("save attempted"))
    def __truediv__(self,name):
        return {"datasets":[self.dataset],"solutions":[self.solution]}[name]

class ComsolSavedReadTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path=Path(tmp.name).resolve()/"saved.mph"
        path.write_bytes(b"synthetic fixture")
        self.model=Model()
        self.client=Mock()
        self.client.standalone=True
        self.client.version="6.4"
        self.client.models.return_value=[]
        self.client.load.return_value=self.model
        self.observation={"isolated":True,"solver_build":"fixture","session_id":"fixture-id"}
        self.request=dict(model_path=path,manifest={"mph_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                           "solver_version":"6.4","solver_build":"fixture"},
                          expression="aveop1(T)",unit="K",dataset_tag="dset1",solution_tag="sol1",
                          inner=1,outer=1,authority=ReviewAuthority("x","y",lambda k,p:True),
                          observe_client=lambda c:dict(self.observation))
    def run_read(self,**updates):
        return read_saved_scalar(self.client,**dict(self.request,**updates))
    def test_scalar_no_solve_and_cleanup(self):
        result=self.run_read()
        self.assertEqual(result["value"],42.)
        self.assertFalse(result["solve_invoked"])
        self.assertFalse(result["mcp_used"])
        self.assertEqual(result["scientific_status"],"NOT_RUN")
        self.model.evaluate.assert_called_once_with("aveop1(T)",unit="K",dataset=self.model.dataset,inner=[1],outer=1)
        self.model.solve.assert_not_called()
        self.model.save.assert_not_called()
        self.client.remove.assert_called_once_with(self.model)
    def test_refuse_unreviewed_or_busy(self):
        with self.assertRaises(ValueError):
            self.run_read(authority=ReviewAuthority("x","y",lambda k,p:False))
        self.client.models.return_value=[self.model]
        with self.assertRaises(PermissionError): self.run_read()
        self.client.load.assert_not_called()
    def test_reject_wrong_solution_and_cleanup(self):
        self.model.dataset.bound="sol2"
        with self.assertRaises(ValueError): self.run_read()
        self.model.evaluate.assert_not_called()
        self.client.remove.assert_called_once_with(self.model)
    def test_reject_non_scalar(self):
        self.model.evaluate.return_value=np.array([1.,2.])
        with self.assertRaises(ValueError): self.run_read()
        self.client.remove.assert_called_once_with(self.model)
    def test_refuse_changed_source(self):
        self.request["model_path"].write_bytes(b"changed")
        with self.assertRaises(ValueError): self.run_read()
        self.client.load.assert_not_called()
