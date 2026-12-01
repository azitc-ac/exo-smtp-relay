<#
.SYNOPSIS
    Entfernt den Windows-Dienst des EXO SMTP Relay.

.DESCRIPTION
    Haelt den Dienst an, hebt die Registrierung auf und entfernt die
    Firewall-Regeln. Das Installationsverzeichnis samt data\ (Einstellungen,
    Geraeteliste, Zertifikate) bleibt erhalten, sofern nicht -RemoveData
    angegeben ist.

.PARAMETER InstallDir
    Installationsverzeichnis. Vorgabe: C:\ProgramData\exo-smtp-relay

.PARAMETER RemoveData
    Auch das Installationsverzeichnis mit allen Daten loeschen.
.PARAMETER AusApps
    Aufruf ueber "Einstellungen -> Apps" (UninstallString aus install.ps1): fragt, ob die Daten
    mit geloescht werden sollen - dort gibt es keine Kommandozeile fuer -RemoveData.
#>
param(
    [string]$InstallDir = "C:\ProgramData\exo-smtp-relay",
    [switch]$RemoveData,
    [switch]$AusApps
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ($AusApps -and -not $RemoveData) {
    $antwort = Read-Host "Auch die Daten loeschen (Einstellungen, Geraeteliste, Zertifikate)? [j/N]"
    if ($antwort -match '^\s*(j|ja|y|yes)\s*$') { $RemoveData = $true }
}

function Write-Step([string]$msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Write-Ok([string]$msg)   { Write-Host "    OK: $msg" -ForegroundColor Green }
function Write-Warn([string]$msg) { Write-Host "    WARNUNG: $msg" -ForegroundColor Yellow }

# Liegt $Pfad in $Ordner (oder ist er es)? Gross/klein egal, "...\relay-alt" liegt NICHT in "...\relay".
function Test-RelayUnter([string]$Pfad, [string]$Ordner) {
    if (-not $Pfad -or -not $Ordner) { return $false }
    $p = [IO.Path]::GetFullPath($Pfad).TrimEnd('\', '/')
    $o = [IO.Path]::GetFullPath($Ordner).TrimEnd('\', '/')
    if ($p.Equals($o, [StringComparison]::OrdinalIgnoreCase)) { return $true }
    return $p.StartsWith($o + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -or
           $p.StartsWith($o + "/", [StringComparison]::OrdinalIgnoreCase)
}

# Abnahme 0.2.65-beta (Alex): ".\uninstall.ps1 -RemoveData" aus ...\exo-smtp-relay\windows heraus
# scheiterte an "Cannot remove the item ... because it is in use" - PowerShell loescht keinen
# Ordner, in dem die eigene Sitzung steht. Deshalb vorher hinaus: Sitzungsort UND Prozess-
# Arbeitsverzeichnis (pwsh 7 haelt es gleich, [IO]-Aufrufe nutzen es) auf den Elternordner.
function Exit-RelayOrdner([string]$Ordner) {
    $ausweich = Split-Path -Parent ([IO.Path]::GetFullPath($Ordner).TrimEnd('\', '/'))
    if (-not $ausweich -or -not (Test-Path -LiteralPath $ausweich)) { $ausweich = [IO.Path]::GetTempPath() }
    $gewechselt = $false
    $ort = Get-Location
    if ($ort.Provider.Name -eq "FileSystem" -and (Test-RelayUnter $ort.ProviderPath $Ordner)) {
        Set-Location -LiteralPath $ausweich
        $gewechselt = $true
    }
    if (Test-RelayUnter ([Environment]::CurrentDirectory) $Ordner) {
        [Environment]::CurrentDirectory = $ausweich
        $gewechselt = $true
    }
    if ($gewechselt) { return $ausweich }
    return ""
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Bitte als Administrator ausfuehren."
}

$venvPython = Join-Path $InstallDir "venv\Scripts\python.exe"
$service = Join-Path $InstallDir "windows\service.py"

$dienst = Get-Service -Name "ExoSmtpRelay" -ErrorAction SilentlyContinue
if ($dienst) {
    Write-Step "Halte Dienst an und entferne ihn"
    if ($dienst.Status -eq "Running") { Stop-Service -Name "ExoSmtpRelay" -Force }
    # Exit-Codes pruefen (wie install.ps1 seit 0.2.46): scheitert service.py, bleibt sc.exe.
    $entfernt = $false
    if ((Test-Path $venvPython) -and (Test-Path $service)) {
        # EAP lokal Continue: unter PS 5.1 waere eine stderr-Zeile sonst ein beendender Fehler.
        $vorher = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try { & $venvPython $service remove 2>&1 | Out-Null; $entfernt = ($LASTEXITCODE -eq 0) }
        finally { $ErrorActionPreference = $vorher }
    }
    if (-not $entfernt) {
        & sc.exe delete ExoSmtpRelay | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Dienst ExoSmtpRelay nicht entfernt (sc.exe delete: Exit $LASTEXITCODE)" }
    }
    Write-Ok "Dienst entfernt"
} else {
    Write-Ok "Kein Dienst ExoSmtpRelay registriert"
}

# Abnahme 0.2.66-beta (Alex): Nach einer ersten Deinstallation ohne -RemoveData war der Dienst weg,
# ein Prozess hielt aber noch venv\...\servicemanager.pyd ("Access denied" beim Loeschen). Deshalb
# IMMER - auch ohne registrierten Dienst - jeden Prozess beenden, der Dateien aus dem
# Installationsordner geladen hat. Kriterium sind die geladenen Module, nicht der Pfad der exe:
# venv\Scripts\python.exe startet den eigentlichen Interpreter aus der Python-Installation.
function Get-RelayProzesse([string]$Ordner) {
    @(Get-Process | Where-Object {
        if ($_.Id -eq $PID) { return $false }
        $p = $_
        try {
            if ($p.Path -and (Test-RelayUnter $p.Path $Ordner)) { return $true }
            # Nur Python-Prozesse ueber ihre Module - nie einen Systemprozess (svchost des
            # Ereignisprotokolls kann servicemanager.pyd ebenfalls geladen haben; dafuer unten das
            # Wegschieben der Datei).
            if ($p.ProcessName -notlike "python*") { return $false }
            foreach ($m in @($p.Modules)) { if (Test-RelayUnter $m.FileName $Ordner) { return $true } }
        } catch { }
        return $false
    })
}
Write-Step "Prozesse aus $InstallDir"
$prozesse = @(Get-RelayProzesse $InstallDir)   # @(): eine leere Rueckgabe waere $null (StrictMode, CI)
if ($prozesse.Count -gt 0) {
    foreach ($p in $prozesse) {
        Write-Host "    beende $($p.ProcessName) (PID $($p.Id))"
        Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
    }
    for ($i = 0; $i -lt 30 -and @(Get-RelayProzesse $InstallDir).Count -gt 0; $i++) { Start-Sleep -Milliseconds 500 }
    $rest = @(Get-RelayProzesse $InstallDir)
    if ($rest.Count -gt 0) { Write-Warn "noch aktiv: $(($rest | ForEach-Object { "$($_.ProcessName) ($($_.Id))" }) -join ', ')" }
    else { Write-Ok "$($prozesse.Count) Prozess(e) beendet" }
} else {
    Write-Ok "keine"
}

Write-Step "Startmenue-Eintrag"
Remove-Item -Path (Join-Path ([Environment]::GetFolderPath("CommonPrograms")) "EXO SMTP Relay.url") -ErrorAction SilentlyContinue
Write-Step "Eintrag unter Apps"
Remove-Item -Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\ExoSmtpRelay" -Recurse -ErrorAction SilentlyContinue
Write-Ok "entfernt"

Write-Step "Firewall-Regeln"
Get-NetFirewallRule -DisplayName "EXO SMTP Relay - *" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Write-Ok "entfernt"

if ($RemoveData) {
    Write-Step "Loesche $InstallDir"
    if (Test-Path -LiteralPath $InstallDir) {
        $ausweich = Exit-RelayOrdner $InstallDir
        if ($ausweich) { Write-Host "    Arbeitsverzeichnis lag im Installationsordner - gewechselt nach $ausweich" }
        Remove-Item -LiteralPath $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    # Abnahme 0.2.66-beta (Alex): Uebrig blieb nur venv\...\win32\servicemanager.pyd - "Access
    # denied" trotz Vollzugriff, kein Prozess mit diesem Modul sichtbar, Dienst und Ereignisquelle
    # schon weg. Die Datei enthaelt die Meldungstexte der Ereignisquelle; vermutlich hielt sie das
    # Ereignisprotokoll geladen (Annahme). Eine geladene DLL laesst sich nicht loeschen, aber auf
    # demselben Laufwerk umbenennen: Programmdateien (.pyd/.dll/.exe) daher aus dem Ordner
    # schieben und zum Loeschen beim Neustart vormerken - Daten (offene Dateien) NICHT, dort gilt
    # die Meldung unten.
    if (Test-Path -LiteralPath $InstallDir) {
        $geladen = @(Get-ChildItem -LiteralPath $InstallDir -Recurse -Force -File -ErrorAction SilentlyContinue |
                     Where-Object { $_.Extension -in @(".pyd", ".dll", ".exe") })
        if ($geladen.Count -gt 0) {
            $restOrt = Join-Path (Split-Path -Parent ([IO.Path]::GetFullPath($InstallDir).TrimEnd('\'))) "exo-smtp-relay-rest"
            New-Item -ItemType Directory -Force -Path $restOrt | Out-Null
            Add-Type -Namespace Relay -Name Datei -MemberDefinition '[DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] public static extern bool MoveFileEx(string a, string b, int f);' -ErrorAction SilentlyContinue
            foreach ($d in $geladen) {
                $neu = Join-Path $restOrt ("{0}-{1}" -f [guid]::NewGuid().ToString("N").Substring(0, 8), $d.Name)
                try {
                    Move-Item -LiteralPath $d.FullName -Destination $neu -Force -ErrorAction Stop
                    try { [Relay.Datei]::MoveFileEx($neu, $null, 4) | Out-Null } catch { }   # 4 = MOVEFILE_DELAY_UNTIL_REBOOT
                    Write-Host "    $($d.Name) ist geladen (vermutlich Ereignisprotokoll) - verschoben nach $restOrt, wird beim Neustart geloescht"
                } catch { }
            }
            try { [Relay.Datei]::MoveFileEx($restOrt, $null, 4) | Out-Null } catch { }
            Remove-Item -LiteralPath $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    if (Test-Path -LiteralPath $InstallDir) {
        # Ein anderes Programm haelt noch etwas fest (Explorer-Fenster, Editor, zweite PowerShell).
        # Keine rote Ausnahme: Dienst, Startmenue und Firewall sind schon weg, nur Dateien bleiben.
        $rest = @(Get-ChildItem -LiteralPath $InstallDir -Recurse -Force -File -ErrorAction SilentlyContinue | Select-Object -First 5 | ForEach-Object { $_.FullName })
        Write-Host ""
        Write-Host "    WARNUNG: $InstallDir ist nicht vollstaendig geloescht - etwas darin ist noch in Benutzung." -ForegroundColor Yellow
        if ($rest.Count -gt 0) { Write-Host "    Noch vorhanden u. a.: $($rest -join ', ')" -ForegroundColor Yellow }
        Write-Host "    Dienst, Startmenue-Eintrag, Eintrag unter Apps und Firewall-Regeln sind entfernt." -ForegroundColor Yellow
        Write-Host "    Fenster und Programme schliessen, die dort Dateien offen haben, dann loeschen mit:" -ForegroundColor Yellow
        Write-Host "      Remove-Item -Recurse -Force '$InstallDir'" -ForegroundColor Yellow
        exit 3
    }
    Write-Ok "geloescht"
} else {
    Write-Host ""
    Write-Host "Daten bleiben unter $InstallDir\data (Einstellungen, Geraeteliste, Zertifikate)."
    Write-Host "Vollstaendig entfernen: .\uninstall.ps1 -RemoveData"
}
