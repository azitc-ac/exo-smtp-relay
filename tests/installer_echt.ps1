<#
.SYNOPSIS
    Echter Durchlauf von windows\install.ps1 auf einem Windows-Rechner (CI-Job "Installer echt").

.DESCRIPTION
    Nur fuer die CI bzw. eine Wegwerf-VM: installiert den Dienst ExoSmtpRelay wirklich
    (C:\ProgramData\exo-smtp-relay), braucht Administratorrechte und Python 3.11+.

      1. Erstinstallation                      -> Exit 0, Dienst laeuft, /health meldet VERSION
     1b. erstes Zertifikat (Test-CA) als Datei -> der Dienst startet von selbst neu, /health nur noch
         ueber https; danach entfernt, wieder HTTP
      2. Upgrade mit gesperrter Datei (c2)      -> Exit 0, WARNUNG mit Exit 5 "Access is denied",
                                                 Dienst laeuft
      3. Gegenprobe 0.2.45 (die Labtest-Fehler): mit der gesperrten Datei Abbruch an "Access is
         denied", Dienst gestoppt, VERSION schon neu; ein an pip scheiterndes Upgrade bricht
         ebenso ab und laesst VERSION 9.9.9 und einen gestoppten Dienst zurueck
      4. Wiederherstellen                        -> Exit 0, Dienst laeuft
      5. An pip scheiterndes Upgrade             -> Exit <> 0, vorige Fassung zurueck, Dienst laeuft
                                                 wieder mit der alten VERSION, .install-alt\ weg

      6. windows\ gesperrt (Arbeitsverzeichnis eines Prozesses), zweimal -> Exit <> 0, "nichts
         verschoben", app\ bleibt, Dienst laeuft; Gegenprobe 2ea9192: app\ verschwindet
      7. neue Fassung mit kaputter main.py und -WebPort 9443 -> Ruecknahme, /health alte Fassung,
         Port 8443 in Dienst-Umgebung und Firewall; Gegenprobe 2ea9192: "Aktualisiert", /health stumm

      8. e6a: vorige Fassung mit Lock OHNE Pruefsummen, neue mit idna 3.10 und kaputter main.py ->
         Ruecknahme setzt idna auf 3.18 zurueck; Gegenprobe efbf608: idna bleibt 3.10
      9. e5: windows\ erst WAEHREND der Lebenszeichen-Wartezeit gesperrt, -WebPort 9443 ->
         UNVOLLSTAENDIG, Dienst-Umgebung UND Firewall 8443 (app\ kam zurueck); Folgelauf bei weiter
         bestehender Sperre loescht die Sicherung NICHT; nach dem Entsperren kommt die alte
         windows\ zurueck. Gegenprobe efbf608: Firewall 8443, WEBUI_PORT 9443; Folgelauf loescht
         die Sicherung ("alle Teile am Platz")

     10. Z1: Sperre IN .install-alt\windows waehrend des Lebenszeichens, kaputte Fassung -> windows\
         bleibt am Platz (die neue), Dienst laeuft mit der alten app\; Folgelauf unter Sperre ebenso.
         Gegenprobe 97cc8bf: kein windows\ am Platz, Dienst gestoppt
     11. Z2: dieselbe Sperre bei einem ERFOLGREICHEN Upgrade -> Exit 0 mit WARNUNG zum Rest; Folgelauf
         unter Sperre bricht ab, ohne das gute windows\ anzufassen. Gegenprobe 97cc8bf: Folgelauf
         verwirft das gute windows\, Dienst gestoppt

     12. OFFENE DATEI (FileShare Read, kein Delete) in app\main.py, windows\service.py und - waehrend
         des Lebenszeichens - in .install-alt\windows\service.py: nichts teilweise verschoben,
         ehrliche Meldung, Dienst laeuft weiter bzw. wieder; Folgelauf unter Sperre ebenso,
         entsperrt Exit 0. Gegenprobe aa45770: Teilverschiebung sichtbar (*.relay-sperrtest bzw.
         unvollstaendiges windows\); danach heilt der aktuelle Installer das ohne Handarbeit.

     13. Z4: DIESELBE Fassung noch einmal, main.py wirft -> Ruecknahme; app\ und windows\ PER HASH
         wie vorher, keine "ergaenzt"-Meldung. Gegenprobe 3095166: Hash anders ("ergaenzt").

     14. Knopf-Weg unter Windows: (a) update_tausch.daten_rechte_setzen entfernt eine fremde
         Berechtigung auf data\ ueber install.ps1 -NurDatenRechte; (b) Auftrag im laufenden Wrapper
         mit abweichender Wrapper-Fassung: der Wrapper beendet sich nach dem Ablauf, die SCM-
         Wiederherstellung startet ihn neu, der neue Wrapper bestaetigt im Status.

     15. Bootstrap: 0.2.54 installiert (ALTER Wrapper laeuft), danach liegen app\ und windows\ der
         aktuellen Fassung auf der Platte - der Endzustand eines Tauschs durch den 0.2.54-Tauscher.
         Auftrag "nachbereiten" -> der alte Wrapper laedt den NEUEN update_tausch.py: data\-Rechte
         erzwungen, Wrapper-Neustart, Status "Nachbereitung", nachbereitet.json.

     16. Deinstallation aus ...\windows heraus (Abnahme 0.2.65-beta): Exit 0, Ordner verlassen und
         geloescht; eine offene Datei ergibt Exit 3 mit Meldung statt roter Ausnahme. Gegenprobe
         ed5f3e3 (-Stand054): "in use", Ordner bleibt. Vorher: install.ps1 aus der Installation
         selbst wird abgewiesen, nichts verschoben.

    -Stand054 gibt den Pfad eines ed5f3e3-Baums an (0.2.54-beta).
    -Gegenprobe051 gibt den Pfad eines 3095166-Baums an (0.2.51, vom Labtest gestoppt).
    -Gegenprobe050 gibt den Pfad eines aa45770-Baums an (0.2.50, vom Labtest gestoppt).
    -Gegenprobe049 gibt den Pfad eines 97cc8bf-Baums an (0.2.49-beta).
    -Gegenprobe048 gibt den Pfad eines efbf608-Baums an (0.2.48-beta).
    -Gegenprobe046 gibt den Pfad eines 2ea9192-Baums an (0.2.46, vom Labtest gestoppt).
    -Gegenprobe gibt den Pfad eines entpackten 0.2.45-Baums an (CI: git worktree).
#>
param(
    [string]$Quelle = (Split-Path -Parent $PSScriptRoot),
    [string]$Gegenprobe = "",
    [string]$Gegenprobe046 = "",
    [string]$Gegenprobe048 = "",
    [string]$Gegenprobe049 = "",
    [string]$Gegenprobe050 = "",
    [string]$Gegenprobe051 = "",
    [string]$Stand054 = ""
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$ziel = "C:\ProgramData\exo-smtp-relay"
# Ausserhalb der CI (relay-ps51) fehlt RUNNER_TEMP; Join-Path mit $null bricht unter Stop sofort ab.
$arbeit = Join-Path $(if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { $env:TEMP }) "installer-echt"
New-Item -ItemType Directory -Force -Path $arbeit | Out-Null

function Pruefe([bool]$Bedingung, [string]$Text) {
    if (-not $Bedingung) { Show-Diagnose; throw "FEHLGESCHLAGEN: $Text" }
    Write-Host "  OK  $Text" -ForegroundColor Green
}

function Install-Lauf([string]$Baum, [string]$Name, [string[]]$Zusatz = @()) {
    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
    $log = Join-Path $arbeit "$Name.log"
    # Eigene Windows-PowerShell-5.1-Sitzung wie beim Betreiber; PSModulePath einer pwsh-Sitzung
    # wuerde sonst PS7-Module in 5.1 laden.
    $alt = $env:PSModulePath
    $env:PSModulePath = ""
    try {
        $p = Start-Process -FilePath "powershell.exe" -Wait -PassThru -NoNewWindow `
            -RedirectStandardOutput $log -RedirectStandardError "$log.err" -ArgumentList (@(
                "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                (Join-Path $Baum "windows\install.ps1"), "-Unattended", "-SkipExoModule") + $Zusatz)
    } finally { $env:PSModulePath = $alt }
    $text = (Get-Content $log -Raw -ErrorAction SilentlyContinue) + "`n" + (Get-Content "$log.err" -Raw -ErrorAction SilentlyContinue)
    Write-Host $text
    return @{ Rc = $p.ExitCode; Text = $text }
}

function Get-Gesundheit {
    for ($i = 0; $i -lt 40; $i++) {
        # Ohne Zertifikat HTTP (seit 0.2.67), mit Zertifikat HTTPS - beide fragen.
        $roh = & curl.exe -s --max-time 5 "http://localhost:8443/health" 2>$null
        if (-not $roh) { $roh = & curl.exe -sk --max-time 5 "https://localhost:8443/health" 2>$null }
        if ($LASTEXITCODE -eq 0 -and $roh) { try { return ($roh | ConvertFrom-Json) } catch { } }
        Start-Sleep -Seconds 3
    }
    return $null
}

function Show-Diagnose {
    Write-Host "`n--- Diagnose ---" -ForegroundColor Yellow
    & sc.exe qc ExoSmtpRelay
    Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\ExoSmtpRelay" -ErrorAction SilentlyContinue | Format-List ImagePath, Environment
    foreach ($f in @("service.log", "app.log")) {
        $l = Join-Path $ziel "data\logs\$f"
        if (Test-Path $l) { Write-Host "--- $f"; Get-Content $l -Tail 40 }
    }
    Get-WinEvent -FilterHashtable @{ LogName = "System"; ProviderName = "Service Control Manager"; StartTime = (Get-Date).AddMinutes(-15) } -MaxEvents 10 -ErrorAction SilentlyContinue |
        Format-List TimeCreated, Id, Message
    Get-WinEvent -FilterHashtable @{ LogName = "Application"; StartTime = (Get-Date).AddMinutes(-15) } -MaxEvents 10 -ErrorAction SilentlyContinue |
        Format-List TimeCreated, ProviderName, Id, Message
    $cfg = Join-Path $ziel "venv\pyvenv.cfg"
    if (Test-Path $cfg) { Get-Content $cfg }
    Write-Host "Maschinen-PATH: $([Environment]::GetEnvironmentVariable('Path', 'Machine'))"
}

function Get-Fassung { (Get-Content (Join-Path $ziel "VERSION") -Raw).Trim() }
function Get-DienstStatus { "$((Get-Service -Name ExoSmtpRelay -ErrorAction SilentlyContinue).Status)" }

function New-Baum([string]$Name) {
    $b = Join-Path $arbeit $Name
    if (Test-Path $b) { Remove-Item -Recurse -Force $b }
    New-Item -ItemType Directory -Path $b | Out-Null
    foreach ($t in @("app", "windows", "VERSION", "CHANGELOG.md", "LICENSE.md", "NOTICE", "README.md")) {
        Copy-Item -Recurse -Force (Join-Path $Quelle $t) (Join-Path $b $t)
    }
    return $b
}

$version = (Get-Content (Join-Path $Quelle "VERSION") -Raw).Trim()

# 1 -- Erstinstallation ----------------------------------------------------------------
$r = Install-Lauf (New-Baum "q1") "1-erstinstallation"
Pruefe ($r.Rc -eq 0) "Erstinstallation: Exit 0 (ist $($r.Rc))"
Pruefe ((Get-DienstStatus) -eq "Running") "Dienst laeuft"
$g = Get-Gesundheit
Pruefe ($null -ne $g -and $g.version -eq $version) "/health meldet $version"

# 1b -- Erstes Zertifikat: das Relay startet von selbst neu und laeuft danach ueber HTTPS ----------
# Entscheidung Alex 01.12.2026 (vorher Knopf im Band "Neustart noetig"). Belegt: der Wrapper startet
# den Prozess nach Exit 3 wirklich wieder, /health antwortet danach NUR noch ueber https. Das
# Zertifikat stammt von einer Test-CA (selbstsignierte nimmt das Relay nicht), abgelegt wie jede
# Ausstellung nur als Datei - die Wache im Dienst erkennt es (tls_umschalten). Danach wieder entfernt
# und neu gestartet, damit die folgenden Abschnitte wie bisher ueber HTTP laufen.
function Get-Health([string]$Schema) {
    $roh = & curl.exe -sk --max-time 5 "${Schema}://localhost:8443/health" 2>$null
    if ($LASTEXITCODE -eq 0 -and $roh) { try { return ($roh | ConvertFrom-Json) } catch { } }
    return $null
}
$certs = Join-Path $ziel "data\certs"
Pruefe ($null -ne (Get-Health "http") -and $null -eq (Get-Health "https")) "1b: ohne Zertifikat nur HTTP"
$pidVorher = (Get-CimInstance Win32_Service -Filter "Name='ExoSmtpRelay'").ProcessId
$py = Join-Path $arbeit "testzert.py"
[System.IO.File]::WriteAllText($py, @"
import datetime, sys
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
ziel = Path(sys.argv[1]); ziel.mkdir(parents=True, exist_ok=True)
jetzt = datetime.datetime.now(datetime.timezone.utc)
ca = rsa.generate_private_key(public_exponent=65537, key_size=2048)
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
cert = (x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test-CA installer_echt")]))
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(jetzt - datetime.timedelta(minutes=5)).not_valid_after(jetzt + datetime.timedelta(days=2))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .sign(ca, hashes.SHA256()))
(ziel / "key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
(ziel / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
print("abgelegt", ziel)
"@, (New-Object System.Text.UTF8Encoding($false)))
& (Join-Path $ziel "venv\Scripts\python.exe") $py $certs
Pruefe ($LASTEXITCODE -eq 0) "1b: Testzertifikat (Test-CA) abgelegt"
$https = $null
for ($i = 0; $i -lt 30 -and $null -eq $https; $i++) { Start-Sleep -Seconds 2; $https = Get-Health "https" }
$app = Get-Content (Join-Path $ziel "data\logs\app.log") -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
Pruefe ($null -ne $https -and $https.version -eq $version) "1b: nach $(2 * $i) s antwortet /health ueber https ($version)"
Pruefe ($null -eq (Get-Health "http")) "1b: HTTP ist aus"
Pruefe ("$app" -match "Erstes TLS-Zertifikat liegt vor") "1b: Protokoll nennt den Neustart von selbst"
Pruefe ((Get-DienstStatus) -eq "Running" -and (Get-CimInstance Win32_Service -Filter "Name='ExoSmtpRelay'").ProcessId -eq $pidVorher) "1b: derselbe Dienst (Wrapper) hat den Prozess neu gestartet"
Remove-Item -Force (Join-Path $certs "cert.pem"), (Join-Path $certs "key.pem")
Restart-Service ExoSmtpRelay
$g = Get-Gesundheit
Pruefe ($null -ne $g -and $null -ne (Get-Health "http")) "1b: Zertifikat entfernt, wieder HTTP"

# 2 -- Upgrade mit gesperrter Datei (Fall c2) ------------------------------------------------
$gesperrt = Join-Path $ziel "data\gesperrt.json"
Set-Content -Path $gesperrt -Value "{}"
& icacls.exe $gesperrt /setowner "*S-1-5-18" | Out-Null
Pruefe ($LASTEXITCODE -eq 0) "c2: Eigentuemer SYSTEM gesetzt"
& icacls.exe $gesperrt /inheritance:r /grant:r "*S-1-5-18:F" | Out-Null
Pruefe ($LASTEXITCODE -eq 0) "c2: nur SYSTEM:F"
$r = Install-Lauf (New-Baum "q1") "2-upgrade-c2"
Pruefe ($r.Rc -eq 0) "Upgrade mit gesperrter Datei: Exit 0 (ist $($r.Rc))"
Pruefe ($r.Text -match "WARNUNG: nicht zurueckgesetzt: gesperrt\.json \(Exit [1-9]\d*: .*Access is denied") "WARNUNG mit echtem Exit-Code und 'Access is denied'"
Pruefe ((Get-DienstStatus) -eq "Running") "Dienst laeuft"
$g = Get-Gesundheit
Pruefe ($null -ne $g -and $g.version -eq $version) "/health meldet $version"

function New-KaputterBaum([string]$Basis, [string]$Name) {
    $b = Join-Path $arbeit $Name
    if (Test-Path $b) { Remove-Item -Recurse -Force $b }
    New-Item -ItemType Directory -Path $b | Out-Null
    foreach ($t in @("app", "windows", "VERSION", "CHANGELOG.md", "LICENSE.md", "NOTICE", "README.md")) {
        $q = Join-Path $Basis $t
        if (Test-Path $q) { Copy-Item -Recurse -Force $q (Join-Path $b $t) }
    }
    Set-Content -Path (Join-Path $b "VERSION") -Value "9.9.9" -NoNewline
    Add-Content -Path (Join-Path $b "app\requirements.lock") -Value "gibt-es-nicht-exo-relay-ci==0.0.1"
    return $b
}

# 3 -- Gegenprobe mit 0.2.45: genau die Labtest-Fehler -----------------------------------
if ($Gegenprobe) {
    $alt = (Get-Content (Join-Path $Gegenprobe "VERSION") -Raw).Trim()
    # 3a: gesperrte Datei (liegt seit Schritt 2 in data\) -> Abbruch an icacls, Dienst gestoppt
    $r = Install-Lauf $Gegenprobe "3a-gegenprobe-0245-c2"
    Pruefe ($r.Rc -ne 0) "Gegenprobe c2: 0.2.45 bricht an der gesperrten Datei ab (Exit $($r.Rc))"
    Pruefe ($r.Text -match "Access is denied") "Gegenprobe c2: Abbruch an 'Access is denied'"
    Pruefe ((Get-DienstStatus) -ne "Running") "Gegenprobe c2: Dienst bleibt gestoppt"
    Pruefe ((Get-Fassung) -eq $alt) "Gegenprobe c2: VERSION schon $alt (halbes Upgrade)"
    $r = Install-Lauf (New-Baum "q1") "3b-wiederherstellen"
    Pruefe ($r.Rc -eq 0 -and (Get-DienstStatus) -eq "Running") "Wiederherstellen nach c2: Exit 0, Dienst laeuft"
    # 3c: an pip scheiterndes Upgrade -> Abbruch ohne Ruecknahme
    $r = Install-Lauf (New-KaputterBaum $Gegenprobe "q0245") "3c-gegenprobe-0245-pip"
    Pruefe ($r.Rc -ne 0) "Gegenprobe pip: 0.2.45 bricht ab (Exit $($r.Rc))"
    Pruefe ((Get-Fassung) -eq "9.9.9") "Gegenprobe pip: VERSION 9.9.9 bleibt liegen (keine Ruecknahme)"
    Pruefe ((Get-DienstStatus) -ne "Running") "Gegenprobe pip: Dienst bleibt gestoppt"
    # 4 -- Wiederherstellen
    $r = Install-Lauf (New-Baum "q1") "4-wiederherstellen"
    Pruefe ($r.Rc -eq 0) "Wiederherstellen: Exit 0 (ist $($r.Rc))"
    Pruefe ((Get-Fassung) -eq $version -and (Get-DienstStatus) -eq "Running") "wieder $version, Dienst laeuft"
}

# 5 -- Upgrade, das an pip scheitert: Ruecknahme ---------------------------------------------
$r = Install-Lauf (New-KaputterBaum $Quelle "q2") "5-abbruch"
Pruefe ($r.Rc -ne 0) "Kaputtes Upgrade: Exit <> 0 (ist $($r.Rc))"
Pruefe ($r.Text -match "ABBRUCH im Schritt 'Abhaengigkeiten'") "Abbruch im Schritt Abhaengigkeiten gemeldet"
Pruefe ($r.Text -match "Vorige Fassung $([regex]::Escape($version)) zurueckgeholt") "vorige Fassung zurueckgeholt"
Pruefe ($r.Text -match "Dienst laeuft wieder \(Fassung $([regex]::Escape($version))\)") "Dienst laeuft wieder gemeldet"
Pruefe ((Get-Fassung) -eq $version) "installierte VERSION wieder $version"
Pruefe ((Get-DienstStatus) -eq "Running") "Dienst laeuft"
Pruefe (-not (Test-Path (Join-Path $ziel ".install-alt"))) ".install-alt\ aufgeraeumt"
$g = Get-Gesundheit
Pruefe ($null -ne $g -and $g.version -eq $version) "/health meldet wieder $version"

# 6 -- e3: windows\ gesperrt --------------------------------------------------------------
function Start-Sperre {
    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoProfile", "-Command", "Start-Sleep -Seconds 900") `
        -WorkingDirectory (Join-Path $ziel "windows") -WindowStyle Hidden -PassThru
}
function Get-Umgebungsport {
    $u = @((Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\ExoSmtpRelay").Environment)
    foreach ($e in $u) { if ("$e" -match '^WEBUI_PORT=(\d+)$') { return $Matches[1] } }
    return ""
}
$sperre = Start-Sperre
Start-Sleep -Seconds 2
try {
    foreach ($lauf in 1, 2) {
        $r = Install-Lauf (New-Baum "q1") "6-e3-gesperrt-$lauf"
        Pruefe ($r.Rc -ne 0) "e3 Lauf ${lauf}: Exit <> 0 (ist $($r.Rc))"
        Pruefe ($r.Text -match "gesperrt .*windows.* - nichts verschoben") "e3 Lauf ${lauf}: Sperre von windows\ gemeldet"
        Pruefe ($r.Text -match "nichts verschoben, die installierte Fassung ist unveraendert") "e3 Lauf ${lauf}: 'unveraendert' stimmt"
        Pruefe (Test-Path (Join-Path $ziel "app\main.py")) "e3 Lauf ${lauf}: app\ am Platz"
        Pruefe ((Get-Fassung) -eq $version -and (Get-DienstStatus) -eq "Running") "e3 Lauf ${lauf}: $version laeuft"
    }
    $g = Get-Gesundheit
    Pruefe ($null -ne $g -and $g.version -eq $version) "e3: /health meldet $version"
    if ($Gegenprobe046) {
        $r = Install-Lauf $Gegenprobe046 "6g-e3-2ea9192-1"
        Pruefe ($r.Rc -ne 0 -and -not (Test-Path (Join-Path $ziel "app"))) "Gegenprobe e3 2ea9192: app\ fehlt nach dem Abbruch"
        Pruefe ($r.Text -match "unveraendert") "Gegenprobe e3 2ea9192: meldet trotzdem 'unveraendert'"
        $r = Install-Lauf $Gegenprobe046 "6g-e3-2ea9192-2"
        Pruefe (-not (Test-Path (Join-Path $ziel "app")) -and -not (Test-Path (Join-Path $ziel ".install-alt\app"))) "Gegenprobe e3 2ea9192: zweiter Lauf loescht die einzige Sicherung von app\"
    }
} finally {
    Stop-Process -Id $sperre.Id -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
}
$r = Install-Lauf (New-Baum "q1") "6-e3-entsperrt"
Pruefe ($r.Rc -eq 0 -and (Get-DienstStatus) -eq "Running") "e3: nach Aufheben der Sperre Exit 0, Dienst laeuft"
$g = Get-Gesundheit
Pruefe ($null -ne $g -and $g.version -eq $version) "e3: /health meldet $version"

# 7 -- e4: neue Fassung startet, lauscht aber nicht ------------------------------------------
function New-StummerBaum([string]$Basis, [string]$Name) {
    $b = Join-Path $arbeit $Name
    if (Test-Path $b) { Remove-Item -Recurse -Force $b }
    New-Item -ItemType Directory -Path $b | Out-Null
    foreach ($t in @("app", "windows", "VERSION", "CHANGELOG.md", "LICENSE.md", "NOTICE", "README.md")) {
        $q = Join-Path $Basis $t
        if (Test-Path $q) { Copy-Item -Recurse -Force $q (Join-Path $b $t) }
    }
    Set-Content -Path (Join-Path $b "VERSION") -Value "9.9.8" -NoNewline
    $m = Join-Path $b "app\main.py"
    Set-Content -Path $m -Value (@("import gibt_es_nicht_exo_relay_ci") + @(Get-Content $m)) -Encoding UTF8
    return $b
}
Pruefe ((Get-Umgebungsport) -eq "8443") "e4 vorher: WEBUI_PORT=8443"
$r = Install-Lauf (New-StummerBaum $Quelle "q4") "7-e4-stumm" @("-WebPort", "9443")
Pruefe ($r.Rc -ne 0) "e4: Exit <> 0 (ist $($r.Rc))"
Pruefe ($r.Text -match "ABBRUCH im Schritt 'Lebenszeichen'") "e4: Abbruch im Schritt Lebenszeichen"
Pruefe ($r.Text -match "Vorige Fassung $([regex]::Escape($version)) zurueckgeholt") "e4: vorige Fassung zurueckgeholt"
Pruefe ((Get-Fassung) -eq $version) "e4: VERSION wieder $version"
Pruefe ((Get-Umgebungsport) -eq "8443") "e4: WEBUI_PORT wieder 8443"
$fw = @(Get-NetFirewallRule -DisplayName "EXO SMTP Relay - Web *")
Pruefe ($fw.Count -eq 1 -and "$((Get-NetFirewallPortFilter -AssociatedNetFirewallRule $fw[0]).LocalPort)" -eq "8443") "e4: Firewall wieder Port 8443"
$g = Get-Gesundheit
Pruefe ($null -ne $g -and $g.version -eq $version) "e4: /health auf 8443 meldet $version"
if ($Gegenprobe046) {
    $r = Install-Lauf (New-StummerBaum $Gegenprobe046 "q4g") "7g-e4-2ea9192"
    Pruefe ($r.Rc -eq 0 -and $r.Text -match "Aktualisiert") "Gegenprobe e4 2ea9192: meldet 'Aktualisiert' (Exit $($r.Rc))"
    $roh = & curl.exe -s --max-time 5 "http://localhost:8443/health" 2>$null
    if (-not $roh) { $roh = & curl.exe -sk --max-time 5 "https://localhost:8443/health" 2>$null }
    Pruefe (-not $roh) "Gegenprobe e4 2ea9192: /health bleibt stumm"
    $r = Install-Lauf (New-Baum "q1") "7g-wiederherstellen"
    Pruefe ($r.Rc -eq 0 -and (Get-Fassung) -eq $version) "Wiederherstellen nach e4-Gegenprobe"
}

# 8 -- e6a: Ruecknahme auf eine Fassung mit Lock ohne Pruefsummen --------------------------
function Get-Idna { "$((& "$ziel\venv\Scripts\python.exe" -m pip show idna 2>$null | Select-String '^Version:') -replace 'Version:\s*','')".Trim() }
function Set-IdnaAlt([string]$Baum) {
    $lock = Join-Path $Baum "app\requirements.lock"
    $text = Get-Content -LiteralPath $lock -Raw
    $neu = [regex]::Replace($text, '(?m)^idna==3\.18 \\\r?\n\s+--hash=sha256:[0-9a-f]{64}',
        "idna==3.10 \`n    --hash=sha256:946d195a0d259cbba61165e88e65941f16e9b36ea6ddb97f00452bae8b1287d3")
    if ($neu -eq $text) { throw "idna-Eintrag nicht gefunden in $lock" }
    Set-Content -LiteralPath $lock -Value $neu -NoNewline -Encoding UTF8
}
$qa = New-Baum "q6a"
Set-Content -Path (Join-Path $qa "VERSION") -Value "9.9.1" -NoNewline
$la = Join-Path $qa "app\requirements.lock"
Set-Content -LiteralPath $la -Encoding UTF8 -Value @(Get-Content -LiteralPath $la | Where-Object { $_ -notmatch '^\s+--hash=' } | ForEach-Object { $_ -replace '\s*\\$', '' })
Pruefe (-not (Select-String -LiteralPath $la -Pattern "--hash=" -SimpleMatch -Quiet)) "e6a: vorige Fassung hat eine Lock ohne Pruefsummen"
$r = Install-Lauf $qa "8-e6a-vorher"
Pruefe ($r.Rc -eq 0 -and (Get-Fassung) -eq "9.9.1") "e6a: Fassung 9.9.1 (Lock ohne Pruefsummen) installiert"
Pruefe ((Get-Idna) -eq "3.18") "e6a: idna 3.18"
$qb = New-StummerBaum $Quelle "q6b"
Set-IdnaAlt $qb
$r = Install-Lauf $qb "8-e6a-kaputt"
Pruefe ($r.Rc -ne 0 -and $r.Text -match "ABBRUCH im Schritt 'Lebenszeichen'") "e6a: neue Fassung (idna 3.10) faellt am Lebenszeichen"
Pruefe ($r.Text -match "Abhaengigkeiten auf Fassung 9\.9\.1 zurueckgesetzt") "e6a: Abhaengigkeiten zurueckgesetzt gemeldet"
Pruefe ((Get-Idna) -eq "3.18") "e6a: idna nach der Ruecknahme wieder 3.18 (ist $(Get-Idna))"
Pruefe ((Get-Fassung) -eq "9.9.1") "e6a: VERSION wieder 9.9.1"
if ($Gegenprobe048) {
    $qg = New-StummerBaum $Gegenprobe048 "q6g"
    Set-IdnaAlt $qg
    $r = Install-Lauf $qg "8g-e6a-efbf608"
    Pruefe ($r.Rc -ne 0 -and $r.Text -match "Abhaengigkeiten nicht zurueckgesetzt") "Gegenprobe e6a efbf608: Ruecknahme der Abhaengigkeiten scheitert"
    Pruefe ((Get-Idna) -eq "3.10") "Gegenprobe e6a efbf608: idna bleibt 3.10"
}
$r = Install-Lauf (New-Baum "q1") "8-e6a-wiederherstellen"
Pruefe ($r.Rc -eq 0 -and (Get-Fassung) -eq $version -and (Get-Idna) -eq "3.18") "e6a: wiederhergestellt ($version, idna 3.18)"

# 9 -- e5: Sperre erst waehrend der Lebenszeichen-Wartezeit --------------------------------
function Start-SpaeteSperre([string]$Fassung) {
    $pidDatei = Join-Path $arbeit "sperre-$([guid]::NewGuid().ToString('N')).pid"
    $code = "while (-not ((Get-Service ExoSmtpRelay).Status -eq 'Running' -and (Test-Path '$ziel\VERSION') -and (Get-Content '$ziel\VERSION' -Raw).Trim() -eq '$Fassung')) { Start-Sleep -Milliseconds 300 }; " +
            "`$p = Start-Process powershell.exe -ArgumentList '-NoProfile','-Command','Start-Sleep -Seconds 900' -WorkingDirectory '$ziel\windows' -WindowStyle Hidden -PassThru; Set-Content '$pidDatei' `$p.Id"
    $w = Start-Process powershell.exe -ArgumentList @("-NoProfile", "-Command", $code) -WindowStyle Hidden -PassThru
    return @{ Waechter = $w; PidDatei = $pidDatei }
}
function Stop-Sperre($s) {
    Stop-Process -Id $s.Waechter.Id -Force -ErrorAction SilentlyContinue
    if (Test-Path $s.PidDatei) { Stop-Process -Id ([int](Get-Content $s.PidDatei)) -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
}
function Get-FirewallPort { $fw = @(Get-NetFirewallRule -DisplayName "EXO SMTP Relay - Web *"); "$((Get-NetFirewallPortFilter -AssociatedNetFirewallRule $fw[0]).LocalPort)" }
$sich = Join-Path $ziel ".install-alt"

$s = Start-SpaeteSperre "9.9.8"
try {
    $r = Install-Lauf (New-StummerBaum $Quelle "q5") "9-e5-1" @("-WebPort", "9443")
    Pruefe (Test-Path $s.PidDatei) "e5: Sperre griff erst waehrend der Lebenszeichen-Wartezeit"
    Pruefe ($r.Rc -ne 0 -and $r.Text -match "Ruecknahme UNVOLLSTAENDIG: windows") "e5: Ruecknahme UNVOLLSTAENDIG (windows) gemeldet"
    Pruefe ((Get-Fassung) -eq $version) "e5: VERSION wieder $version (app\ zurueck)"
    Pruefe ((Get-Umgebungsport) -eq "8443" -and (Get-FirewallPort) -eq "8443") "e5a: Dienst-Umgebung UND Firewall wieder 8443 (ist $(Get-Umgebungsport)/$(Get-FirewallPort))"
    Pruefe ((Test-Path "$sich\windows") -and (Test-Path "$sich\zurueckholen.json")) "e5: alte windows\ mit Merker in .install-alt"
    $r = Install-Lauf (New-Baum "q1") "9-e5-2"
    Pruefe ($r.Rc -ne 0 -and $r.Text -match "nicht zurueckholbar: windows") "e5b: Folgelauf bei Sperre bricht ab, ohne den Rest anzufassen"
    Pruefe ($r.Text -notmatch "Vorige Fassung .* zurueckgeholt" -and $r.Text -notmatch "alle Teile am Platz") "e5b: keine falsche Erfolgsmeldung, kein Loeschen"
    Pruefe (Test-Path "$sich\windows") "e5b: Sicherung der alten windows\ bleibt"
} finally { Stop-Sperre $s }
$r = Install-Lauf (New-Baum "q1") "9-e5-3"
Pruefe ($r.Rc -eq 0 -and $r.Text -match "zurueckgeholt \(Fassung $([regex]::Escape($version))\): windows") "e5: nach dem Entsperren alte windows\ zurueck, Exit 0"
$g = Get-Gesundheit
Pruefe ($null -ne $g -and $g.version -eq $version -and -not (Test-Path $sich)) "e5: /health $version, .install-alt weg"

if ($Gegenprobe048) {
    $s = Start-SpaeteSperre "9.9.8"
    try {
        $r = Install-Lauf (New-StummerBaum $Gegenprobe048 "q5g") "9g-e5-efbf608-1" @("-WebPort", "9443")
        Pruefe ((Get-FirewallPort) -eq "8443" -and (Get-Umgebungsport) -eq "9443") "Gegenprobe e5a efbf608: Firewall 8443, WEBUI_PORT 9443 (uneinheitlich)"
        $r = Install-Lauf $Gegenprobe048 "9g-e5-efbf608-2"
        Pruefe ($r.Text -match "alle Teile am Platz" -and -not (Test-Path "$sich\windows")) "Gegenprobe e5b efbf608: Folgelauf loescht die Sicherung der alten windows\"
    } finally { Stop-Sperre $s }
    $r = Install-Lauf (New-Baum "q1") "9g-wiederherstellen" @("-WebPort", "8443")
    Pruefe ($r.Rc -eq 0 -and (Get-Fassung) -eq $version -and (Get-Umgebungsport) -eq "8443") "Wiederherstellen nach e5-Gegenprobe"
}

# 10/11 -- Sperre IN .install-alt\windows --------------------------------------------------
function Start-SicherungsSperre([string]$Fassung) {
    $pidDatei = Join-Path $arbeit "sperre-$([guid]::NewGuid().ToString('N')).pid"
    $code = "while (-not ((Get-Service ExoSmtpRelay).Status -eq 'Running' -and (Test-Path '$ziel\.install-alt\windows') -and (Test-Path '$ziel\VERSION') -and (Get-Content '$ziel\VERSION' -Raw).Trim() -eq '$Fassung')) { Start-Sleep -Milliseconds 200 }; " +
            "`$p = Start-Process powershell.exe -ArgumentList '-NoProfile','-Command','Start-Sleep -Seconds 900' -WorkingDirectory '$ziel\.install-alt\windows' -WindowStyle Hidden -PassThru; Set-Content '$pidDatei' `$p.Id"
    $w = Start-Process powershell.exe -ArgumentList @("-NoProfile", "-Command", $code) -WindowStyle Hidden -PassThru
    return @{ Waechter = $w; PidDatei = $pidDatei }
}
function New-Baum997([string]$Basis, [string]$Name) {
    $b = Join-Path $arbeit $Name
    if (Test-Path $b) { Remove-Item -Recurse -Force $b }
    New-Item -ItemType Directory -Path $b | Out-Null
    foreach ($t in @("app", "windows", "VERSION", "CHANGELOG.md", "LICENSE.md", "NOTICE", "README.md")) {
        $q = Join-Path $Basis $t
        if (Test-Path $q) { Copy-Item -Recurse -Force $q (Join-Path $b $t) }
    }
    Set-Content -Path (Join-Path $b "VERSION") -Value "9.9.7" -NoNewline
    return $b
}
function Test-Laeuft([string]$Soll) { $g = Get-Gesundheit; return ((Get-DienstStatus) -eq "Running" -and $null -ne $g -and $g.version -eq $Soll) }

# Z1
$s = Start-SicherungsSperre "9.9.8"
try {
    $r = Install-Lauf (New-StummerBaum $Quelle "qz1") "10-z1-1"
    Pruefe (Test-Path $s.PidDatei) "Z1: Sperre in .install-alt\windows griff waehrend des Lebenszeichens"
    Pruefe ($r.Rc -ne 0 -and $r.Text -match "Ruecknahme UNVOLLSTAENDIG: windows") "Z1: UNVOLLSTAENDIG (windows) gemeldet"
    Pruefe (Test-Path (Join-Path $ziel "windows\service.py")) "Z1: windows\ am Platz (die neue - lieber als keine)"
    Pruefe (Test-Laeuft $version) "Z1: Dienst laeuft, /health $version"
    $r = Install-Lauf (New-Baum "q1") "10-z1-2"
    Pruefe ($r.Rc -ne 0 -and $r.Text -match "nicht zurueckholbar: windows") "Z1 Folgelauf: bricht ab"
    Pruefe ((Test-Path (Join-Path $ziel "windows\service.py")) -and (Test-Laeuft $version)) "Z1 Folgelauf: windows\ am Platz, Dienst laeuft mit $version"
} finally { Stop-Sperre $s }
$r = Install-Lauf (New-Baum "q1") "10-z1-3"
Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version) -and -not (Test-Path (Join-Path $ziel ".install-alt"))) "Z1: nach dem Entsperren Exit 0, $version, kein Rest"
if ($Gegenprobe049) {
    $s = Start-SicherungsSperre "9.9.8"
    try {
        $r = Install-Lauf (New-StummerBaum $Gegenprobe049 "qz1g") "10g-z1-97cc8bf"
        Pruefe (-not (Test-Path (Join-Path $ziel "windows")) -and (Get-DienstStatus) -ne "Running") "Gegenprobe Z1 97cc8bf: kein windows\ am Platz, Dienst gestoppt"
    } finally { Stop-Sperre $s }
    $r = Install-Lauf (New-Baum "q1") "10g-wiederherstellen"
    Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version)) "Wiederherstellen nach Z1-Gegenprobe"
}

# Z2
$s = Start-SicherungsSperre "9.9.7"
try {
    $r = Install-Lauf (New-Baum997 $Quelle "qz2") "11-z2-1"
    Pruefe (Test-Path $s.PidDatei) "Z2: Sperre in .install-alt\windows griff waehrend des Lebenszeichens"
    Pruefe ($r.Rc -eq 0 -and $r.Text -match "nicht loeschbar \(gesperrt\?\) - kein Fehler") "Z2: Upgrade erfolgreich, Exit 0, WARNUNG zum Rest"
    Pruefe (Test-Laeuft "9.9.7") "Z2: 9.9.7 laeuft"
    $r = Install-Lauf (New-Baum "q1") "11-z2-2"
    Pruefe ($r.Rc -ne 0 -and $r.Text -match "nicht entfernbar") "Z2 Folgelauf: bricht am Rest ab"
    Pruefe ($r.Text -notmatch "zurueckgeholt") "Z2 Folgelauf: nichts 'zurueckgeholt'"
    Pruefe ((Test-Path (Join-Path $ziel "windows\service.py")) -and (Test-Laeuft "9.9.7")) "Z2 Folgelauf: gutes windows\ bleibt, 9.9.7 laeuft"
} finally { Stop-Sperre $s }
$r = Install-Lauf (New-Baum "q1") "11-z2-3"
Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version) -and -not (Test-Path (Join-Path $ziel ".install-alt"))) "Z2: nach dem Entsperren Exit 0, $version, kein Rest"
if ($Gegenprobe049) {
    $s = Start-SicherungsSperre "9.9.7"
    try {
        $r = Install-Lauf (New-Baum997 $Gegenprobe049 "qz2g") "11g-z2-97cc8bf-1"
        Pruefe ($r.Rc -eq 0) "Gegenprobe Z2 97cc8bf: Upgrade Exit 0 (Rest bleibt still)"
        $r = Install-Lauf $Gegenprobe049 "11g-z2-97cc8bf-2"
        Pruefe ((-not (Test-Path (Join-Path $ziel "windows\service.py"))) -or (Get-DienstStatus) -ne "Running") "Gegenprobe Z2 97cc8bf: Folgelauf verwirft das gute windows\ bzw. Dienst gestoppt"
    } finally { Stop-Sperre $s }
    $r = Install-Lauf (New-Baum "q1") "11g-wiederherstellen"
    Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version)) "Wiederherstellen nach Z2-Gegenprobe"
}

# 12 -- offene Dateien -----------------------------------------------------------------
function Start-DateiSperre([string]$Datei, [string]$Fassung = "") {
    $pidDatei = Join-Path $arbeit "dsperre-$([guid]::NewGuid().ToString('N')).pid"
    $warte = ""
    if ($Fassung) {
        $warte = "while (-not ((Get-Service ExoSmtpRelay).Status -eq 'Running' -and (Test-Path '$Datei') -and (Get-Content '$ziel\VERSION' -Raw).Trim() -eq '$Fassung')) { Start-Sleep -Milliseconds 200 }; "
    }
    $code = $warte + "`$h = [System.IO.File]::Open('$Datei', 'Open', 'Read', 'Read'); Set-Content '$pidDatei' `$PID; Start-Sleep -Seconds 900"
    $w = Start-Process powershell.exe -ArgumentList @("-NoProfile", "-Command", $code) -WindowStyle Hidden -PassThru
    if (-not $Fassung) { for ($i = 0; $i -lt 50 -and -not (Test-Path $pidDatei); $i++) { Start-Sleep -Milliseconds 200 } }
    return @{ Waechter = $w; PidDatei = $pidDatei }
}
function Get-Anzahl([string]$Ordner) {
    if (-not (Test-Path $Ordner)) { return 0 }
    @(Get-ChildItem -LiteralPath $Ordner -Recurse -File -Force | Where-Object { $_.FullName -notmatch '\\__pycache__\\' }).Count
}
function Get-Reste { @(Get-ChildItem -LiteralPath $ziel -Force | Where-Object { $_.Name -match '\.relay-(sperrtest|verworfen)' } | ForEach-Object { $_.Name }) }

foreach ($fall in @(@{ Teil = "app"; Datei = "app\main.py" }, @{ Teil = "windows"; Datei = "windows\service.py" })) {
    $teil = $fall.Teil
    $vorher = Get-Anzahl (Join-Path $ziel $teil)
    $s = Start-DateiSperre (Join-Path $ziel $fall.Datei)
    try {
        Pruefe (Test-Path $s.PidDatei) "offen ${teil}: Datei $($fall.Datei) offen (Share Read)"
        foreach ($lauf in 1, 2) {
            $r = Install-Lauf (New-Baum "q1") "12-$teil-$lauf"
            Pruefe ($r.Rc -ne 0 -and $r.Text -match "gesperrt .*$teil.* - nichts verschoben") "offen $teil Lauf ${lauf}: Sperre gemeldet, nichts verschoben"
            Pruefe ((Get-Anzahl (Join-Path $ziel $teil)) -eq $vorher -and @(Get-Reste).Count -eq 0) "offen $teil Lauf ${lauf}: $vorher Dateien am Platz, keine Reste"
            Pruefe (Test-Laeuft $version) "offen $teil Lauf ${lauf}: Dienst laeuft, /health $version"
        }
        if ($Gegenprobe050) {
            $r = Install-Lauf $Gegenprobe050 "12g-$teil-aa45770"
            Pruefe ((Get-Reste) -contains "$teil.relay-sperrtest") "Gegenprobe offen $teil aa45770: Teilverschiebung sichtbar ($((Get-Reste) -join ', '); $(Get-Anzahl (Join-Path $ziel $teil)) von $vorher am Platz)"
            $r = Install-Lauf (New-Baum "q1") "12h-$teil-heilen"
            Pruefe ($r.Text -match "\.relay-sperrtest: \d+ Datei\(en\) nach $teil\\ zurueckgefuehrt") "Heilung offen ${teil}: Reste zurueckgefuehrt (unter Sperre)"
            Pruefe ((Get-Anzahl (Join-Path $ziel $teil)) -eq $vorher -and @(Get-Reste).Count -eq 0) "Heilung offen ${teil}: wieder $vorher Dateien, keine Reste"
        }
    } finally { Stop-Sperre $s }
    $r = Install-Lauf (New-Baum "q1") "12-$teil-entsperrt"
    Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version) -and @(Get-Reste).Count -eq 0) "offen ${teil}: entsperrt Exit 0, $version, keine Reste"
}

# offene Datei in .install-alt\windows waehrend des Lebenszeichens (kaputte neue Fassung)
$sollWindows = Get-Anzahl (Join-Path $ziel "windows")
$s = Start-DateiSperre (Join-Path $ziel ".install-alt\windows\service.py") "9.9.8"
try {
    $r = Install-Lauf (New-StummerBaum $Quelle "qo1") "12-alt-1"
    Pruefe (Test-Path $s.PidDatei) "offen .install-alt: Datei waehrend des Lebenszeichens geoeffnet"
    Pruefe ($r.Rc -ne 0 -and $r.Text -match "Ruecknahme UNVOLLSTAENDIG: windows") "offen .install-alt: UNVOLLSTAENDIG (windows) gemeldet"
    Pruefe ((Get-Anzahl (Join-Path $ziel "windows")) -eq $sollWindows -and (Get-Anzahl (Join-Path $ziel ".install-alt\windows")) -eq $sollWindows) "offen .install-alt: beide windows\ vollstaendig ($sollWindows Dateien), nichts geteilt"
    Pruefe (Test-Laeuft $version) "offen .install-alt: Dienst laeuft, /health $version"
    $r = Install-Lauf (New-Baum "q1") "12-alt-2"
    Pruefe ($r.Rc -ne 0 -and $r.Text -match "nicht zurueckholbar: windows" -and $r.Text -notmatch "Vorige Fassung .* zurueckgeholt") "offen .install-alt Folgelauf: bricht ehrlich ab"
    Pruefe ((Get-Anzahl (Join-Path $ziel "windows")) -eq $sollWindows -and (Test-Laeuft $version)) "offen .install-alt Folgelauf: windows\ vollstaendig, Dienst laeuft"
} finally { Stop-Sperre $s }
$r = Install-Lauf (New-Baum "q1") "12-alt-3"
Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version) -and @(Get-Reste).Count -eq 0 -and -not (Test-Path (Join-Path $ziel ".install-alt"))) "offen .install-alt: entsperrt Exit 0, keine Reste"
if ($Gegenprobe050) {
    $s = Start-DateiSperre (Join-Path $ziel ".install-alt\windows\service.py") "9.9.8"
    try {
        $r = Install-Lauf (New-StummerBaum $Gegenprobe050 "qo1g") "12g-alt-aa45770"
        Pruefe ((Get-Anzahl (Join-Path $ziel "windows")) -lt $sollWindows) "Gegenprobe offen .install-alt aa45770: windows\ am Platz unvollstaendig ($(Get-Anzahl (Join-Path $ziel 'windows')) von $sollWindows)"
    } finally { Stop-Sperre $s }
    $r = Install-Lauf (New-Baum "q1") "12h-alt-heilen"
    Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version) -and (Get-Anzahl (Join-Path $ziel "windows")) -eq $sollWindows -and @(Get-Reste).Count -eq 0) "Heilung nach aa45770: Exit 0, windows\ vollstaendig, keine Reste"
}

# 13 -- Z4: gleiche Fassung, kaputt ------------------------------------------------------
function Get-Baumhash([string]$Ordner) {
    $w = (Resolve-Path -LiteralPath $Ordner).Path.TrimEnd("\")
    $zeilen = @(Get-ChildItem -LiteralPath $w -Recurse -File -Force | Where-Object { $_.FullName -notmatch '\\__pycache__\\' } |
        ForEach-Object { "$($_.FullName.Substring($w.Length + 1))=$((Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash)" } | Sort-Object)
    $bytes = [Text.Encoding]::UTF8.GetBytes(($zeilen -join "`n"))
    "$($zeilen.Count):" + [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($bytes)).Replace("-", "").Substring(0, 16)
}
function New-GleicherKaputterBaum([string]$Basis, [string]$Name) {
    $b = New-StummerBaum $Basis $Name
    Set-Content -Path (Join-Path $b "VERSION") -Value $version -NoNewline
    return $b
}
$hApp = Get-Baumhash (Join-Path $ziel "app")
$hWin = Get-Baumhash (Join-Path $ziel "windows")
$r = Install-Lauf (New-GleicherKaputterBaum $Quelle "qz4") "13-z4"
Pruefe ($r.Rc -ne 0 -and $r.Text -match "ABBRUCH im Schritt 'Lebenszeichen'") "Z4: gleiche Fassung $version, kaputt -> Abbruch am Lebenszeichen"
Pruefe ($r.Text -notmatch "ergaenzt") "Z4: nichts nur 'ergaenzt'"
Pruefe ((Get-Baumhash (Join-Path $ziel "app")) -eq $hApp) "Z4: app\ per Hash wie vorher ($hApp)"
Pruefe ((Get-Baumhash (Join-Path $ziel "windows")) -eq $hWin) "Z4: windows\ per Hash wie vorher ($hWin)"
Pruefe ((Test-Laeuft $version) -and -not (Test-Path (Join-Path $ziel ".install-alt"))) "Z4: /health $version, keine Sicherung uebrig"
if ($Gegenprobe051) {
    $r = Install-Lauf (New-GleicherKaputterBaum $Gegenprobe051 "qz4g") "13g-z4-3095166"
    Pruefe ($r.Text -match "ergaenzt" -and (Get-Baumhash (Join-Path $ziel "app")) -ne $hApp) "Gegenprobe Z4 3095166: 'ergaenzt', app\ per Hash anders ($(Get-Baumhash (Join-Path $ziel 'app')))"
    $r = Install-Lauf (New-Baum "q1") "13g-wiederherstellen"
    Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version)) "Wiederherstellen nach Z4-Gegenprobe"
}

# 14 -- Knopf-Weg unter Windows: data\-Rechte und Wrapper-Neustart -------------------------
function Invoke-Tausch([string]$Ausdruck) {
    $code = "import sys, pathlib; sys.path.insert(0, r'$ziel\app'); import update_tausch as u; W = pathlib.Path(r'$ziel'); D = W / 'data'; print($Ausdruck)"
    $alt = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $env:PYTHONIOENCODING = "utf-8"
    try { $aus = @(& "$ziel\venv\Scripts\python.exe" -c $code 2>&1 | ForEach-Object { "$_" }) } finally { $ErrorActionPreference = $alt; Remove-Item Env:PYTHONIOENCODING -ErrorAction SilentlyContinue }
    $aus -join " "
}
$sidTyp = [System.Security.Principal.SecurityIdentifier]
function Test-FremdeAce { @((Get-Acl (Join-Path $ziel "data")).GetAccessRules($true, $false, $sidTyp) | Where-Object { "$($_.IdentityReference.Value)" -eq "S-1-5-32-551" }).Count -gt 0 }
& icacls.exe (Join-Path $ziel "data") /grant "*S-1-5-32-551:(OI)(CI)(R)" | Out-Null
Pruefe (Test-FremdeAce) "(a) fremde Berechtigung auf data\ gesetzt (Backup Operators: Read)"
$r = Invoke-Tausch "u.daten_rechte_setzen(W)"
Write-Host "  $r"
Pruefe ($r -match "Rechte auf data\\: entfernt: .*Allow Read") "(a) Updater-Weg meldet die entfernte Berechtigung"
Pruefe (-not (Test-FremdeAce)) "(a) fremde Berechtigung entfernt (dieselbe Logik wie install.ps1)"

$waechter = Join-Path $ziel "data\update\waechter.json"
$w = Get-Content $waechter -Raw | ConvertFrom-Json
$echt = "$($w.fassung)"
Pruefe ($echt -match '^[0-9a-f]{12}$') "(b) laufender Wrapper meldet seine Fassung ($echt)"
$sc = (& sc.exe qfailure ExoSmtpRelay | Out-String)
Pruefe ($sc -match "RESTART") "(b) SCM-Wiederherstellung gesetzt (install.ps1)"
# Wrapper-Neustart ueber den echten Weg: Auftrag im laufenden Wrapper, Fassung weicht ab -> der
# Wrapper beendet sich nach dem Ablauf, der SCM startet ihn neu (Labtest 0.2.55 ROT 3: die frueher
# genutzte geplante Aufgabe blieb "Queued").
$w.fassung = "000000000000"
[System.IO.File]::WriteAllText($waechter, ($w | ConvertTo-Json -Compress), (New-Object System.Text.UTF8Encoding($false)))
Remove-Item (Join-Path $ziel "data\update\nachbereitet.json") -ErrorAction SilentlyContinue
$pidVorher = (Get-CimInstance Win32_Service -Filter "Name='ExoSmtpRelay'").ProcessId
[System.IO.File]::WriteAllText((Join-Path $ziel "data\update\auftrag.json"), '{"nachbereiten": true, "protokoll": 1}', (New-Object System.Text.UTF8Encoding($false)))
$neu = $null
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 3
    $pid2 = (Get-CimInstance Win32_Service -Filter "Name='ExoSmtpRelay'").ProcessId
    $w2 = Get-Content $waechter -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json -ErrorAction SilentlyContinue
    if ($pid2 -and $pid2 -ne $pidVorher -and $w2 -and "$($w2.fassung)" -eq $echt -and (Get-DienstStatus) -eq "Running") { $neu = $w2; break }
}
Pruefe ($null -ne $neu) "(b) Wrapper beendet, SCM hat ihn neu gestartet (neue PID), Fassung $echt"
$st = Get-Content (Join-Path $ziel "data\update\status.json") -Raw -Encoding UTF8 | ConvertFrom-Json
Write-Host "  Status: $($st.text)"
Pruefe ("$($st.text)" -match "Neustart nach dem Ablauf \(SCM-Wiederherstellung\)" -and "$($st.text)" -match "Dienst-Wrapper neu gestartet \(Fassung $echt\)") "(b) Neustart angefordert und bestaetigt"
Pruefe (-not (Test-Path (Join-Path $ziel "data\update\wrapper_neustart.json"))) "(b) wrapper_neustart.json abgeraeumt"
Pruefe (Test-Laeuft $version) "(b) /health $version"

# 15 -- Bootstrap: Tausch durch den 0.2.54-Tauscher, Nachbereitung mit neuem Code --------------
if ($Stand054) {
    $r = Install-Lauf $Stand054 "15-bootstrap-0254"
    Pruefe ($r.Rc -eq 0 -and (Get-DienstStatus) -eq "Running") "Bootstrap: 0.2.54 installiert, alter Wrapper laeuft"
    $w = Get-Content $waechter -Raw | ConvertFrom-Json
    Pruefe (-not ($w.PSObject.Properties.Name -contains "fassung")) "Bootstrap: der 0.2.54-Wrapper meldet keine Fassung"
    $pidAlt = (Get-CimInstance Win32_Service -Filter "Name='ExoSmtpRelay'").ProcessId
    foreach ($teil in @("app", "windows")) {
        $ziel2 = Join-Path $ziel $teil
        Get-ChildItem -LiteralPath (Join-Path $Quelle $teil) -Force | ForEach-Object { Copy-Item -Recurse -Force $_.FullName $ziel2 }
    }
    Copy-Item -Force (Join-Path $Quelle "VERSION") (Join-Path $ziel "VERSION")
    Remove-Item (Join-Path $ziel "data\update\nachbereitet.json") -ErrorAction SilentlyContinue
    & icacls.exe (Join-Path $ziel "data") /grant "*S-1-5-32-551:(OI)(CI)(R)" | Out-Null
    Pruefe (Test-FremdeAce) "Bootstrap: fremde Berechtigung auf data\ (wie nach einem Knopf-Update ab 0.2.42)"
    $auftrag = [ordered]@{ nachbereiten = $true; angefordert_von = "installer_echt"; protokoll = 1 }
    [System.IO.File]::WriteAllText((Join-Path $ziel "data\update\auftrag.json"), ($auftrag | ConvertTo-Json -Compress), (New-Object System.Text.UTF8Encoding($false)))
    $fertig = $false
    for ($i = 0; $i -lt 80 -and -not $fertig; $i++) {
        Start-Sleep -Seconds 3
        $w2 = Get-Content $waechter -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json -ErrorAction SilentlyContinue
        $pid2 = (Get-CimInstance Win32_Service -Filter "Name='ExoSmtpRelay'").ProcessId
        $fertig = ($w2 -and ($w2.PSObject.Properties.Name -contains "fassung") -and $pid2 -ne $pidAlt -and (Get-DienstStatus) -eq "Running")
    }
    $st = Get-Content (Join-Path $ziel "data\update\status.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    Write-Host "  Status: $($st.text)"
    Pruefe ("$($st.text)" -match "Nachbereitung $([regex]::Escape($version)):") "Bootstrap: der alte Wrapper fuehrte die NEUE Nachbereitung aus"
    Pruefe (-not (Test-FremdeAce)) "Bootstrap: data\-Rechte nachgezogen"
    Pruefe ($fertig -and "$($st.text)" -match "Dienst-Wrapper neu gestartet") "Bootstrap: Wrapper neu gestartet, meldet jetzt seine Fassung"
    $nb = Get-Content (Join-Path $ziel "data\update\nachbereitet.json") -Raw | ConvertFrom-Json
    Pruefe ("$($nb.version)" -eq $version) "Bootstrap: nachbereitet.json = $version"
    $r = Install-Lauf (New-Baum "q1") "15-wiederherstellen"
    Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version)) "Wiederherstellen nach dem Bootstrap-Fall"
}

# 16 -- Deinstallation aus dem Installationsordner heraus (Abnahme 0.2.65-beta) -------------------
# Alex: ".\uninstall.ps1 -RemoveData" in ...\exo-smtp-relay\windows -> "Cannot remove the item ...
# because it is in use". Eigene PS-5.1-Sitzung, Prozess UND Sitzung stehen in $Ort.
function Uninstall-Lauf([string]$Skript, [string]$Ort, [string]$Name) {
    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
    $log = Join-Path $arbeit "$Name.log"
    $alt = $env:PSModulePath
    $env:PSModulePath = ""
    try {
        $p = Start-Process -FilePath "powershell.exe" -Wait -PassThru -NoNewWindow -WorkingDirectory $Ort `
            -RedirectStandardOutput $log -RedirectStandardError "$log.err" -ArgumentList @(
                "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                "Set-Location -LiteralPath '$Ort'; & '$Skript' -RemoveData; exit `$LASTEXITCODE")
    } finally { $env:PSModulePath = $alt }
    $err = "$(Get-Content "$log.err" -Raw -ErrorAction SilentlyContinue)"
    $text = (Get-Content $log -Raw -ErrorAction SilentlyContinue) + "`n" + $err
    Write-Host $text
    return @{ Rc = $p.ExitCode; Text = $text; Err = $err.Trim() }
}
$winOrt = Join-Path $ziel "windows"
# install.ps1 aus der Installation selbst: abgewiesen, bevor etwas verschoben wird.
$hashVorher = Get-Baumhash (Join-Path $ziel "app")
$r = Install-Lauf $ziel "16-install-aus-installation"
Pruefe ($r.Rc -ne 0 -and $r.Text -match "laeuft aus der Installation selbst") "install.ps1 aus der Installation: abgewiesen mit Meldung"
Pruefe ((Test-Laeuft $version) -and (Get-Baumhash (Join-Path $ziel "app")) -eq $hashVorher -and -not (Test-Path (Join-Path $ziel ".install-alt"))) "install.ps1 aus der Installation: nichts verschoben, Dienst laeuft"
if ($Stand054) {
    # Gegenprobe: das bisherige uninstall.ps1 (unveraendert seit 0.2.46) scheitert genau wie bei Alex.
    Copy-Item -Force (Join-Path $Stand054 "windows\uninstall.ps1") (Join-Path $winOrt "uninstall.ps1")
    $r = Uninstall-Lauf (Join-Path $winOrt "uninstall.ps1") $winOrt "16-gegenprobe-alt"
    Pruefe ($r.Rc -ne 0 -and $r.Text -match "in use" -and (Test-Path $ziel)) "Gegenprobe altes uninstall.ps1: scheitert im eigenen Ordner (in use), Ordner bleibt"
}
# Rest-Fall: eine offene Datei haelt etwas fest -> Exit 3, verstaendliche Meldung, keine rote Ausnahme.
New-Item -ItemType Directory -Force -Path (Join-Path $ziel "data") | Out-Null
$offen = Join-Path $ziel "data\offen-beim-deinstallieren.txt"
Set-Content -LiteralPath $offen -Value "x"
$neuSkript = Join-Path $arbeit "uninstall-neu.ps1"
Copy-Item -Force (Join-Path $Quelle "windows\uninstall.ps1") $neuSkript
if (-not (Test-Path $winOrt)) { New-Item -ItemType Directory -Force -Path $winOrt | Out-Null }
$s = Start-DateiSperre $offen
try {
    $r = Uninstall-Lauf $neuSkript $winOrt "16-rest-gesperrt"
    Pruefe ($r.Rc -eq 3) "Rest gesperrt: Exit 3"
    Pruefe ($r.Text -match "noch in Benutzung" -and $r.Text -match "Dienst, Startmenue-Eintrag, Eintrag unter Apps und Firewall-Regeln sind entfernt") "Rest gesperrt: verstaendliche Meldung"
    Pruefe (-not $r.Err -and $r.Text -notmatch "in use|Exception") "Rest gesperrt: keine rote Ausnahme (stderr leer)"
    Pruefe ((Test-Path $offen) -and -not (Get-Service -Name ExoSmtpRelay -ErrorAction SilentlyContinue)) "Rest gesperrt: nur die offene Datei bleibt, Dienst weg"
} finally { Stop-Sperre $s }
$r = Install-Lauf (New-Baum "q1") "16-neu-installieren"
Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version)) "Neu installiert fuer die Deinstallation"
# Eintrag unter "Einstellungen -> Apps" (Abnahme 0.2.66-beta): angelegt, zeigt auf uninstall.ps1
$apps = Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\ExoSmtpRelay" -ErrorAction SilentlyContinue
Pruefe ($null -ne $apps -and $apps.DisplayName -eq "EXO SMTP Relay" -and $apps.DisplayVersion -eq $version) "Apps-Eintrag: Name und Version $version"
Pruefe ($null -ne $apps -and $apps.UninstallString -like "*$winOrt\uninstall.ps1*-AusApps*" -and (Test-Path (Join-Path $winOrt "uninstall.ps1"))) "Apps-Eintrag: UninstallString ruft das vorhandene uninstall.ps1 -AusApps"
$r = Uninstall-Lauf (Join-Path $winOrt "uninstall.ps1") $winOrt "16-deinstallieren-aus-windows"
Pruefe ($r.Rc -eq 0 -and $r.Text -match "gewechselt nach" -and $r.Text -match "geloescht") "Deinstallation aus ...\windows heraus: Exit 0, Ordner verlassen, geloescht"
Pruefe (-not (Test-Path $ziel)) "Installationsordner vollstaendig entfernt"
Pruefe (-not (Get-Service -Name ExoSmtpRelay -ErrorAction SilentlyContinue)) "Dienst entfernt"
Pruefe (@(Get-NetFirewallRule -DisplayName "EXO SMTP Relay - *" -ErrorAction SilentlyContinue).Count -eq 0) "Firewall-Regeln entfernt"
Pruefe (-not (Test-Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\ExoSmtpRelay")) "Apps-Eintrag entfernt"

# 17 -- Prozess ueberlebt den Dienst (Abnahme 0.2.66-beta) -----------------------------------------
# Alex: erst uninstall.ps1 ohne -RemoveData (Dienst weg), dann mit -RemoveData -> "Access to the path
# 'servicemanager.pyd' is denied": ein Python-Prozess hielt das Modul noch geladen. Nachgestellt:
# Dienst entfernt, ein Python aus dem venv haelt servicemanager geladen.
function Start-Halter {
    $py = Join-Path $ziel "venv\Scripts\python.exe"
    # EIN Argument-String mit Anfuehrungszeichen: PS 5.1 fuegt ein Array ohne Quoting zusammen,
    # python -c bekaeme nur "import" (CI-Lauf 46703679377).
    $h = Start-Process -FilePath $py -ArgumentList '-c "import servicemanager, time; time.sleep(900)"' -WindowStyle Hidden -PassThru
    for ($i = 0; $i -lt 50; $i++) {
        $da = @(Get-Process | Where-Object { try { @($_.Modules.FileName) -like "*\servicemanager*.pyd" } catch { $false } })
        if ($da.Count -gt 0) { return $da }
        Start-Sleep -Milliseconds 200
    }
    return @()
}
$r = Install-Lauf (New-Baum "q1") "17-neu-installieren"
Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version)) "17: installiert"
Stop-Service ExoSmtpRelay -Force
& sc.exe delete ExoSmtpRelay | Out-Null
$halter = @(Start-Halter)    # @(): leere Rueckgabe waere $null (StrictMode)
Pruefe ($halter.Count -gt 0) "17: Python-Prozess haelt servicemanager.pyd ohne registrierten Dienst"
# Gegenprobe: uninstall.ps1 OHNE den Prozess-Schritt scheitert wie bei Alex.
$ohne = Join-Path $arbeit "uninstall-ohne-prozesse.ps1"
$text = Get-Content (Join-Path $Quelle "windows\uninstall.ps1") -Raw
$text = [regex]::Replace($text, '(?s)Write-Step "Prozesse aus \$InstallDir".*?\r?\n\}\r?\n\r?\n', '')
Set-Content -LiteralPath $ohne -Value $text -Encoding UTF8
Pruefe ($text -notmatch 'Write-Step "Prozesse aus' -and $text -match 'Write-Step "Startmenue-Eintrag"') "17 Gegenprobe: Prozess-Schritt wirklich herausgenommen"
# Den Ordner raeumt auch das Wegschieben (18) - die Gegenprobe prueft deshalb den PROZESS: ohne
# den Schritt laeuft ein Relay-Python nach der Deinstallation weiter.
$r = Uninstall-Lauf $ohne $arbeit "17-gegenprobe-ohne-prozesse"
Pruefe (@($halter | Where-Object { -not $_.HasExited }).Count -gt 0) "17 Gegenprobe ohne Prozess-Schritt: der Python-Prozess laeuft weiter"
$halter | ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
$r = Install-Lauf (New-Baum "q1") "17-neu-installieren-2"
Pruefe ($r.Rc -eq 0 -and (Test-Laeuft $version)) "17: erneut installiert"
Stop-Service ExoSmtpRelay -Force
& sc.exe delete ExoSmtpRelay | Out-Null
$halter = @(Start-Halter)
Pruefe ($halter.Count -gt 0) "17: Halter erneut gestartet"
$r = Uninstall-Lauf (Join-Path $Quelle "windows\uninstall.ps1") $arbeit "17-deinstallieren"
Start-Sleep -Seconds 1
Pruefe ($r.Rc -eq 0 -and $r.Text -match "Prozess\(e\) beendet" -and -not (Test-Path $ziel)) "17: Prozess beendet gemeldet, Ordner vollstaendig entfernt"
Pruefe (@($halter | Where-Object { -not $_.HasExited }).Count -eq 0) "17: kein Relay-Python laeuft mehr"

# 18 -- Geladene .pyd, deren Halter nicht beendet werden darf (Abnahme 0.2.66-beta) -----------------
# Bei Alex blieb nur servicemanager.pyd, ohne sichtbaren Prozess (vermutlich Ereignisprotokoll).
# Nachgestellt mit einer PowerShell, die die Datei per LoadLibrary laedt - uninstall.ps1 beendet nur
# Python-Prozesse, die PowerShell bleibt also, wie der Systemdienst bei Alex.
function Start-DllHalter([string]$Datei) {
    # Als eigene Datei mit -File: ueber -Command entfernt powershell.exe die Anfuehrungszeichen um
    # "kernel32.dll", Add-Type scheiterte still (CI-Laeufe 46712402753, 46716667668: nichts geladen).
    $pidDatei = Join-Path $arbeit "dllhalter-$([guid]::NewGuid().ToString('N')).txt"
    $skript = Join-Path $arbeit "dllhalter.ps1"
    Set-Content -LiteralPath $skript -Encoding UTF8 -Value @'
param([string]$Datei, [string]$Aus)
try {
    Add-Type -Namespace H -Name K -MemberDefinition '[DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)] public static extern System.IntPtr LoadLibraryEx(string p, System.IntPtr h, int f);'
    # 0x20 = LOAD_LIBRARY_AS_IMAGE_RESOURCE: als Abbild, ohne Abhaengigkeiten (python3x.dll)
    $m = [H.K]::LoadLibraryEx($Datei, [IntPtr]::Zero, 0x20)
    Set-Content -LiteralPath $Aus -Value "$($m.ToInt64()) $([Runtime.InteropServices.Marshal]::GetLastWin32Error())"
} catch { Set-Content -LiteralPath $Aus -Value "0 $($_.Exception.Message)" }
Start-Sleep -Seconds 900
'@
    $w = Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$skript`" -Datei `"$Datei`" -Aus `"$pidDatei`"" -WindowStyle Hidden -PassThru
    for ($i = 0; $i -lt 150 -and -not (Test-Path $pidDatei); $i++) { Start-Sleep -Milliseconds 200 }
    $geladen = "$(Get-Content $pidDatei -ErrorAction SilentlyContinue)".Trim()
    return @{ Prozess = $w; Modul = $geladen }
}
$pyd = Join-Path $ziel "venv\Lib\site-packages\win32\servicemanager.pyd"
$r = Install-Lauf (New-Baum "q1") "18-neu-installieren"
Pruefe ($r.Rc -eq 0 -and (Test-Path $pyd)) "18: installiert, $pyd vorhanden"
# Erst den Dienst weg (wie bei Alex) - sonst haelt dessen Python die Datei und die Vorpruefung luegt.
Stop-Service ExoSmtpRelay -Force
& sc.exe delete ExoSmtpRelay | Out-Null
Start-Sleep -Seconds 2
$h18 = Start-DllHalter $pyd
$halter = $h18.Prozess
try {
    Pruefe ($h18.Modul -and -not $h18.Modul.StartsWith("0")) "18: Halter hat die .pyd geladen (Modul/Fehler: $($h18.Modul))"
    $loeschbar = $true
    try { [IO.File]::Delete($pyd) } catch { $loeschbar = $false }
    Pruefe (-not $loeschbar -and (Test-Path $pyd)) "18: geladene .pyd laesst sich nicht loeschen (wie bei Alex)"
    # Gegenprobe: ohne das Wegschieben bleibt der Ordner, Exit 3.
    $ohne = Join-Path $arbeit "uninstall-ohne-wegschieben.ps1"
    $text = Get-Content (Join-Path $Quelle "windows\uninstall.ps1") -Raw
    $text = [regex]::Replace($text, '(?s)\r?\n    if \(Test-Path -LiteralPath \$InstallDir\) \{\r?\n        \$geladen = .*?\r?\n    \}\r?\n(?=    if \(Test-Path -LiteralPath \$InstallDir\) \{)', "`n")
    Pruefe ($text -notmatch '\$geladen = ') "18 Gegenprobe: Wegschieben wirklich herausgenommen"
    Set-Content -LiteralPath $ohne -Value $text -Encoding UTF8
    $r = Uninstall-Lauf $ohne $arbeit "18-gegenprobe-ohne-wegschieben"
    Pruefe ($r.Rc -eq 3 -and (Test-Path $pyd)) "18 Gegenprobe: Exit 3, .pyd bleibt"
    $r = Uninstall-Lauf (Join-Path $Quelle "windows\uninstall.ps1") $arbeit "18-deinstallieren"
    Pruefe ($r.Rc -eq 0 -and -not (Test-Path $ziel)) "18: Ordner vollstaendig entfernt trotz geladener .pyd"
    Pruefe ($r.Text -match "servicemanager.pyd ist noch geladen" -and (Get-ChildItem (Join-Path (Split-Path -Parent $ziel) "exo-smtp-relay-rest") -ErrorAction SilentlyContinue).Count -ge 1) "18: .pyd nach exo-smtp-relay-rest verschoben, gemeldet"
    Pruefe (-not $halter.HasExited) "18: der Halter (kein Python) wurde NICHT beendet"
} finally { Stop-Process -Id $halter.Id -Force -ErrorAction SilentlyContinue }

Write-Host "`nAlle Pruefungen bestanden." -ForegroundColor Green
# Der Actions-Wrapper beendet mit $LASTEXITCODE - das letzte curl der Gegenprobe ist absichtlich gescheitert.
exit 0
