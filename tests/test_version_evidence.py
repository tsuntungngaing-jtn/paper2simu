import unittest
from scripts.version_evidence import compare


class VersionEvidence(unittest.TestCase):
    def test_observations(self):
        row=dict(connection="READBACK_AND_EXIT",version="24.2",build=10192,
                 api="0.43.0",observed_api="0.43.0",observed_version="2024 R2")
        self.assertEqual(compare(row),"UNKNOWN")
        self.assertEqual(compare(dict(row,observed_api="0.37")),"MISMATCH")
        self.assertEqual(compare(dict(row,observed_version="2024 R2 Build Id: 10192")),"MATCH")
        row=dict(connection="READBACK_AND_EXIT",version="23.1.0",build=10208,
                 observed_version="23.1.0 build 10208")
        self.assertEqual(compare(row),"MATCH")
        row=dict(connection="READBACK_AND_EXIT",version="6.3.0.290")
        self.assertEqual(compare(row),"UNKNOWN")
        self.assertEqual(compare(dict(row,observed_version="6.3.0.291")),"MISMATCH")
        self.assertEqual(compare(dict(row,observed_version="6.3.0.290")),"MATCH")
