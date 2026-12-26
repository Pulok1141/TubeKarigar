import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fakes  # noqa: E402
from tubekarigar import clips, net, painter, pictures, server, services, voice  # noqa: E402, F401


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """Any attempt to reach a real address fails the test."""
    real = socket.socket.connect

    def connect(self, address):
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"a test tried to reach {address}")
        return real(self, address)
    monkeypatch.setattr(socket.socket, "connect", connect)


@pytest.fixture
def data(tmp_path, monkeypatch):
    for name, m in list(sys.modules.items()):  # every part of the app, also one that is added later: a test never writes into the real folder
        if name.startswith("tubekarigar") and hasattr(m, "DATA"):
            monkeypatch.setattr(m, "DATA", tmp_path / "data")
    monkeypatch.setattr(voice, "MODELS", tmp_path / "models")
    monkeypatch.setattr(net, "sleep", lambda s: None)
    pictures._search_rests[0] = clips._search_rests[0] = painter._next_turn[0] = 0.0
    monkeypatch.setattr(clips, "albums", clips.Albums())
    monkeypatch.setattr(painter, "WAIT", 0)
    monkeypatch.setattr(pictures, "albums", pictures.Albums())
    monkeypatch.setattr(net, "pace", net.Pace())
    monkeypatch.setattr(voice, "rest", lambda s: None)
    monkeypatch.setattr(net, "breaker", net.Breaker())
    monkeypatch.setattr(voice, "breaker", net.breaker)
    return tmp_path / "data"


@pytest.fixture
def fake(data, monkeypatch):
    f = fakes.Fake()
    old = dict(services.BASE)
    f.install(services.BASE)
    monkeypatch.setattr(voice, "_edge_one", fakes.fake_edge())
    yield f
    services.BASE.update(old)
    f.close()
