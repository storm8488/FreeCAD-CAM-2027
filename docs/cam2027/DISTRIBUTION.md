# Fraiz (ex-CAM2027) — logiciel autonome (étape 1 : distribution sans compilation)

Fraiz est un **logiciel séparé**, fabriqué à partir de la distribution FreeCAD 1.1.4 portable :
il garde la base CAM de FreeCAD (moteur de parcours, postprocesseurs, OpenCamLib) et **n'installe
pas** les ateliers de modélisation et les autres modules. Aucun FreeCAD installé n'est modifié ; les
deux coexistent.

## Fabriquer et installer

```bat
powershell -ExecutionPolicy Bypass -File scripts\build-distribution.ps1
powershell -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1
```

- Résultat : `%USERPROFILE%\Fraiz\` (≈ 2 Go), exécutables `bin\Fraiz.exe` (interface) et
  `bin\FraizCmd.exe` (console). Raccourcis « Fraiz » sur le Bureau et dans le menu Démarrer.
- Mise à jour depuis une distribution CAM2027 : relancer `install-shortcut.ps1` après la construction (l'ancien
  raccourci « CAM2027 » visait `bin\CAM2027.exe`, qui n'existe plus ; le script le retire). Depuis la 0.2.0, le
  script copie aussi l'ancien dossier de réglages `%APPDATA%\CAM2027` dans `%APPDATA%\Fraiz` s'il n'existe pas
  encore (réglages, profil machine, bibliothèque d'outils ; l'ancien dossier est gardé).
- Depuis la nuit 5 : le logiciel est dans `%USERPROFILE%\Fraiz`. La construction et `install-shortcut.ps1`
  déplacent l'ancien dossier `%USERPROFILE%\CAM2027` (s'il contient `bin\Fraiz.exe` ou `bin\CAM2027.exe`) vers
  `%USERPROFILE%\Fraiz` si celui-ci n'existe pas encore et si Fraiz ne tourne pas depuis l'ancien dossier ; sinon un
  message le dit et l'ancien dossier est gardé (le raccourci le vise alors). `uninstall.ps1 -RemoveApp` supprime
  les deux dossiers, sauf celui depuis lequel Fraiz tourne encore.
- Calcul GPU : `build-distribution.ps1` met pyopencl (5 wheels vérifiées par SHA-256, `gpu-wheels\` à la racine du dépôt ou `-GpuWheels`) dans `<Fraiz>\gpu\site` avec `THIRD-PARTY-LICENSES.md` à côté ; wheels absentes : la distribution se construit quand même, sans GPU, avec un message (`-NoGpu` pour ne pas essayer). Ajout après coup : `scripts\install-gpu.ps1 -Download -Fraiz <dossier>` ; `uninstall.ps1 -RemoveApp` l'emporte avec le logiciel.
- Réglages et bibliothèque d'outils : `%APPDATA%\Fraiz\v1-1\` (séparé de FreeCAD).
- Désinstaller : `scripts\uninstall.ps1 -RemoveApp` (bibliothèques d'outils copiées d'abord dans
  `Documents\CAM2027-library-backup\<n>-<profil>`, projets jamais supprimés).
- Les deux scripts prennent leurs dossiers en paramètres (`-App`, `-ShortcutDirs`, et pour la désinstallation
  `-Profiles`, `-Backup` ; plusieurs dossiers séparés par « ; ») : les tests les lancent sur des dossiers
  temporaires. Un paramètre mal orthographié est refusé (sans `[CmdletBinding()]`, PowerShell l'ignorerait et
  le script agirait sur les vrais dossiers).
- Pourquoi `%USERPROFILE%` et pas `%LOCALAPPDATA%` : depuis l'application Claude, `%LOCALAPPDATA%`
  est virtualisé (les processus ne voient pas le même dossier) ; le dossier du profil est réel.

## Identité (sans recompiler)

FreeCAD lit `bin\branding.xml` au démarrage (`src/App/Application.cpp`, `src/App/Branding.cpp`).
Source : `src/Mod/CAM2027/Resources/branding/`.

| Clé | Valeur |
|---|---|
| `Application`, `WindowTitle` | Fraiz |
| `ExeName`, `ExeVendor` | Fraiz (identifiant interne, nom du dossier de réglages) |
| `ExeVersion` | version de `cam2027/version.py` (titre « Fraiz 0.2.0 alpha ») |
| `WindowIcon`, `ProgramLogo`, `SplashScreen`, `AboutImage` | PNG de `branding/` : symbole, petit logo, écran de démarrage clair |
| `StartWorkbench` | `CAM2027Workbench` |
| `AppDataSkipVendor` | dossier de réglages `%APPDATA%\Fraiz` |
| `UserParameterTemplate` | `branding/user.cfg` : français, écran de démarrage, postprocesseur GRBL |

Au démarrage du logiciel, `cam2027/gui/standalone.py` retire du sélecteur tous les ateliers sauf
CAM2027 (les modules gardés comme bibliothèques en déclarent un), supprime le sélecteur d'atelier
(barre « Workbench » et Affichage > Sélecteur d'atelier, mémorisé masqué) et maintient le titre
« … - CAM2027 <version> » (FreeCAD y remet sa propre version à chaque document). `branding/fraiz.ico`
(16 à 256 px) est généré depuis le SVG par `scripts/make-icon.py` avec le Qt de la distribution.

## Logo (étape 4.6)

Logo validé par l'utilisateur : la **proposition horizontale** du dossier de direction artistique
(`docs/design/brand/logo-proposition.png`, F rouge, engrenage bleu, fraise). Le symbole est recadré
depuis sa partie gauche ; le texte de la proposition (« FreeCAD CAM ») est remplacé par le nom du
logiciel, **CAM2027**, et « FAO · USINAGE CNC », dans la même disposition (Segoe UI Black) : le
logiciel ne se présente pas sous le nom de FreeCAD. `scripts/make-branding.py` (lancé avec
`CAM2027.exe` ou `FreeCAD.exe`, pour les polices) produit les PNG de `branding/` : symbole 512 px,
logo pour fond clair et pour fond sombre (page d'accueil selon le thème), petit logo de la fenêtre,
écran de démarrage, icône 256 px ; `scripts/make-icon.py` en fait `fraiz.ico` (16 à 256 px) à la
construction. Le symbole reprend la forme du logo de FreeCAD (F et engrenage) : son usage public
reste à vérifier au regard des règles de marque du projet FreeCAD.

## Interface propre au logiciel (étape 2)

Dans le logiciel autonome seulement, `standalone.install_manipulator()` (appelé au chargement de
`InitGui.py`) enregistre un manipulateur d'ateliers FreeCAD (`FreeCADGui.addWorkbenchManipulator`) :
FreeCAD le réapplique à chaque reconstruction des menus, sans modifier ses fichiers.

| Menu | Contenu |
|---|---|
| Fichier | Nouveau projet, Ouvrir, Fichiers récents, Importer une pièce, Fermer, Enregistrer (sous, copie, tout), Quitter |
| Édition | Annuler, Rétablir, Recalculer, Préférences |
| Affichage | caméra, vues standard, style, zoom, axes, visibilité, transparence, barres d'outils, panneaux, barre d'état, thème CAM2027 |
| Préparer | Importer, Brut et montage, Bibliothèque d'outils, Profil machine |
| Usiner | Ajouter une opération, Recalculer les parcours |
| Simuler / Exporter | Simuler, Exporter le G-code |
| Aide | À propos de CAM2027 |

Retirés : menus Outils, Macro et Fenêtres ; commandes de modélisation (couper/coller, placement,
alignement, sélection avancée…), impression, import/export génériques, liens vers le site, le forum
et l'aide de FreeCAD. Barres d'outils retirées : Presse-papiers, Macro, Structure, Aide, Vues
individuelles, sélecteur d'atelier. La barre CAM2027 est groupée par étape (séparateurs).
Les menus Préparer / Usiner / Simuler / Exporter existent aussi en atelier dans FreeCAD complet ;
FreeCAD relisant leur titre en Latin-1, `standalone.fix_menu_titles()` rétablit les accents.

- **Page d'accueil** (`cam2027/gui/welcome.py`) : posée sur la zone centrale tant qu'aucun document
  n'est ouvert (Nouveau projet, Ouvrir, Démo guidée, projets récents `.FCStd` qui existent encore) ;
  elle disparaît dès qu'un document s'ouvre et revient quand le dernier se ferme.
- **Mode avancé** (Affichage > Mode avancé) : l'éditeur de propriétés FreeCAD est caché par défaut,
  l'arbre du modèle reste visible ; le choix est mémorisé (`BaseApp/Preferences/CAM2027/AdvancedMode`).
  Le panneau Tâches de FreeCAD reste disponible : le simulateur y affiche ses commandes.
- **Disposition** : FreeCAD mémorise la fenêtre à la fermeture ; le panneau Projet reprend sa
  position mémorisée (`restoreDockWidget`). Affichage > Disposition par défaut remet modèle à gauche,
  projet à droite, bibliothèque en bas, masque rapport / console / sélection et quitte le mode avancé.

## Modules : supprimés / gardés (preuve par les tests)

Supprimés (dossier `Mod\` absent, binaires `lib\*.pyd` retirés) : AddonManager, Assembly, BIM,
Fem, Help, Idf, Inspection, OpenSCAD, Plot, Points, ReverseEngineering, Robot, Start, Surface,
Test, Tux, Web, ainsi que les ateliers TechDraw, Spreadsheet et Measure.

Gardés **sans atelier visible** :

| Module | Pourquoi |
|---|---|
| CAM | moteur de parcours, postprocesseurs, simulateur |
| Part, Import | géométrie de base, lecture STEP |
| Mesh, MeshPart | STL, maillage pour OpenCamLib (3D) |
| Draft | import SVG / DXF |
| Sketcher, PartDesign, Show | formes des fraises FreeCAD (`Tools/Shape/*.fcstd`) — à remplacer pour les supprimer (prompt, étape suivante) |
| Material | matières des outils (API « assets » 1.1) |
| `lib\TechDraw.pyd`, `lib\Spreadsheet.pyd`, `lib\Measure.pyd` (binaires seuls) | l'ébauche adaptative appelle `TechDraw.findShapeOutline` ; `TechDraw.pyd` est lié à `Spreadsheet.pyd` et `Measure.pyd` (prouvé : sans eux, « DLL load failed while importing TechDraw ») |

Vérification (2026-10-20) : `bin\CAM2027Cmd.exe Mod\CAM2027\tests\run_all.py` → **50 tests OK** dans
la distribution ; `bin\CAM2027.exe Mod\CAM2027\tests\gui_smoke.py` → **OK** (atelier unique
CAM2027, titre CAM2027, 3D, 4e axe, simulateur enregistré) ; lancement réel : réglages dans
`%APPDATA%\CAM2027\v1-1`, interface en français, seul atelier CAM2027.

## Limites de cette étape

- Taille ≈ 2 Go : les bibliothèques partagées (Qt, OpenCascade, VTK/SMESH des modules supprimés…)
  sont encore copiées ; leur tri demande une analyse de dépendances DLL (à faire, avec tests).
- L'icône du fichier `CAM2027.exe` dans l'Explorateur reste celle de FreeCAD (ressource compilée
  dans l'exécutable) ; la fenêtre, la barre des tâches et les raccourcis utilisent l'icône CAM2027.
  Corrigé seulement par la compilation (étape 3) ou un éditeur de ressources (outil à télécharger).
- L'arbre du modèle reste celui de FreeCAD (le panneau Projet liste les opérations) : son
  remplacement complet par un arbre CAM2027 n'est pas fait.
- Distribution fabriquée sur FreeCAD 1.1.4 seulement (1.0.2 reste testé en atelier).
- Logo : images matricielles issues d'une proposition PNG (pas de master vectoriel) ; à 16 px, la
  fraise du symbole n'est plus lisible (F et engrenage restent reconnaissables).
