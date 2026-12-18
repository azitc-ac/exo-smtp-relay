# Basisabbild AUF DEN DIGEST festgenagelt — derselbe Index-Digest wie im grossen
# Gateway (python 3.11.15-slim-trixie), damit beide Dienste auf demselben
# geprüften Unterbau laufen. Arch-übergreifend: amd64 UND arm64 (Raspberry Pi).
#
# AKTUALISIEREN: `docker buildx imagetools inspect python:3.11-slim` liefert den
# neuen Index-Digest. Danach bauen, testen, erst dann ausrollen.
FROM python:3.11-slim@sha256:90744cff8f32887f075c47d747a173ff333e9e98801667af93c357fa9f5e28ff AS base

WORKDIR /app

# ── Systempakete ──────────────────────────────────────────────────────────────
# Bewusst nicht gepinnt (Debian entfernt alte Fassungen aus dem Spiegel) — der
# Weg, auf dem Sicherheitsaktualisierungen von OpenSSL ins Abbild kommen.
# certbot für Let's Encrypt über HTTP-01 (le_certbot.py): Der
# Connector am Zertifikat verlangt ein CA-signiertes Zertifikat. certbot bindet
# keinen Port (webroot), Port 80 öffnet der Dienst selbst — dafür das setcap
# unten, das auch Port 25 abdeckt. libicu braucht PowerShell.
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl libcap2-bin openssl wget ca-certificates libssl-dev libicu-dev certbot \
    && rm -rf /var/lib/apt/lists/* \
    && setcap cap_net_bind_service=+eip $(readlink -f /usr/local/bin/python3)

# ── PowerShell 7 (arch-aware, gegen SHA256 geprüft) ──────────────────────────
# Für das ExchangeOnlineManagement-Modul: Postfachliste und Inbound-Connector.
# Beim Anheben von PS_VERSION BEIDE Hashes aus
# https://github.com/PowerShell/PowerShell/releases/download/v<VERSION>/hashes.sha256
# mit übernehmen — sonst schlägt der Build fehl (genau das ist der Zweck).
RUN set -eux; \
    ARCH="$(dpkg --print-architecture)"; \
    PS_VERSION="7.6.2"; \
    case "${ARCH}" in \
        amd64)   PS_ARCH="x64";   PS_SHA="6cbcfbf20e376aa62ffd91c973493c41a7a52ddfd5a5db3ff9bc12f0d0fe9292" ;; \
        arm64)   PS_ARCH="arm64"; PS_SHA="a8d4e386dfafda385d0604045eed03ce6f3a843d45fc8f0b9588b836ca17cdb8" ;; \
        *)       echo "Unsupported arch: ${ARCH}" && exit 1 ;; \
    esac; \
    PS_URL="https://github.com/PowerShell/PowerShell/releases/download/v${PS_VERSION}/powershell-${PS_VERSION}-linux-${PS_ARCH}.tar.gz"; \
    mkdir -p /opt/microsoft/powershell/7; \
    wget -q -O /tmp/pwsh.tar.gz "${PS_URL}"; \
    echo "${PS_SHA}  /tmp/pwsh.tar.gz" | sha256sum -c -; \
    tar -xz -C /opt/microsoft/powershell/7 -f /tmp/pwsh.tar.gz; \
    rm /tmp/pwsh.tar.gz; \
    chmod +x /opt/microsoft/powershell/7/pwsh; \
    ln -sf /opt/microsoft/powershell/7/pwsh /usr/local/bin/pwsh

# ── ExchangeOnlineManagement — FASSUNG FESTGENAGELT (3.10.1) ──
# ⚠️ Nur NATIV bauen (amd64 auf amd64, arm64 auf arm64): pwsh unter QEMU-
# Emulation stürzt hier mit SIGABRT ab (siehe Gateway-Dockerfile).
RUN pwsh -NoProfile -NonInteractive -Command \
    "Set-PSRepository PSGallery -InstallationPolicy Trusted; \
     Install-Module ExchangeOnlineManagement -RequiredVersion 3.10.1 \
       -Force -AllowClobber -Scope AllUsers"

# ── Python-Abhängigkeiten — aus der LOCK-Datei ───────────────────────────────
# Nur Wheels, nur mit den Prüfsummen aus der Lock-Datei (tools/lock_hashes.py).
COPY app/requirements.txt app/requirements.lock ./
RUN pip install --no-cache-dir --require-hashes --only-binary :all: -r requirements.lock
# Nur im Image (Direktversand/DKIM): dkimpy und pyspf gibt es nur als Quellpaket. Sie
# werden HIER beim Image-Bau gebaut, nie beim Kunden. Erst setuptools (Wheel, Prüfsumme), dann ohne
# Bau-Isolation — sonst holte pip setuptools für die Bau-Umgebung ungeprüft nach.
COPY app/requirements-docker.lock ./
RUN grep -A1 '^setuptools==' requirements-docker.lock > /tmp/bau.lock \
    && pip install --no-cache-dir --require-hashes --only-binary :all: -r /tmp/bau.lock \
    && pip install --no-cache-dir --require-hashes --no-build-isolation -r requirements-docker.lock \
    && rm /tmp/bau.lock

# ── Anwendung ────────────────────────────────────────────────────────────────
COPY app/ .
COPY VERSION /app/VERSION
COPY CHANGELOG.md /app/CHANGELOG.md
COPY LICENSE.md NOTICE /app/

ENV DATA_DIR=/app/data
# Betriebsart für die Aktualisierung (aktualisierung.betriebsart): Ein Container tauscht sich
# nicht selbst aus — das macht der Update-Dienst auf dem Host (linux/docker-update/), sonst zeigt
# die Oberfläche den Befehl.
ENV RELAY_BETRIEBSART=docker
# Herkunft des Abbilds für die Aktualisierung: „ghcr“ setzt nur der Release-Build
# (build-arg), ein Selbstbau aus dem Quellcode bleibt „selbstbau“ (aktualisierung.installationsart).
ARG RELAY_ABBILD=selbstbau
ENV RELAY_ABBILD=${RELAY_ABBILD}

# Mountpunkt VOR dem chown anlegen (benanntes/anonymes Volume übernimmt den
# Besitz). Ein BIND-Mount (./data in docker-compose.yml) bringt seinen eigenen
# Besitz mit — legt Docker ./data selbst an, gehört es root. Deshalb startet der
# Container als root, docker-entrypoint.sh macht /app/data für appuser
# beschreibbar und wechselt per setpriv auf appuser (uid 1000, festgenagelt).
# Der Dienst läuft nie als root. Kein `USER appuser` hier — sonst fehlte dem
# Einstieg das Recht zum chown (Folge wäre eine Neustartschleife mit
# PermissionError auf /app/data/logs).
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN mkdir -p /app/data && useradd -m -u 1000 appuser && chown -R appuser /app \
    && chmod 0755 /usr/local/bin/docker-entrypoint.sh \
    && command -v setpriv

EXPOSE 25 587 80 8080
VOLUME ["/app/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD if [ -s /app/data/certs/cert.pem ]; then curl -fk https://localhost:8080/health || curl -f http://localhost:8080/health; else curl -f http://localhost:8080/health || curl -fk https://localhost:8080/health; fi || exit 1

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["python", "main.py"]
