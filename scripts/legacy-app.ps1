# Reprise de l'ancien dossier du logiciel (%USERPROFILE%\CAM2027) vers le nouveau (%USERPROFILE%\Fraiz).
# Chargé par build-distribution.ps1 et install-shortcut.ps1 (« . $PSScriptRoot\legacy-app.ps1 »).

function Test-FraizApp([string]$Dir) {
    # un dossier n'est le logiciel que s'il contient son exécutable (Fraiz ou l'ancien CAM2027)
    if (-not $Dir) { return $false }
    (Test-Path (Join-Path $Dir "bin\Fraiz.exe")) -or (Test-Path (Join-Path $Dir "bin\CAM2027.exe"))
}

function Get-AppProcess([string]$Dir) {
    # processus lancés depuis ce dossier (Fraiz.exe, FraizCmd.exe, CAM2027.exe...)
    # chemin résolu depuis le dossier courant de PowerShell (pas celui de .NET, qui peut différer)
    $prefix = (Join-Path $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Dir) "")
    @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) })
}

# Déplace $Old vers $New si $Old est le logiciel, si $New n'existe pas et si rien ne tourne depuis $Old.
# Rend $true seulement si le dossier a été déplacé ; sinon dit pourquoi et garde l'ancien dossier.
function Move-LegacyApp([string]$Old, [string]$New) {
    if (-not (Test-FraizApp $Old)) { return $false }
    if (Test-Path $New) {
        Write-Host "Ancien dossier gardé ($Old) : $New existe déjà."
        return $false
    }
    $running = Get-AppProcess $Old
    if ($running) {
        $ids = ($running | ForEach-Object { "{0} ({1})" -f $_.ProcessName, $_.Id }) -join ", "
        Write-Warning "Fraiz tourne depuis $Old : $ids. Fermez-le puis relancez ce script ; l'ancien dossier est gardé."
        return $false
    }
    try {
        Move-Item -LiteralPath $Old -Destination $New -ErrorAction Stop
    } catch {
        Write-Warning "Ancien dossier non déplacé ($Old -> $New) : $($_.Exception.Message)"
        return $false
    }
    Write-Host "Ancien dossier repris : $Old -> $New"
    return $true
}
