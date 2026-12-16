"""No browser signal can extend the reader lifetime. Never contact Google."""
from pathlib import Path
import runpy
from types import SimpleNamespace
import pytest

src = runpy.run_path(str(Path(__file__).resolve().parents[1]/'tokyo_web_acceptance.py'))
driver = src['WebAcceptance']


@pytest.mark.parametrize('fault',['wrong-service','replaced','normal'])
def test_short_window(monkeypatch, fault, capsys):
    t = [0]
    clock = SimpleNamespace(monotonic=lambda:t[-1], sleep=lambda n:t.append(t[-1]+n))
    monkeypatch.setitem(driver.await_web.__globals__, 'time', clock)
    server = object.__new__(driver)
    server.created = {'other' if fault=='wrong-service' else 'primary': 'test'}
    server.inspect_service = lambda name:'new' if fault=='replaced' else 'pinned'
    if fault=='normal':
        server.await_web('pinned')
        assert t==[0,60,120,180,240]
        assert 'TOKYO_WEB_WINDOW_CLOSED' in capsys.readouterr().out
    else:
        with pytest.raises(src['T']['Stop']):
            server.await_web('pinned')
        assert t[-1] == (0 if fault=='wrong-service' else 60)
        assert 'TOKYO_WEB_WINDOW_CLOSED' not in capsys.readouterr().out
