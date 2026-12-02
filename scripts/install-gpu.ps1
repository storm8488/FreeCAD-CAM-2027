# SPDX-License-Identifier: LGPL-2.1-or-later
# Installe pyopencl (calcul sur la carte graphique) pour Fraiz : decompresse 5 wheels verifiees (SHA-256) dans
# %LOCALAPPDATA%\Fraiz\gpu\site, a part du Python de FreeCAD. Voir src\Mod\CAM2027\cam2027\gpu\install.py.
#
# Usage : powershell -ExecutionPolicy Bypass -File scripts\install-gpu.ps1 [-Wheels <dossier>] [-Download] [-Fraiz <dossier>]
param(
    [string]$Wheels = "$PSScriptRoot\..\gpu-wheels",
    [switch]$Download,
    [string]$Fraiz = "$env:USERPROFILE\Fraiz"
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$py = "$Fraiz\bin\python.exe"
if (-not (Test-Path $py)) { $py = "C:\Program Files\FreeCAD 1.1\bin\python.exe" }
if (-not (Test-Path $py)) { throw "python.exe de FreeCAD introuvable (-Fraiz <dossier>)." }
$pyArgs = @("-I", "$Root\src\Mod\CAM2027\cam2027\gpu\install.py", "--wheels", $Wheels)
if ($Download) { $pyArgs += "--download" }
& $py @pyArgs
exit $LASTEXITCODE
