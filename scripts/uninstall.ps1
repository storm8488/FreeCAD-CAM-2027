# Désinstallation par utilisateur de Fraiz (ex-CAM2027).
#   - supprime les raccourcis Bureau / menu Démarrer (Fraiz et l'ancien CAM2027) ;
#   - supprime les profils (%LOCALAPPDATA%\CAM2027\home du lanceur, %APPDATA%\Fraiz du logiciel et l'ancien
#     %APPDATA%\CAM2027)
#     après avoir copié leurs bibliothèques d'outils dans Documents\CAM2027-library-backup\<profil> ;
#   - avec -RemoveApp, supprime aussi le logiciel autonome (%USERPROFILE%\Fraiz et l'ancien %USERPROFILE%\CAM2027),
#     sauf un dossier depuis lequel Fraiz tourne encore (message, dossier gardé).
#     Le calcul GPU livre dans <Fraiz>\gpu part avec le logiciel ; celui du compte (%LOCALAPPDATA%\Fraiz\gpu) est gardé.
# Les projets (.FCStd, .nc, bibliothèques exportées) ne sont jamais supprimés, ni aucun FreeCAD installé.
# -App, -OldApp, -ShortcutDirs, -Profiles, -Backup : dossiers visés (par défaut ceux de l'utilisateur ; les tests passent des dossiers
# temporaires).
[CmdletBinding()]
param(
    [switch]$KeepProfile,
    [switch]$RemoveApp,
    [string]$App = "$env:USERPROFILE\Fraiz",
    [string[]]$ShortcutDirs = @([Environment]::GetFolderPath("Desktop"), (Join-Path ([Environment]::GetFolderPath("StartMenu")) "Programs")),
    [string[]]$Profiles = @((Join-Path $env:LOCALAPPDATA "CAM2027\home"), (Join-Path $env:APPDATA "Fraiz"), (Join-Path $env:APPDATA "CAM2027")),
    [string]$Backup = (Join-Path ([Environment]::GetFolderPath("MyDocuments")) "CAM2027-library-backup"),
    [string]$OldApp = "$env:USERPROFILE\CAM2027"
)
$ErrorActionPreference = "Stop"
# un -App choisi sans -OldApp : seul ce dossier est supprimé, pas l'ancien dossier de l'utilisateur
if ($PSBoundParameters.ContainsKey("App") -and -not $PSBoundParameters.ContainsKey("OldApp")) { $OldApp = "" }
# -File ne sait pas passer un tableau : plusieurs dossiers séparés par « ; » dans une seule valeur
$ShortcutDirs = @($ShortcutDirs | ForEach-Object { $_ -split ';' } | Where-Object { $_ })
$Profiles = @($Profiles | ForEach-Object { $_ -split ';' } | Where-Object { $_ })

foreach ($dir in $ShortcutDirs) {
    foreach ($lnk in @((Join-Path $dir "Fraiz.lnk"), (Join-Path $dir "CAM2027.lnk"))) {
        if (Test-Path $lnk) { Remove-Item $lnk; Write-Host "Supprimé : $lnk" }
    }
}
if (-not $KeepProfile) {
    $n = 0
    foreach ($profile in $Profiles) {
        $n += 1
        if (-not (Test-Path $profile)) { continue }
        $lib = Get-ChildItem -Path $profile -Recurse -Filter "*.cam2027tools" -ErrorAction SilentlyContinue
        if ($lib) {
            # un sous-dossier par profil : deux profils ont chacun leur library.cam2027tools
            $dest = Join-Path $Backup ("{0}-{1}" -f $n, (Split-Path -Leaf $profile))
            New-Item -ItemType Directory -Force $dest | Out-Null
            $lib | Copy-Item -Destination $dest -Force
            Write-Host "Bibliothèque(s) copiée(s) dans $dest"
        }
        Remove-Item -Recurse -Force $profile
        Write-Host "Profil supprimé : $profile"
    }
}
. (Join-Path $PSScriptRoot "legacy-app.ps1")
foreach ($dir in @($App, $OldApp)) {
    if (-not ($RemoveApp -and (Test-FraizApp $dir))) { continue }
    $running = Get-AppProcess $dir
    if ($running) {
        Write-Warning ("Fraiz tourne depuis {0} (PID {1}) : fermez-le puis relancez ; dossier gardé." -f $dir, (($running | ForEach-Object { $_.Id }) -join ", "))
        continue
    }
    Remove-Item -Recurse -Force $dir
    Write-Host "Logiciel supprimé : $dir"
}
Write-Host "Terminé. Les sources du dépôt et vos projets sont conservés."
