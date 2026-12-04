"""PKCE-Anmeldung an Entra für den Einrichtungsassistenten.

Der Betreiber meldet sich einmal als Entra-
Administrator an; mit dem so erhaltenen Token legt `setup_wizard` die
App-Registrierung an, erteilt die Zustimmung und lädt das Zertifikat hoch.

Der Login der Einrichtung (Schritt 3) läuft immer über Microsofts Graph-CLI-App, die
nur die Localhost-Rückadresse zulässt (Copy-Paste-Weg). Nach diesem Login erkennt
`setup_wizard.ensure_login_app` die eigene Login-App des Relays („Bootstrap-App“, Public
Client, PKCE ohne Geheimnis, `BOOTSTRAP_CLIENT_ID`) oder legt sie an; die Rechte-Logins
(herab-/hochstufen) laufen über sie. Ein Feld, um eine fremde Login-App einzutragen, gibt es
bewusst nicht — eine gesetzte, im Tenant nicht mehr
vorhandene ID wäre sonst eine Sackgasse, die nur der Graph-CLI-Weg umgeht.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
import urllib.parse

log = logging.getLogger(__name__)

_FALLBACK_CLIENT_ID = "14d82eec-204b-4c2f-b7e8-296a70dab67e"     # Microsoft Graph CLI App

# Delegierte Rechte, um App-Registrierungen anzulegen und Zustimmung zu erteilen.
BOOTSTRAP_SCOPES = [
    "https://graph.microsoft.com/Application.ReadWrite.All",
    "https://graph.microsoft.com/AppRoleAssignment.ReadWrite.All",
    "https://graph.microsoft.com/Directory.Read.All",
    "https://graph.microsoft.com/RoleManagement.ReadWrite.Directory",
]
# Wozu jedes Recht dient — steht VOR dem Anmeldeknopf in Schritt 3, weil Microsoft nach vier
# weitreichenden Rechten fragt, nicht nur nach Exchange.ManageAsApp.
# JEDER Eintrag in BOOTSTRAP_SCOPES braucht hier einen Zweck.
# Directory.Read.All statt ReadWrite.All: Laut Graph-Referenz
# (Delegated, v1.0) braucht keiner der Aufrufe Schreibrecht aufs Verzeichnis — POST
# /servicePrincipals und addKey: Application.ReadWrite.All; GET /organization: Directory.Read.All;
# appRoleAssignments: AppRoleAssignment.ReadWrite.All + Application.Read.All/Directory.Read.All;
# roleAssignments: RoleManagement.ReadWrite.Directory.
BOOTSTRAP_ZWECK = {
    "Application.ReadWrite.All": "App-Registrierung des Relays anlegen, Auth-Zertifikat hochladen",
    "AppRoleAssignment.ReadWrite.All": "der App das Recht Exchange.ManageAsApp erteilen (Zustimmung)",
    "Directory.Read.All": "Tenant und seine Domänen erkennen, vorhandene App und Dienstprinzipal finden",
    "RoleManagement.ReadWrite.Directory": "der App die Rolle Exchange-Administrator zuweisen und später wieder entziehen",
}


# So beschriftet Microsofts Zustimmungsdialog („Angeforderte Berechtigungen“) jedes Recht — damit der
# Admin die Liste in Schritt 3 Zeile für Zeile mit dem Dialog vergleichen kann. Microsoft zeigt die
# Beschriftungen selbst gemischt deutsch/englisch; hier wörtlich (Stand des Dialogs: 03.12.2026).
BOOTSTRAP_DIALOG = {
    "Application.ReadWrite.All": "Read and write applications",
    "AppRoleAssignment.ReadWrite.All": "Manage app permission grants and app role assignments",
    "Directory.Read.All": "Verzeichnisdaten lesen",
    "RoleManagement.ReadWrite.Directory": "Read and write directory RBAC settings",
}
# Diese drei setzt Microsoft bei jeder Anmeldung selbst dazu (nicht angefragt, s. u. zu offline_access).
DIALOG_STANDARD = ("Zugriff auf Daten beibehalten, für die Sie Zugriff erteilt haben",
                   "Ihre E-Mail-Adresse anzeigen", "Unter Ihrem Namen anmelden")


def bootstrap_rechte() -> list[tuple[str, str, str]]:
    """(Recht, Beschriftung im Microsoft-Dialog, Zweck) je angefragtem Scope, in der Reihenfolge der Anfrage."""
    namen = [s.rsplit("/", 1)[-1] for s in BOOTSTRAP_SCOPES]
    return [(n, BOOTSTRAP_DIALOG.get(n, ""), BOOTSTRAP_ZWECK.get(n, "")) for n in namen]
# Kein `offline_access`: Das Relay nutzt nur das Zugriffstoken
# (exchange_code → access_token, Admin-Token befristet im Speicher, rechte._admin) und
# nie ein Refresh-Token. Der Scope erscheint im Zustimmungsdialog als „Maintain access to
# data you have given it access to“ — ein Recht ohne Nutzen.

_sessions: dict[str, dict] = {}
_SESSION_TTL = 600


def _get_client_id() -> str:
    import settings_store
    custom = (settings_store.get("BOOTSTRAP_CLIENT_ID") or "").strip()
    return custom or _FALLBACK_CLIENT_ID


def client_fuer(zweck: str) -> str:
    """Die App, über die sich der Admin für diesen Zweck anmeldet. Einrichtung: immer die
    Graph-CLI-App — so hängt der Login nie an einer gesetzten, aber im Tenant gelöschten
    Login-App (dafür gibt es kein Feld mehr). Rechte: die eigene Login-App, sobald es sie gibt."""
    return _FALLBACK_CLIENT_ID if zweck == "einrichtung" else _get_client_id()


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def generate_pkce_pair() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(48))
    return verifier, _b64url(hashlib.sha256(verifier.encode()).digest())


ZWECKE = ("einrichtung", "herabstufen", "hochstufen")


def create_session(redirect_uri: str, zweck: str = "einrichtung", herkunft: str = "") -> tuple[str, str]:
    """Neue Sitzung → (state, Anmeldeadresse).

    `zweck` entscheidet, was nach der Anmeldung geschieht (`einrichtung._nach_login`):
    die volle Einrichtung, oder nur die Rechte der App ändern. Er liegt in der
    Sitzung auf dem Server — nicht in der Rückadresse, die der Browser bringt."""
    if zweck not in ZWECKE:
        raise ValueError(f"unbekannter Zweck: {zweck}")
    _prune_sessions()
    state = secrets.token_urlsafe(24)
    verifier, challenge = generate_pkce_pair()
    client_id = client_fuer(zweck)
    _sessions[state] = {"verifier": verifier, "redirect_uri": redirect_uri,
                        "created_at": time.monotonic(), "zweck": zweck,
                        # Der Tausch MUSS mit demselben Client laufen (AADSTS70000/700016 sonst) —
                        # auch wenn ensure_login_app zwischendurch BOOTSTRAP_CLIENT_ID setzt.
                        "client_id": client_id,
                        # Rückadresse unter der Adresse, über die der Admin die Oberfläche aufrief —
                        # setup_wizard trägt sie nach dem Login an der Login-App nach.
                        "herkunft": herkunft}
    params = {
        "client_id": client_id, "response_type": "code", "redirect_uri": redirect_uri,
        "scope": " ".join(BOOTSTRAP_SCOPES), "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account",
    }
    return state, ("https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize?"
                   + urllib.parse.urlencode(params))


def pop_session(state: str) -> dict | None:
    _prune_sessions()
    sitzung = _sessions.pop(state, None)
    if sitzung is None:
        log.warning("PKCE-Sitzung zu state=%s nicht gefunden", state)
    return sitzung


def _prune_sessions() -> None:
    jetzt = time.monotonic()
    for s in [s for s, v in _sessions.items() if jetzt - v["created_at"] > _SESSION_TTL]:
        del _sessions[s]


async def exchange_code(code: str, verifier: str, redirect_uri: str, client_id: str = "") -> dict:
    """Code gegen Token tauschen. Wirft RuntimeError."""
    import httpx
    import tls_vertrauen
    daten = {
        "client_id": client_id or _get_client_id(), "grant_type": "authorization_code", "code": code,
        "redirect_uri": redirect_uri, "code_verifier": verifier,
        "scope": " ".join(BOOTSTRAP_SCOPES),
    }
    async with httpx.AsyncClient(timeout=30, verify=tls_vertrauen.client_kontext()) as client:
        resp = await client.post("https://login.microsoftonline.com/organizations/oauth2/v2.0/token",
                                 data=daten)
    body = resp.json()
    if "access_token" not in body:
        raise RuntimeError("Token-Austausch fehlgeschlagen: "
                           + (body.get("error_description") or body.get("error") or str(body)))
    # Welche Rechte das Token WIRKLICH trägt: Microsoft fasst früher erteilte Zustimmungen derselben
    # Login-App zusammen — ein Tenant, der früher Directory.ReadWrite.All bestätigt hat, bekommt es
    # weiter. Der Beleg für Least Privilege ist diese Zeile, nicht die Anfrage.
    log.info("PKCE-Token-Austausch erfolgreich, Rechte im Token: %s", body.get("scope") or "?")
    return body
