"""Der SMTP-Listener und die Test-Listener fragen nie den Rechnernamen per DNS.

⚠️ aiosmtpd ruft `socket.getfqdn()` auf, wenn kein Servername gesetzt ist, und zwar bei jeder neuen
Verbindung. Auf einem Rechner mit langsamer Namensauflösung wartet der erste Client dann bis zu einer
halben Minute auf die Begrüßung (gemessen: 35 s). Deshalb:
* Das Relay setzt den Namen der Begrüßung selbst: der eingestellte Hostname, sonst der Rechnername.
* Jeder Controller in den Tests bekommt ein festes `server_hostname`, damit die Tests nicht vom
  Rechnernamen abhängen. Ein neuer Controller ohne ihn lässt diesen Test fehlschlagen.
* Im Programmcode steht kein `getfqdn()` mehr.
Gegenprobe: jede Regel wird an einer veränderten Fassung vorgeführt."""
import re
import socket
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
APP = TESTS.parent / "app"


def _controller_ohne_servername(text: str) -> list[str]:
    fehlt = []
    for m in re.finditer(r"\bController\(", text):
        tiefe, i = 1, m.end()
        while i < len(text) and tiefe:
            tiefe += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
        if "server_hostname" not in text[m.end():i]:
            fehlt.append(text[max(0, m.start() - 40):m.end() + 30].replace("\n", " "))
    return fehlt


def test_jeder_test_controller_hat_einen_servernamen():
    schlecht = {p.name: f for p in sorted(TESTS.glob("test_*.py"))
                if p.name != Path(__file__).name and (f := _controller_ohne_servername(p.read_text("utf-8")))}
    assert schlecht == {}


def test_gegenprobe_controller_ohne_servername_wird_gefunden():
    assert _controller_ohne_servername('c = Controller(h, hostname="127.0.0.1", port=1)') != []
    assert _controller_ohne_servername('c = main._LenientController(R(), hostname="x", server_hostname="localhost")') == []


def test_programmcode_ruft_getfqdn_nicht_auf():
    assert _getfqdn_aufrufe() == []


def _getfqdn_aufrufe(quelle: dict[str, str] | None = None) -> list[str]:
    """Aufrufe von getfqdn im Code (Syntaxbaum: Kommentare und Texte zählen nicht)."""
    import ast
    quellen = quelle or {p.name: p.read_text("utf-8") for p in sorted(APP.rglob("*.py"))}
    return [f"{n}:{k.lineno}" for n, t in quellen.items() for k in ast.walk(ast.parse(t))
            if isinstance(k, ast.Call) and getattr(k.func, "attr", getattr(k.func, "id", "")) == "getfqdn"]


def test_gegenprobe_getfqdn_im_code_wird_gefunden():
    assert _getfqdn_aufrufe({"x.py": "import socket\nname = socket.getfqdn()\n"}) == ["x.py:2"]
    assert _getfqdn_aufrufe({"x.py": "# socket.getfqdn()\ns = 'getfqdn()'\n"}) == []


def _begruessung_ohne_dns(monkeypatch):
    import main
    import settings_store

    def verboten(*a, **k):
        raise AssertionError("socket.getfqdn() aufgerufen")
    monkeypatch.setattr(socket, "getfqdn", verboten)
    ctl = main._LenientController(object(), hostname="127.0.0.1", port=0)
    return ctl, settings_store


def test_begruessung_nimmt_den_eingestellten_namen(monkeypatch):
    ctl, settings_store = _begruessung_ohne_dns(monkeypatch)
    monkeypatch.setattr(settings_store, "get", lambda k, *a: "relay.example.com" if k == "PUBLIC_HOSTNAME" else None)
    assert ctl.factory().hostname == "relay.example.com"


def test_begruessung_ohne_einstellung_nimmt_den_rechnernamen(monkeypatch):
    ctl, settings_store = _begruessung_ohne_dns(monkeypatch)
    monkeypatch.setattr(settings_store, "get", lambda k, *a: None)
    assert ctl.factory().hostname == socket.gethostname()


def test_gegenprobe_ohne_servernamen_fragt_aiosmtpd_getfqdn(monkeypatch):
    """Mit der alten Fassung (kein hostname) ruft aiosmtpd getfqdn() — genau das, was verboten ist."""
    import main
    ctl, settings_store = _begruessung_ohne_dns(monkeypatch)
    monkeypatch.setattr(main, "_smtp_servername", lambda: None)
    with pytest.raises(AssertionError, match="getfqdn"):
        ctl.factory()
