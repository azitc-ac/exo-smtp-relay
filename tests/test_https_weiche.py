"""http:// am HTTPS-Port der Oberfläche darf nicht mit ERR_EMPTY_RESPONSE enden.
Echter uvicorn mit echtem Zertifikat: https:// antwortet, http:// leitet auf https:// weiter."""
import http.client
import socket
import ssl
import threading
import time

import pytest
import uvicorn

import https_weiche
import zert_hilfe


async def _app(scope, receive, send):
    if scope["type"] != "http":
        return
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": b"hallo " + scope["path"].encode()})


@pytest.fixture
def server(tmp_path):
    cert, key, _, _ = zert_hilfe.erzeugen("relay.firma.at")
    (tmp_path / "c.pem").write_bytes(cert)
    (tmp_path / "k.pem").write_bytes(key)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cfg = uvicorn.Config(_app, host="127.0.0.1", port=port, log_level="warning", lifespan="off",
                         log_config=None,        # Standardlogging gilt prozessweit und stellt die Logger anderer Tests um
                         ssl_certfile=str(tmp_path / "c.pem"), ssl_keyfile=str(tmp_path / "k.pem"))
    srv = https_weiche.server_klasse(f"relay.firma.at:{port}")(cfg)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield port
    srv.should_exit = True
    t.join(5)


def test_https_antwortet(server):
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    c = http.client.HTTPSConnection("127.0.0.1", server, context=ctx, timeout=5)
    c.request("GET", "/einrichtung")
    r = c.getresponse()
    assert r.status == 200 and r.read() == b"hallo /einrichtung"


def test_http_am_selben_port_leitet_weiter(server):
    c = http.client.HTTPConnection("127.0.0.1", server, timeout=5)
    c.request("GET", "/einstellungen?x=1#tls", headers={"Host": f"relay.firma.at:{server}"})
    r = c.getresponse()
    assert r.status == 301 and r.getheader("Location") == f"https://relay.firma.at:{server}/einstellungen?x=1#tls"


def test_mehrere_https_anfragen_nacheinander(server):
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    c = http.client.HTTPSConnection("127.0.0.1", server, context=ctx, timeout=5)
    for pfad in ("/a", "/b", "/c"):
        c.request("GET", pfad)
        assert c.getresponse().read() == b"hallo " + pfad.encode()


@pytest.mark.parametrize("host", ["evil.example/pfad", "a b", "x\"><script>", ""])
def test_unsauberer_host_fuehrt_zum_rueckfall(host):
    kopf = f"GET /x HTTP/1.1\r\nHost: {host}".encode()
    antwort = https_weiche.weiterleitung(kopf, "relay.firma.at:8443")
    assert b"Location: https://relay.firma.at:8443/\r\n" in antwort
