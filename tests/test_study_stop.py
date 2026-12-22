import json
import time
import sys

import pytest
from server import study_stop, case_revision

TRACE = """Hybrid initialization is done.
  iter continuity x-velocity y-velocity z-velocity energy k epsilon time/iter
""" + "".join("  %d " % n + " 1.1234e-02" * 7 + " 0:02:06 158\n" for n in (1, 2))


def test_not_initialization():
    assert study_stop.iteration(TRACE) == 2
    assert not study_stop.iteration(TRACE.split("\n", 1)[1])
    assert not study_stop.iteration(TRACE.replace("continuity", ""))
    assert not study_stop.iteration(TRACE.replace("  1 ", ""))
