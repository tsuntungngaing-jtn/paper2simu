"""Windows Job integration. Executed in the required Windows offline job."""
from test_c4 import (
    exercise, pytest,
)


@pytest.mark.parametrize("fresh,version",[(False,"24.2"),(True,"24.2"),(True,"23.1"),(True,"23.1.0"),(True,"25.2")])
def test_autonomous(monkeypatch,fresh,version):
    exercise(monkeypatch,fresh,version,None)


@pytest.mark.parametrize("decision",["CHECK_MEASUREMENT","HOLD","ALTERNATIVE","missing"])
def test_no_fit(monkeypatch,decision):
    exercise(monkeypatch,True,"24.2",decision)
