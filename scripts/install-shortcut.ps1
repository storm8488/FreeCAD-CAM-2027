# Installe (par utilisateur) les raccourcis "Fraiz" sur le Bureau et dans le menu Démarrer.
# Cible : le logiciel autonome fabriqué par build-distribution.ps1 (%USERPROFILE%\CAM2027\bin\Fraiz.exe).
# Repli : le lanceur de développement (scripts\cam2027.cmd) si la distribution n'existe pas.
# Mise à jour depuis CAM2027 : l'ancien raccourci "CAM2027" qui visait ce logiciel (bin\CAM2027.exe, disparu) est retiré.
# N'installe rien dans Program Files et ne touche à aucune installation FreeCAD.
# Mise à jour depuis CAM2027 : les réglages de %APPDATA%\CAM2027 sont copiés dans %APPDATA%\Fraiz (nouveau dossier de
# réglages) s'il n'existe pas encore ; l'ancien dossier est gardé.
# -ShortcutDirs, -OldSettings, -Settings : dossiers visés (par défaut ceux de l'utilisateur ; les tests passent des
# dossiers temporaires).
[CmdletBinding()]
param(
    [string]$App = "$env:USERPROFILE\CAM2027",
    [string[]]$ShortcutDirs = @([Environment]::GetFolderPath("Desktop"), (Join-Path ([Environment]::GetFolderPath("StartMenu")) "Programs")),
    [string]$OldSettings = (Join-Path $env:APPDATA "CAM2027"),
    [string]$Settings = (Join-Path $env:APPDATA "Fraiz")
)

# -File ne sait pas passer un tableau : plusieurs dossiers séparés par « ; » dans une seule valeur
$ShortcutDirs = @($ShortcutDirs | ForEach-Object { $_ -split ';' } | Where-Object { $_ })
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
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
$legacy = @((Join-Path $App "bin\CAM2027.exe"), (Join-Path $root "scripts\cam2027.cmd"))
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
