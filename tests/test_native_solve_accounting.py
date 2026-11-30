import unittest
from server.native_solve_accounting import project, NS

H="a"*64
def interval(run, a, b, slot="1", op=None):
    return dict(case_id="paper-case",operation_id=op or run,native_run_id=run,interval_id=slot,
                start_ns=a*NS,end_ns=None if b is None else b*NS,
                start_evidence_sha256=H,end_evidence_sha256=None if b is None else H)

class NativeSolveAccountingTests(unittest.TestCase):
    def projection(self,rows,complete=True):
        return project(case_id="paper-case",budget_seconds=14400,intervals=rows,inventory_complete=complete)
    def test_retries_endpoints_and_gaps(self):
        a=interval("narrow",100,160)
        b=interval("wide",1000,1200)
        c=interval("retry",5000,5010)
        out=self.projection([a,b,a,c])
        self.assertEqual(out["verified_elapsed_ns"],270*NS)
        self.assertEqual(out["remaining_settled_ns"],14130*NS)
        self.assertEqual(out["duplicate_receipts"],1)
        self.assertFalse(out["native_execution_authorized"])
    def test_disconnect_and_incomplete_inventory(self):
        for rows,complete in [([interval("running",10,None)],True),([],False)]:
            out=self.projection(rows,complete)
            self.assertIsNone(out["remaining_settled_ns"])
            self.assertEqual(out["state"],"HOLD_UNSETTLED_HISTORY")
    def test_exhaustion_and_overrun(self):
        out=self.projection([interval("long",1,14501)])
        self.assertEqual(out["state"],"EXHAUSTED")
        self.assertEqual(out["remaining_settled_ns"],0)
        self.assertEqual(out["overrun_ns"],100*NS)
    def test_conflicting_and_overlapping_receipts(self):
        for rows in ([interval("a",1,2),interval("a",1,3)],
                     [interval("a",1,10),interval("b",2,3)],
                     [interval("a",1,2),interval("a",3,4,slot="2",op="other")]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):
                self.projection(rows)
    def test_missing_evidence_wrong_case_and_clock_regression(self):
        a=interval("a",10,20)
        for row in (dict(a,end_evidence_sha256=None),dict(a,case_id="other"),
                    dict(a,end_ns=5*NS),dict(a,start_ns=True)):
            with self.subTest(row=row),self.assertRaises(ValueError):
                self.projection([row])
    def test_empty_verified_history(self):
        out=self.projection([])
        self.assertEqual(out["remaining_settled_ns"],14400*NS)
        self.assertFalse(out["hard_stop_verified"])
