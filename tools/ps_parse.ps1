# Parst alle PowerShell-Skripte des Relays (wie der Windows-Schritt in ci.yml). Aufruf: pwsh -File tools/ps_parse.ps1
# Hinweis: Hier parst PowerShell 7; ci.yml prüft zusätzlich mit Windows PowerShell 5.1. Was 7 ablehnt, lehnt 5.1 auch ab.
$ErrorActionPreference = "Stop"
$wurzel = Split-Path -Parent $PSScriptRoot
$dateien = @()
foreach ($muster in "app/scripts/*.ps1", "windows/*.ps1", "tests/*.ps1", "tools/*.ps1") {
    $dateien += @(Get-ChildItem -Path (Join-Path $wurzel $muster) -ErrorAction SilentlyContinue)
}
if ($dateien.Count -eq 0) { throw "keine .ps1-Dateien gefunden" }
foreach ($d in $dateien) {
    $fehler = $null
    [System.Management.Automation.Language.Parser]::ParseFile($d.FullName, [ref]$null, [ref]$fehler) | Out-Null
    if ($fehler.Count -gt 0) { $fehler | ForEach-Object { Write-Host $_.ToString() }; throw "Parse-Fehler in $($d.Name)" }
}
Write-Host "OK: $($dateien.Count) Skripte parsen"
