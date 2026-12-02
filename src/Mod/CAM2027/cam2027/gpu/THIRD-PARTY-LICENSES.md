# Licences des paquets du calcul GPU

Ces cinq paquets Python sont les seules dependances ajoutees par le calcul sur carte graphique. Ils ne sont pas
dans le depot : `install.py` les decompresse dans un dossier propre a Fraiz (jamais dans le Python de FreeCAD) et
conserve le texte de chaque licence (`<dossier>/site/<paquet>.dist-info/licenses/`). Licences relevees dans le
champ `License-Expression` du fichier METADATA de chaque wheel.

| Paquet | Version | Licence |
|---|---|---|
| pyopencl | 2026.1.5 | MIT |
| pytools | 2026.1.1 | MIT |
| platformdirs | 4.14.9 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 (Python Software Foundation License 2.0) |
| siphash24 | 1.9 | Apache-2.0 OR LGPL-2.1-or-later (Fraiz utilise la licence LGPL-2.1-or-later) |

Toutes sont compatibles avec la licence de Fraiz (LGPL-2.1-or-later) ; les paquets sont utilises sans modification
et restent separes du code de Fraiz.
