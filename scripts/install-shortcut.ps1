# Installe (par utilisateur) les raccourcis "Fraiz" sur le Bureau et dans le menu Démarrer.
# Cible : le logiciel autonome fabriqué par build-distribution.ps1 (%USERPROFILE%\Fraiz\bin\Fraiz.exe).
# Mise à jour : l'ancien dossier du logiciel %USERPROFILE%\CAM2027 est déplacé dans %USERPROFILE%\Fraiz si celui-ci
# n'existe pas encore et si Fraiz ne tourne pas depuis l'ancien dossier (sinon message ; le raccourci vise alors
# l'ancien dossier, qui marche toujours).
# Repli : le lanceur de développement (scripts\cam2027.cmd) si la distribution n'existe pas.
# Mise à jour depuis CAM2027 : l'ancien raccourci "CAM2027" qui visait ce logiciel (bin\CAM2027.exe, disparu) est retiré.
# N'installe rien dans Program Files et ne touche à aucune installation FreeCAD.
# Mise à jour depuis CAM2027 : les réglages de %APPDATA%\CAM2027 sont copiés dans %APPDATA%\Fraiz (nouveau dossier de
# réglages) s'il n'existe pas encore ; l'ancien dossier est gardé.
# -App, -OldApp, -ShortcutDirs, -OldSettings, -Settings : dossiers visés (par défaut ceux de l'utilisateur ; les tests passent des
# dossiers temporaires).
[CmdletBinding()]
param(
    [string]$App = "$env:USERPROFILE\Fraiz",
    [string[]]$ShortcutDirs = @([Environment]::GetFolderPath("Desktop"), (Join-Path ([Environment]::GetFolderPath("StartMenu")) "Programs")),
    [string]$OldSettings = (Join-Path $env:APPDATA "CAM2027"),
    [string]$Settings = (Join-Path $env:APPDATA "Fraiz"),
    [string]$OldApp = "$env:USERPROFILE\CAM2027"
)
# un -App choisi sans -OldApp (dossier de préparation...) : l'ancien dossier de l'utilisateur n'est pas déplacé
if ($PSBoundParameters.ContainsKey("App") -and -not $PSBoundParameters.ContainsKey("OldApp")) { $OldApp = "" }

# -File ne sait pas passer un tableau : plusieurs dossiers séparés par « ; » dans une seule valeur
$ShortcutDirs = @($ShortcutDirs | ForEach-Object { $_ -split ';' } | Where-Object { $_ })
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
. (Join-Path $PSScriptRoot "legacy-app.ps1")
$legacy = @((Join-Path $App "bin\CAM2027.exe"), (Join-Path $root "scripts\cam2027.cmd"))
if ($OldApp) {
    $legacy += Join-Path $OldApp "bin\CAM2027.exe"
    $null = Move-LegacyApp $OldApp $App
    if (-not (Test-Path (Join-Path $App "bin\Fraiz.exe")) -and (Test-Path (Join-Path $OldApp "bin\Fraiz.exe"))) {
        $App = $OldApp  # ancien dossier gardé (Fraiz y tourne) : le raccourci continue de marcher
    }
}
$exe = Join-Path $App "bin\Fraiz.exe"
if (Test-Path $exe) {
    $target = $exe
    $workdir = Join-Path $App "bin"
    $icon = Join-Path $App "branding\fraiz.ico"
    $description = "Fraiz - FAO / usinage CNC"
} else {
    $target = Join-Path $root "scripts\cam2027.cmd"
    $workdir = Join-Path $root "scripts"
    $icon = Join-Path $root "src\Mod\CAM2027\Resources\icons\CAM2027.ico"
    $description = "Fraiz (lanceur de développement)"
    Write-Host "Distribution absente ($exe) : raccourci vers le lanceur de développement."
}
if ((Test-Path $OldSettings) -and -not (Test-Path $Settings)) {
    Copy-Item -Recurse $OldSettings $Settings
    Write-Host "Réglages CAM2027 copiés : $OldSettings -> $Settings"
}
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in $ShortcutDirs) {
    $old = Join-Path $dir "CAM2027.lnk"
    if ((Test-Path $old) -and ($legacy -contains $shell.CreateShortcut($old).TargetPath) -and
        -not (Test-Path $shell.CreateShortcut($old).TargetPath)) {
        Remove-Item $old
        Write-Host "Ancien raccourci retiré : $old"
    }
    $lnk = Join-Path $dir "Fraiz.lnk"
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = $target
    $s.WorkingDirectory = $workdir
    $s.Description = $description
    if (Test-Path $icon) { $s.IconLocation = $icon }
    $s.Save()
    Write-Host "Raccourci créé : $lnk -> $target"
}
