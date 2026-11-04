# CAM2027 — Tests et benchmarks

## Tests automatiques (console)

```bat
scripts\cam2027-tests.cmd            # tout
scripts\cam2027-tests.cmd test_tools # un module
```

Exécutés par `FreeCADCmd.exe -M src\Mod\CAM2027 tests\run_all.py` (unittest). Résultat
détaillé dans `src/Mod/CAM2027/tests/last-run.txt`.

| Module | Tests | Ce qui est vérifié |
|---|---|---|
| `test_tools.py` | 18 | unités (mm/in, mm/min, rad/deg) ; construction des 20 types ; conventions d'angles (cône V 60° = hauteur calculée, rejet 180°) ; validations (dent > totale, rayon > D/2, dents < 1) ; relations n/Vc et Vf/fz dans les deux sens pilotes ; assemblage (sortie > L, taillé dans le porte-outil, alésage ≠ queue) ; duplication (nouveaux ids) ; bibliothèque : aller-retour JSON + révision, recherche/filtres/favoris, édition groupée atomique, suppression protégée, instantané figé, refus d'une version future, import Fusion synthétique (champs inconnus rapportés, pouces convertis, outil non supporté ignoré) ; fusion des outils de démarrage manquants (par nom, numéros libres, porte-outil réutilisé, idempotent) |
| `test_pipeline.py` | 24 | **chaîne complète** : bibliothèque → projet → STEP (plaque 80×60×10 avec poche, îlot et avant-trou Ø6,8) → brut à marges (84×64, Z max 11) → G54 + bride → poche (face du fond) + contour extérieur → recalcul (commandes > 10, XYZ seulement, Z min 4 / 0, avance 1800 copiée dans le ToolController, modification du préréglage sans effet) → export GRBL (G21, G54, enveloppe, F1800, S18000, statut « non vérifiable » pour les courses inconnues, fiche avec tableau d'outils) → sauvegarde → réouverture (instantané, machine, 2 opérations, registre, mêmes commandes, même enveloppe) ; export **bloqué** si la course X est dépassée ; rejet des mots A/B/C sans axe, des pouces (G20) et des codes non GRBL ; ToolBit FreeCAD pour chaque outil de la bibliothèque de démarrage (diamètre, angle inclus, angle de pointe foret) ; **surfaçage** de la face supérieure (passe 1 mm, Z min 9, centre outil hors de la pièce avec `ClearEdges`) ; **fraisage de filet** M8 × 1,25 dans l'avant-trou avec la fraise à fileter 4 mm (diamètres résolus depuis la table FreeCAD 6H à 50 % : 8,17 / 6,7795, pas 1,25, G3, Z min 0, rayon de la dernière passe autour du centre du trou ; refus d'un pas hors plage outil, d'un outil non fileteur, d'un filet inconnu) ; **chanfrein** 1 mm + 0,5 des arêtes supérieures avec le V-bit 90° (Z 8,5, contour décalé de 0,55, G2) ; libellés/limites des stratégies tous traduits et `missing_translations('fr')` vide ; **specs de paramètres** (chaque propriété exposée a un libellé/onglet/aide traduits ; genres, énumérations, lecture/écriture typées sur une opération) ; **modification d'opérations** (mise à jour + registre, ordre, activation, duplication juste après l'original, changement de désignation de filet, suppression avec ToolController/ToolBit, géométrie) ; **habillages** (attaches : 4 positions, remontées au sommet des attaches, une seule occurrence du contour dans le G-code ; rampe : plus de plongée verticale ; retrait et retour à l'opération nue) ; **perçage** sans sélection (trou détecté automatiquement, G83, centre du trou) ; **hélice** dans l'avant-trou (G2/G3, rayon dans le trou) et **gravure** des arêtes supérieures (Z 9,5, enveloppe 80×60) ; **changement d'outil** (préréglage : avance 600 dans le même contrôleur ; coupant 3 mm : nouveau contrôleur, ancien supprimé, contour décalé de 1,5 ; outil non fileteur refusé sur un filetage) ; **dogbones** sur la poche (centre outil au-delà du décalage de paroi dans les angles, retour au parcours nu après retrait) ; **V-carve** du fond de poche (axe médian dans la poche, Z min = profondeur finale imposée) et **rainure** entre deux points personnalisés (Z 8, X 10..70) ; **flux 2D** : SVG, panneau 12 mm (Z 0 / -12), découpe extérieure du rectangle (décalage 3), poche 2D du cercle (Z -3, dans le cercle), V-carving du rectangle (Z -4), gravure du cercle, export sans erreur ; **états de calcul** (à calculer, calculé, à recalculer après modification, inactive, avertissement, échec sans mouvement de coupe) ; **récapitulatif avant export** (unités, repère, état des opérations, contrôles jamais « ok » quand des données machine manquent, opération à recalculer signalée) ; libellé traduit pour chaque champ machine / axe A ; **finition 3D** d'un dôme (surface : aucun point de coupe sous la surface, sommet atteint ; Z constant : au moins 4 niveaux ; ébauche 3D : faces en relief choisies automatiquement, au moins 5 niveaux, distance au dôme ≥ rayon outil + surépaisseur) ; **4e axe indexé** (barreau sur l'axe A, brut rond d'axe X : refus sans centre / sens, refus « toute la pièce », poche du dessus à A0 et du flanc à A90 au même Z 10 et dans X 25..55 / Y -5..5, `G0 A0` puis `G0 A90` avant les bonnes opérations, aucune erreur, avertissement GRBL, réordonnancement et réindexation, positionnement manquant détecté, plage A dépassée refusée et signalée, A pendant une coupe refusé) ; **relief depuis une image** (bosse gaussienne connue en PNG 80×60 px → solide 60×45×9 valide ; 56 points : matière 0,15 mm sous la hauteur attendue, vide 0,15 mm au-dessus ; inversion = creux ; JPG lu en console ; finition 3D boule 6 mm : aucun point sous la surface, sommet suivi ; ébauche 3D : au moins 4 niveaux, aucune matière au-dessus de Z sous le disque de la fraise) ; **4e axe continu** (gravure enroulée d'un rectangle presque un tour et d'une hélice sur un brut rond R20 : refus sans axe A, G93 présent, A en coupe uniquement en G93, F sur chaque mouvement, retour G94, aucune erreur, A 0..360, plus de 100 points de coupe ramenés sur le dessin à 0,02 mm, vitesse réelle = avance du préréglage à 2 %, niveaux -0,25 / -0,5, aperçu 3D sur le dessin, vitesse angulaire au-delà du profil refusée, F manquant et fin en G93 refusés, dessin plus long que la circonférence signalé, régénération identique après réouverture) |
| `test_sim.py` | 16 | **contrôle matière** : rainure fraise plate (volume à 2 %, fond et bord exacts), profils boule et V 90° exacts au centre des colonnes, profil torique, arc G2 découpé sur son rayon, descente rapide dans la matière comptée (dégagement vertical vers le haut jamais compté), dessus d'une boîte et d'une sphère ; paroi verticale pile sur les centres des colonnes (fraise tangente : aucune entaille ; 0,6 mm dans la paroi : entaille) ; **filetage sans sélection** de la plaque (M6 demandé, M8 × 1,25 retenu pour l'avant-trou de 6,8 mm, filet compté jusqu'au diamètre majeur : aucune entaille, un seul défaut « trou pas percé ») ; **équivalences du balayage par paquets** : paquets vectorisés = segment par segment (plate, boule, conique, pentes, verticales), rapides pré-contrôlés, remplissage par colonnes = fenêtres cellule pour cellule sur 6 polylignes aléatoires, dessus de pièce rastérisé par groupes (boîte, sphère, cône, parois, hors pièce) ; **vérification 3D des entailles** (fraise tangente 0,05 mm dans une marche = 0,05 et non 8 mm, sous un surplomb = la fraise traverse la dalle, vraie plongée = 2 mm ; bord de silhouette non compté) ; projets : surfaçage à Z 10 de la plaque (aucune entaille, 5376 mm³ enlevés à 3 %, 6 mm de reste dans la poche non usinée), puis à Z 9 (entaille 1,0 mm, plus de 1000 cellules) ; finition boule d'un dôme (entaille < 0,02 mm, reste moyen < 0,3 mm) ; **collisions** : enveloppe d'un assemblage (taillé 0-5, queue 5-8, porte-outil ER20 8-28 Ø28 / 28-43 Ø34), matière au-dessus de la queue (4 mm), bride touchée à 2,9 mm et pas à 3,1 mm, porte-outil au-dessus / dans la hauteur d'une bride ; contour en passe de 10 mm avec une fraise taillée sur 5 mm (frottement > 4 mm, opération et n° de commande), sortie 8 mm (porte-outil sous le dessus de la plaque), bride sur le trajet (touchée d'abord par le porte-outil), sans bride = « non contrôlé » ; export bloqué par ces collisions, puis « non vérifiable » après modification ; projet propre = tout « OK » ; assemblage sans porte-outil = « non contrôlé » |
| `test_inlay.py` | 4 | **fond plat** (rectangle 40×20, V 60° limité à 2 mm, fraise 3 mm : ordre des opérations, 4 angles vifs, fraise plate hors de la bande du V-bit ; matière simulée : fond à -2, flancs z = -d / tan 30° sur les deux côtés, angles sur la diagonale, rien hors du dessin ; forme trop étroite refusée) ; **incrustation** (femelle 4, départ mâle 2, mâle 4 : profondeurs incohérentes refusées, 4 + 4 opérations valides, mâle retourné sur la femelle simulée à 0,1 mm : interférence < 0,12, flancs en contact, colle 2 mm au fond, 2 mm entre planches) ; **imbrication** (ligne d'horizon : 6 rectangles dans 280×180 sans chevauchement à 5 mm, bande tournée, pièce trop grande rapportée ; projet : 3 copies + disque + triangle dans 300×200, contours sans intersection, utilisation exacte, panneau 300×200 repris à la création du job, refus après le job, 4 pièces sur 6 quand la surface ne permet pas plus) |
| `test_ui_logic.py` | 15 | logique derrière l'interface (bugs trouvés en test utilisateur) : outil compatible par stratégie (V-carving refuse la fraise plate, chaque stratégie a un outil de démarrage), fonds de poche et dessus trouvés sans sélection (fond sous un surplomb de rainure en T écarté), réglages initiaux (échantillonnage 3D, liaisons de l'adaptative), repli de la projection du mode « modèle » quand `concatenate` échoue, **plantage du brut par un maillage** (STL ouvert refusé au job, clone sans forme après le job : la garde de FreeCAD ne boucle plus) et le STL réel de 215 552 triangles de l'utilisateur (surface 3D, brut de 12,12 mm, contour refusé), STL fermé converti en solide (6 faces pour un cube, maillage gardé masqué, un seul candidat), brut / clone / bride exclus des pièces, fusion d'un assemblage empilé (aucune entaille au contour), contrôle retrouvé après relecture du projet et après réouverture du fichier, messages traduits (`Msg`, `UserError`, imbriqués) ; **plantage du brut** : fichier importé deux fois (avertissement, doublons reconnus, fusion jamais vide, forme vide refusée avant le brut, brut créé) et le STEP réel de l'utilisateur importé deux fois (fusion brute refusée, 2 corps uniques, brut de 47 mm) |
| `test_theme.py` | 5 | jetons : mêmes rôles dans les deux thèmes, chaque rôle et niveau d'état utilisé par l'interface existe ; chaque icône référencée existe en sombre et en clair ; feuille de style résolue (aucun gabarit restant, accolades équilibrées) ; préférence de thème ; couleurs de scène converties en RGBA FreeCAD, rien d'écrit hors du lanceur |
| `test_import.py` | 5 | STEP (volume), STL (maillage puis solide ; ouvert : surface 3D non cousue sur 1.1, maillage sur 1.0), SVG (3 contours fermés), DXF (ligne + cercle, lecteur C++ en console), extensions inconnues / fichier absent |
| `test_nuit_s4.py` **[S4]** | 9 | **finition à crête constante** : pas déduit de la crête (boule, torique, refus d'une fraise plate) ; dôme boule 6 mm, crête 0,02 mm : crête mesurée sur une carte de hauteur à 0,05 mm (deux bandes qui croisent toutes les passes, distance normale à la sphère) <= 0,022 mm sur le dôme et sur le plat et > 0,01 mm sur le plat, entaille < 0,02 mm, contrôle matière sans entaille, temps <= 2 x la finition 3D de FreeCAD ; **pentu / peu incliné** (angle limite 30°) : passes à Z constant sur la bande raide, crête respectée ; **usinage rotatif continu** (cylindre R20 à poche R18 et bosse sphérique, brut R21, pièce de test contrôlée par sections) : finition 3D rotative boule 6 + poche enroulée plate 3, carte radiale déroulée simulée = pièce à ± 0,05 mm (fond de poche, cylindre, bosse), aucune entaille, vitesse réelle de chaque mouvement G93 = avance de son opération à 2 %, export sans erreur, aperçu 3D ; contour enroulé : centre de l'outil à 1,5 mm du dessin dans le plan réel de chaque niveau, deux niveaux, fraise trop grosse refusée ; **projection sur la pièce** : texte « S4 » (arial) gravé à 0,5 mm au V-bit 90° sur le dôme, chaque point à 0,5 mm sous la surface (± 0,01), profondeur mesurée sur une carte de hauteur à 0,05 mm 0,5 ± 0,05 mm le long du texte, rien d'enlevé hors de la portée du V-bit (d / (1 - pente) côté montée), export sans erreur, retour à plat ; V-carving et contour projetés : profondeur sous la surface = profondeur à plat ; refus d'une finition 3D et d'une double projection |
| `test_jour3_b2.py` **[B2]** | 8 | **contrôle matière contre un calcul exact** : torique et conique sur pentes, rampe à 45°, diagonale et hélice = la fraise posée tous les 2 µm à 0,005 mm ; dessus triangulé d'un bol et d'un dôme analytiques à 0,012 mm ; boule exactement tangente dans un bol (descente calculée à la main) : aucune entaille ; fraise sous un surplomb : entaille (demi-épaisseur de la dalle) ; queue Ø6 le long d'une rampe à 26,6° : dépassement exact 0,224 mm ; rapport sans opération simulée ≠ « aucune entaille » ; brut de la reprise après un perçage en cycles G81 (trous enlevés) ; remplissage de la boule à Z constant = fenêtres, cellule pour cellule, sur 5 parcours aléatoires |
| `test_jour3_b5.py` **[B5]** | 24 | **G-code GRBL 1.1** : pause M5 / M0 à chaque changement d'outil (pas au premier, pas entre deux opérations du même outil ; palpeur puis fraise), deux outils sous le même numéro refusés (habillages compris), enveloppe sans les mouvements relatifs / G10 / G92 / G28 / G53 (programme palpé non refusé sur la course Z), arcs refusés par GRBL (rayon de fin à 0,02 mm, G18, sans centre, R trop petit), avance non définie (y compris après G93 -> G94), coupe broche arrêtée (avant M3, après M5, S0 ; palpage exclu), fin de programme, M7 / M56, lignes de plus de 80 caractères, commentaires imbriqués (« Contour (copy) », palpage) et texte hors mots ; **4e axe indexé** : remontée avant rotation au-dessus du brut carré balayé (Z > 21,2) ; **fiche** : opérations désactivées / supprimées exclues, ordre du programme ; **import** : STL / OBJ vides, 3MF, STEP sans nom de produit, dessin hors de Z 0 posé sur le panneau ; **Fusion** : réimport sans doublon, numéros renumérotés, archives tronquées / corrompues et outils mal formés, préréglage Vc / fz seuls ; bibliothèque utilisateur illisible mise de côté |
| `test_jour4_c4.py` **[C4]** | 7 | **parois radiales** (poche R20 -> R17 en une passe, fraise 3 mm : paroi à 0,262 mm du plan radial sans l'option, 0,004 mm avec ; G93 XYZA à la vitesse de la pointe ± 2 %) ; **contrôle matière 4e axe** (aucune entaille, volume de la poche à 3 %, 0,4 mm de trop détecté ; carte de rayon : rainures boule / V-bit exactes sur le cylindre, rapide dans la matière compté, remontée dans la rainure non comptée) ; **dessin paramétrique** (aires des formes, texte « AB » -> « ABH » poché, réouverture du fichier, nœuds déplacés / supprimés) ; **imbrication** (sens du fil en forme réelle et en rectangles, groupe cadre + insert, fils contraires refusés). Scénarios `c4-rotary-radial`, `c4-vectors`, `c4-nesting` (`tests/gui_scenarios_c4.py`) |
| `test_aspire_a.py` **[A]** | 12 | **le brut d'abord** : origine sur les 9 points et zéro Z dessus / lit, décalage, brut boîte / cylindre / barre du 4e axe (refus sans centre de l'axe A), nombre de points de la résolution ; job sans pièce (créé, enregistré, rouvert, contrôle matière sans parcours), brut à marges refusé sans pièce, STEP puis SVG importés et posés dans le brut (centrés, dessus au dessus du brut) devenus la pièce du job, contour calculé, contrôle matière à la résolution choisie ; ancien ordre inchangé (rien déplacé, rien écrit à la lecture), réglage relu sur un brut boîte quelconque et sur une barre du 4e axe |
| `test_jour5_d2.py` **[D2]** | 2 | **contrôle matière plus rapide, même carte** : pentes et plongées balayées par paires (segment, cellule de la capsule) = fenêtres communes à 10⁻⁹ mm près pour la plate, la boule, la torique et trois coniques, sur des polylignes aléatoires (segments minuscules, longs, points, Z changeant à chaque mouvement comme en V-carving) ; conique au minimum exact sur des pentes = la fraise posée tous les 2 µm (jamais au-dessus, 4 µm au plus en dessous) |
| `test_aspire_b.py` **[B]** | 17 | **modèle 3D placé dans le brut** : chaque orientation initiale amène la bonne face vers +Z (boîte tournée = boîte OpenCascade, plot de la face avant en haut), rotation autour de Z après l'orientation, taille proportionnelle ou libre (boîte et volume exacts, dessin plat), plan zéro (Z 0 du fichier ramené dans la hauteur du modèle), profondeur sous le dessus du brut, centrage, dépassements par côté et maillage des parties hors du brut ; STEP et STL placés et ajoutés au job, brut inchangé (brut « autour du modèle » figé en boîte), rejet sous le plan zéro (volume exact), enregistrement et réouverture, refus sans brut, plateau réel de l'utilisateur centré au ras du dessus. Scénarios `b-import-in-stock` et `b-import-without-stock` (`tests/gui_scenarios_b.py`) |
| `test_m1_memory.py` **[M1]** | 4 | **données de travail des opérations libérées** après le calcul (contour, poche, adaptative : rien de `operations.TRANSIENT_ATTRIBUTES` gardé sur le proxy), même G-code au recalcul, correctif posé une fois avec celui des zones interdites. Mesure pilotée : `d5-memory-ops` |
| `test_nuit4_n5.py` **[N5]** | 8 | **import DXF** : une étape d'annulation même quand le post-traitement de Draft ouvre sa transaction (module factice comme FreeCAD 1.1), Ctrl+Z retire tout, Ctrl+Y rend tout ; **brut rond** : bornes exactes d'un cylindre d'axe Z et d'axe X, dépassement autour de l'axe des coins d'une plaque 50 × 50 dans un Ø 60 (5,355 mm), bouts d'un barreau, aire rouge = aire exacte hors du disque à 5 %, centrage sur l'axe exact. Scénarios `n5-navigator-320`, `n5-focus-reactivate`, `n5-import-round-stock`, `n5-import-both-sides`, `n5-journey` (Nouveau projet → Dimensions du brut → import dans le brut → machine → 2 opérations → calcul → contrôle → export, pages réelles du panneau, FR / EN, 100 / 150 %), `n5-import-big-mesh` (`tests/gui_scenarios_n5.py`) |

**Dernier résultat (2026-10-21) : 86 tests, 0 échec, sur FreeCAD 1.1.4 portable (API
outils « assets », PySide6) et sur FreeCAD 1.0.2 (API « legacy », PySide2).** Le lanceur
de tests choisit la 1.1.4 si elle est installée ; `FREECAD_BIN` force une version.

## Scénarios utilisateur (`tests/gui_scenarios.py`)

```bat
set CAM2027_SCENARIO_FILES=C:\chemin\piece.stl;C:\chemin\assemblage.step
%USERPROFILE%\CAM2027\bin\CAM2027.exe Mod\CAM2027\tests\gui_scenarios.py
```

Les **vraies commandes** sont appelées comme par les boutons ; dialogues de fichier, saisies, boîtes
modales et éditeur d'opération sont remplis par un pilote. Relevé : exceptions, messages (tout message
en anglais est une erreur), étapes du panneau Projet, panneau Tâches vide, résultat attendu. Rapport
`tests/screenshots/gui_scenarios.txt` (finit par `OK` sans aucune ligne `PROBLEM`) et capture de chaque
dialogue dans `tests/screenshots/dialogs/`. 19 scénarios : commandes sans projet, STEP / STL (contour,
poche, adaptative, surfaçage), import sans projet, flux 2D SVG (imbrication, panneau, contour, poche,
V-carving, gravure, fond plat, export), relief PNG, boutons du panneau, simulateur, bibliothèque
d'outils (toutes les actions, export / import), éditeur (passe, outil, abandon), profil machine (axe A,
saisie invalide), brut rond et gravure enroulée, incrustation, même fichier importé deux fois puis brut
(le plantage signalé), et chaque fichier de l'utilisateur.

Dernier passage (2026-10-20) : **0 problème** dans la distribution (avec `bitTray3030+v7.stl` et un STEP
d'assemblage de l'utilisateur) et sur FreeCAD 1.0.2 ; l'export de l'assemblage est **bloqué à raison**
(le nez du porte-outil touche la pièce de 47 mm).

## Relevé visuel de l'interface refondue (`tests/gui_observe.py`)

```bat
set FREECAD_USER_HOME=%TEMP%\cam2027-observe
set CAM2027_OBS_SIZE=1280x800
freecad.exe -M src\Mod\CAM2027 src\Mod\CAM2027\tests\gui_observe.py
```

Logiciel autonome simulé, parcours réel par les commandes et les pages du panneau de tâche (projet, import,
brut, ajout d'opération, éditeur, état périmé, visibilité / inclusion, vérification, export, dessin,
machine, mode avancé, disposition par défaut, fermeture). Captures `tests/screenshots/after/*_<taille>_<thème>_x<échelle>.png`,
journal `observe_<suffixe>.txt` (finit par `OK`, aucune ligne `PROBLEM` : vue centrale au moins la moitié de la
fenêtre, boutons des espaces visibles, aucun défilement horizontal dans les panneaux). Dernier passage
(2026-10-25, 1.1.4) : 1280 × 800 et 1920 × 1080, thèmes sombre et clair, `QT_SCALE_FACTOR` 1,5 et 2 : OK.

Scénarios d'interface après la refonte (2026-10-25, 1.1.4, profil temporaire, `bitTray3030+v7.stl`) : passe
complète de 68 scénarios puis relances ciblées : tous propres sauf deux déjà en échec sur la base 7e178335
(vérifié sur la base) : `two-sided` (le rapport du contrôle matière n'est plus un message : lu désormais sur la
page Vérification) et `c1-pattern-default` (chaîne du motif « Stock & fixture » absente du catalogue, corrigée) ;
`user-0` est bloqué à l'export après le scénario `tool-library` qui réduit le dépassement de l'outil à 26,6 mm
(même blocage sur la base : porte-outil dans la matière à Z −27, à raison). Les seuils de fluidité (`c2-*`,
0,5 s) sont tenus en passe isolée ; l'empreinte des parcours n'est calculée que dans Vérifier et exporter et le
cache des statistiques de parcours est passé de 64 à 256 entrées.

## Vérification graphique

```bat
"C:\Program Files\FreeCAD 1.0\bin\FreeCAD.exe" -M src\Mod\CAM2027 src\Mod\CAM2027\tests\gui_smoke.py
```

Active l'atelier, déroule la chaîne par l'API, ouvre les panneaux, capture
`tests/screenshots/*.png` et `gui_smoke.txt` (doit finir par `OK`), puis quitte.
Dernier résultat (2026-10-20, sur 1.1.4 avec un profil de lanceur temporaire, `CAM2027_HOME`
défini) : atelier activé, profil « FAO seule » appliqué (thème sombre, 20 ateliers masqués),
10 commandes enregistrées, barre d'outils présente, interface en français, panneaux
bibliothèque (3 onglets, aperçu coté) et flux de travail rendus (4 étapes, liste des
opérations, duplication et déplacement d'une opération), éditeur d'opération ouvert
(6 onglets, passe axiale appliquée et relue sur l'objet, préréglage changé depuis l'onglet Outil : avance 600 dans le contrôleur), parcours visible dans la vue 3D,
G-code prévisualisé, projet sauvegardé, FreeCAD fermé sans erreur ; onglet « Entrée, sortie et
attaches » : 3 attaches ajoutées depuis l'éditeur. Même résultat sur 1.0.2 (PySide2, profil
temporaire : 19 ateliers masqués, thème sombre « FreeCAD Dark.qss »).

### Le brut d'abord (`tests/gui_scenarios_a.py`, flux A)

`a-stock-first` : « Nouveau projet » ouvre « Dimensions du brut » (6 blocs, pictogrammes, 9 points d'origine), OK
crée le job sans pièce, brut visible, navigateur Brut et repère → Pièce → Machine → Montage, « Ajouter une
opération » refusée sans pièce, STEP importé posé dans le brut, « Brut et montage » rouvert avec les mêmes valeurs
(appliqué sans changement : même brut), contour, recalcul, contrôle matière à la résolution choisie, export,
enregistrement et réouverture. `a-cancel` (Annuler : ancien ordre), `a-inches-bed` (pouces, zéro au lit,
décalage), `a-rotary` (rotatif sans centre de l'axe A : refusé), `a-reopen-old-N` (projets d'une version d'avant
donnés par `CAM2027_A_OLD` : rouverts et appliqués sans changement, même brut, même pièce, même G-code).
`CAM2027_A_SHOTS=<dossier>` : captures de la page et de la fenêtre. Les autres scénarios annulent la page (aide
`new_project`) et gardent l'ordre import puis brut.

### Pages du panneau de tâche (`tests/gui_scenarios_d4.py`, jour 5)

```bat
set CAM2027_SCENARIOS=d4-two-sided;d4-nest;d4-inlay;d4-rotary;d4-pattern;d4-relief;d4-drawing;d4-keep-out;d4-holes;d4-probe
set QT_SCALE_FACTOR=2
freecad.exe -M src\Mod\CAM2027 src\Mod\CAM2027\tests\gui_scenarios.py
```

Chaque page est ouverte dans le vrai panneau de tâche (crochet du pilote débranché) : panneau ramené à 360 px
(aucun champ hors de la zone visible, pas de défilement horizontal, capture `screenshots/d4/<page>_x<échelle>.png`),
tabulation (tous les champs avant Appliquer, puis Annuler), croix, Échap (rien d'appliqué), champ modifié puis
Échap (question posée), Entrée (appliqué, page fermée), enregistrement et réouverture (résultat conservé).
Résultat du 2026-10-27 sur 1.1.4 : 10 pages, 0 problème à 100, 125, 150 et 200 %.

## Démonstration guidée

```bat
scripts\cam2027.cmd src\Mod\CAM2027\tests\gui_demo.py
```

Dix étapes commentées (bibliothèque, projet, brut, surfaçage, poche et contour, chanfrein,
filetage, export, éditeur d'opération, flux 2D). Avec `CAM2027_DEMO_AUTO=1`, les boîtes ne
s'affichent pas, le journal est écrit dans `tests/screenshots/gui_demo.txt` (doit finir par
`OK`) et FreeCAD se ferme. Dernier passage automatique (2026-10-20, 1.1.4, profil temporaire) :
10 étapes, `OK`.

## Matrice de non-régression contre une référence (`tests/run_matrix_t1.py`) — [T1]

```bat
git worktree add %TEMP%\ref016 3aa90b08
<FreeCAD 1.1.4>\bin\python.exe src\Mod\CAM2027\tests\run_matrix_t1.py --freecad <FreeCAD 1.1.4>\bin\freecad.exe
    --cur src\Mod\CAM2027 --ref %TEMP%\ref016\src\Mod\CAM2027 --out <dossier>
    --parts "plate;dome;islands;slot;wall;tiny;C:\chemin\piece.stl"
<FreeCAD 1.1.4>\bin\python.exe src\Mod\CAM2027\tests\compare_matrix_t1.py <dossier>
```

Le Python de FreeCAD, pas celui du Microsoft Store (qui ne voit pas `%LOCALAPPDATA%\CAM2027`). 22 stratégies
(dont `contour2027` et `stockrough@bullnose` / `@ballend`, type d'outil imposé ; une torique 6 mm R1,5 est
ajoutée à la bibliothèque de démarrage pour `@bullnose`) × pièces synthétiques (plaque, dôme, poche à îlots,
rainure de 4 mm, paroi de 2 mm, cylindre Ø 2 plus petit que l'outil) et réelles. Chaque case : son propre
`freecad.exe` pour chaque version, **les deux en même temps** ; arrêt par PID au-delà du temps ou de 6 Go ;
reprise une fois d'un démarrage raté. `report.md` : issue, outil, commandes, G-code identique ou non (md5,
fichiers `.gcode` à côté), calcul + contrôle, volume enlevé, entaille, rapides dans la matière, écarts
(volume > 5 %, temps > 30 %, collision nouvelle).

## Matrice stratégies × pièces (`tests/run_strategy_matrix.py`)

**Hors service** : « Brut et montage » et « Ajouter une opération » sont des pages du panneau, plus des dialogues ;
le crochet `exec_dialog` du script n'est jamais appelé et chaque case s'arrête sur `no-job` (vérifié par T1 sur
`f322093b`). Utiliser `run_matrix_t1.py`.

```bat
python src\Mod\CAM2027\tests\run_strategy_matrix.py --files "plate;dome;C:\chemin\piece.stl" --timeout 400
```

Chaque case (15 stratégies × pièces) tourne dans **son propre CAM2027.exe**, avec une limite de temps : un
plantage ou une interface figée n'arrête pas les autres cases. Les vraies commandes sont appelées
(import, Brut et montage, « Ajouter une opération » sans sélection : outil compatible, géométrie
automatique), puis recalcul et contrôle matière / collisions. Une case est en défaut sur plantage,
dépassement de temps, exception, opération en échec, refus sans message, entaille de plus de 0,05 mm ou
collision (sauf le filetage seul, où « trou pas encore percé » est le défaut attendu). Rapport
`matrix.txt` / `matrix.json`.

`--jobs N` lance N cases à la fois (16 cœurs : `--jobs 5`, chaque ébauche 3D lançant elle-même ses processus
de calcul). Dernier passage (2026-10-21, `--jobs 5`, plaque, dôme, plateau, chauffage, casse-noix STL de 215 552
triangles) : 75 cases, **aucun plantage, dépassement ni entaille** ; restent les contacts porte-outil / queue
réels sur les pièces profondes ; sur le casse-noix (surface 3D), seules les finitions 3D calculent, les
autres stratégies sont refusées avec un message.

Défauts trouvés et corrigés (2026-10-20, plaque, dôme, `bitTray3030+v7.stl`, chauffage Vz330) :
ébauche 3D figée plus de 15 min (mode « modèle »), puis sans parcours sur le chauffage (projection
FreeCAD « Wire is not closed ») et G0 à travers 3 mm de matière (liaisons à la profondeur de coupe) ;
finition 3D : entaille de 1,45 mm (échantillonnage 0,5 mm) ; filetage M6 dans des trous de 4,1 à 9 mm
(entaille de 13 mm) ; adaptative : fond sous un surplomb usiné à travers le surplomb ; faux positifs du
contrôle : parois verticales sur la grille (25 mm « d'entaille » sur la poche du plateau), filet compté
comme entaille, dégagement vertical compté comme rapide dans la matière. Restent, à raison : porte-outil
et queue au contact sur le chauffage (pièce de 47 mm, sortie de 35 mm) et le plateau (alvéoles de 25 mm).

## Non couvert

- Interface : dialogues (brut, opération, export, machine) non exercés automatiquement ;
  vérifiés visuellement seulement via les captures.
- FreeCAD 26.3rc2 (candidate) non testée.
- Aucune validation sur machine.

## Benchmarks

Mesures du 2026-10-20 (FreeCADCmd 1.1.4, machine de l'utilisateur, un processus à la fois) : **calcul** = recalcul
de l'opération par FreeCAD / OpenCamLib, **contrôle** = contrôle matière et collisions de CAM2027 (carte de
hauteur à 0,5 mm). Avant / après les optimisations du 2026-10-20.

| Pièce | Opération | Commandes | Calcul avant | Calcul après | Contrôle avant | Contrôle après |
|---|---|---|---|---|---|---|
| plateau `bitTray3030+v7.stl` (1 553 faces) | finition 3D boule 6 mm, 0,1 mm | 173 000 | 13-20 s | 12 s | 96 s | 7,9 s |
| plateau | finition 3D, 0,05 mm (défaut) | 190 000 | - | 18,6 s | - | 8,1 s |
| plateau | adaptative, 135 fonds | 404 000 | 11-19 s | 11 s | 21 s | 12,3 s |
| plateau | ébauche 3D (mode modèle) | 240 000 | 78-97 s | 11,8 s (parallèle) | 12-16 s | 8,5 s |
| plateau | poche 3D, 135 fonds | 21 500 | 26-31 s | 31 s | 1,7 s | 1,1 s |
| plateau | Z constant boule 6 mm, 0,5 mm | 232 000 | 7,6 s | 5,6 s | 13,8 s | 15,2 s |
| chauffage Vz330 (STEP, 2 corps) | finition 3D boule 6 mm, 0,1 mm | 88 000 | 34 s | 38 s | 66 s | 6,4 s |
| chauffage | finition 3D, 0,05 mm (défaut) | 94 000 | - | 59,7 s | - | 6,0 s |
| casse-noix (STL 215 552 triangles, surface) | finition 3D, 0,05 mm (défaut) | 29 000 | - | 43,3 s | - | 28 s |
| chauffage | ébauche 3D (mode modèle) | 348 000 | 54-58 s | 19,7 s (parallèle) | 24 s | 17 s |
| chauffage | adaptative | 27 000 | 1,1 s | 6 s (recalcul complet) | 3,7 s | 2,3 s |

Contrôle = balayage par paquets : segments horizontaux d'une fraise plate regroupés par hauteur et remplis par
colonnes (un paquet par niveau de profondeur), pentes et autres profils par fenêtres communes ; pré-contrôles
queue / porte-outil / rapides sur l'état d'avant le paquet avec repli séquentiel. Le Z constant (boule, 232 000
segments inclinés très courts) est le seul cas un peu plus lent qu'avant.

Ce qui domine encore : OpenCamLib (finition 3D : une ligne de 0,14 s par passe ; l'échantillonnage à
0,1 mm, nécessaire contre les entailles en haut des parois, coûte cinq fois celui à 0,5 mm) et les
booléens de FreeCAD (poche 3D : enveloppe des fonds moins la pièce, 30 s sur le plateau ; la poche 2D
`PocketShape` met 14 s mais ne donne pas le même parcours). Essais non retenus : `simplify3dLine` en
numpy (7 fois plus lent que l'original de FreeCAD sur des lignes courtes), poche 2D à la place de la
poche 3D.

Corpus prévu (jalon F) : poche aluminium avec îlots, contour avec attaches, incrustation en V, relief 3D,
pièce indexée, parcours rotatif, cas XYZA ; mesures de temps/mémoire à précision géométrique constante.

### Intégration des flux de nuit du 2026-10-22 (avant `6c80b77` / après `f33be8e`)

FreeCADCmd 1.1.4, un processus à la fois, fraise plate ou boule de 6 mm, brut boîte +2 mm en XY et +1 mm au-dessus,
réglages par défaut de l'interface (`default_params`). Aucun ralentissement (écarts ±3 %, mêmes commandes au bruit
près de l'adaptative, même volume enlevé).

| Pièce | Opération | Commandes | Calcul avant / après | Contrôle avant / après | Entaille |
|---|---|---|---|---|---|
| plateau | finition 3D | 190 027 | 18,6 / 18,7 s | 6,2 / 6,5 s | 0 |
| plateau | adaptative (fonds) | 270 146 / 270 173 | 8,1 / 8,0 s | 6,1 / 6,2 s | 0 |
| plateau | ébauche 3D | 293 868 | 12,7 / 12,6 s | 6,6 / 6,4 s | 0 |
| plateau | poche (fonds) | 21 545 | 5,8 / 6,0 s | 0,9 / 0,9 s | 0 |
| plateau | Z constant | 232 212 | 5,8 / 5,7 s | 12,7 / 12,9 s | 0 |
| chauffage (2 corps) | finition 3D | 145 378 | 85,9 / 85,8 s | 9,1 / 9,4 s | **41,1 mm (avant et après, non analysé)** |
| chauffage | ébauche 3D | 347 112 / 346 911 | 20,0 / 19,8 s | 16,5 / 17,0 s | 0 |
| chauffage | adaptative (fonds) | 27 680 / 27 602 | 8,5 / 8,5 s | 3,1 / 3,1 s | 0 |

Suite complète après intégration : 150 tests sur 1.1.4 et 1.0.2 (2 ignorés sur 1.0), 34 scénarios d'interface sans
problème, smoke 1.0, matrice 15 stratégies × 6 pièces (90 cas) : 6 cas signalés, tous des collisions de longueur
de coupe ou de porte-outil (chauffage de 45 mm de haut, finitions du plateau et de l'ER16 avec la fraise par
défaut), aucune entaille, plantage ni dépassement de temps.

### Intégration de la chasse aux bugs du 2026-10-22 (avant `dcb2373` / après `8a7d603`)

Mêmes réglages que la section précédente, FreeCADCmd 1.1.4, un processus à la fois, avant et après alternés
(trois cas répétés deux fois dans l'ordre inverse : écarts de moins de 5 % entre répétitions). Les temps absolus
dépendent de la charge de la machine : comparer avant / après d'une même ligne.

| Pièce | Opération | Commandes avant / après | Calcul avant / après | Contrôle avant / après | Entaille avant / après |
|---|---|---|---|---|---|
| plateau | finition 3D | 190 027 / 190 027 | 45,6 / 19,2 s | 12,9 / 11,3 s | 0 / 0 |
| plateau | adaptative (fonds) | ~270 000 (adaptative non déterministe) | 16,7 / 7,4 s | 11,7 / 10,7 s | 0 / 0 |
| plateau | ébauche 3D | 293 868 / 293 868 | 25,5 / 25,3 s | 13,0 / 10,3 s | 0 / 0 |
| plateau | poche (fonds) | 21 545 / 21 561 | 8,0 / 7,9 s | 1,7 / 1,2 s | 0 / 0 |
| plateau | Z constant | 232 212 / 232 212 | 9,8 / 7,3 s | 22,3 / 10,6 s | 0 / 0 |
| chauffage (2 corps) | finition 3D | 145 378 / 94 333 | 245,6 / 171,0 s | 18,5 / 9,4 s | **41,1 / 0 mm** |
| chauffage | ébauche 3D | 345 133 / 345 133 | 29,6 / 30,0 s | 27,0 / 11,8 s | 0 / 0 |
| chauffage | adaptative (fonds) | 27 499 / 26 611 | 10,4 / 10,9 s | 5,1 / 2,5 s | 0 / 0 |

Finition 3D du chauffage : l'ancien parcours passait sous le couvercle du second corps (entaille réelle, corrigée par
`e68734f`) ; le volume enlevé (1 686 -> 971 cm³) et le nombre de commandes baissent d'autant. Suite complète après
intégration : 213 tests sur 1.1.4 et 1.0.2 (2 ignorés sur 1.0), 48 scénarios sans problème, smoke 1.0, matrice
90 cas : 6 collisions de longueur de coupe / porte-outil (les mêmes qu'avant), aucune entaille, plantage ni
dépassement de temps ; aucun processus au-delà de 8 Go.

### Intégration des finitions du 2026-10-23 (avant `25562b8` / après `ddec025c`, FreeCAD 1.1.4 seulement)

Benchmarks (même tableau que ci-dessus, avant / après alternés) : aucun écart au-delà du bruit (calcul et contrôle à
±10 %), mêmes commandes au bruit de l'adaptative près, mêmes volumes, entaille 0 partout (plateau : finition 3D
11,5 / 10,5 s, adaptative 3,6 / 3,6 s, ébauche 3D 14,5 / 14,7 s, poche 6,6 / 6,6 s, Z constant 5,4 / 5,2 s ;
chauffage : finition 3D 66,2 / 66,9 s, ébauche 3D 21,3 / 21,1 s, adaptative 8,8 / 8,8 s).

Suite complète : 261 tests OK (2 échecs attendus) ; matrice 90 cas : les 6 mêmes collisions de longueur de coupe /
porte-outil, aucune entaille ; aucun processus au-delà de 8 Go. Scénarios (63) : **47 signalements, tous connus**
— sondes d'interface figée de C2 (46) : rafraîchissement du panneau Projet qui relit chaque parcours (`path_stats`,
0,4–0,6 s par parcours) en fin de longue session (1 seul signalement quand les scénarios C2 tournent seuls : premier
chargement d'un module, 1,3 s) ; `c3-memory-cycles` : mémoire +59 à +98 Mo par cycle (montée connue, non résolue).

### Fluidité après le recto-verso (2026-11-04, FreeCAD 1.1.4, profil temporaire, sonde C2 sur toute la passe)

Passe complète des scénarios, avant (`69887692`, base 0.2.0 + chronométrage des bascules de face) / après
(`143c69ff`), même machine (d'autres calculs tournaient en parallèle, la suite console pendant la passe « après ») :
**79 → 57 signalements** sur les 120 mêmes scénarios (62 avec le nouveau `rv-big-mesh`, qui n'existait pas avant) ;
référence du 2026-10-30 : 81. `rv-bittray` 43 → 29 (empreinte des parcours relue 6 fois, 4,9 à 7,8 s chacune → une
lecture, 4,8 s ; aperçu de l'export 15,3 s → supprimé ; rafraîchissements du panneau Projet qui recopiaient chaque
parcours) ; `b3-reopen` 6 → 2, `d5-memory-ops` 1 → 2 (bruit), `t2-keyboard`, `s1-rest-area`, `b3-long-session`,
`n5-import-big-mesh` 1 → 0.

Face B d'un gros maillage (`rv-big-mesh`, casse-noix de 215 552 triangles, scénario seul) : première bascule vers la
face B **26,8 s → 0,02 s** ; import « Créer les deux faces » 61,5 s → 23,7 s, plus longue pause hors conversion du
maillage (pause C++ connue, 13 à 20 s) 33,95 s → 2,2 s.

Restent (non résolus) : retour sur la face A d'un projet `rv-bittray` rouvert, 11,9 s (première lecture de
l'ébauche de 370 000 commandes après réouverture, 16,5 s avant) ; dans la passe complète, l'ébauche adaptative de
la face A est recalculée pendant le contrôle matière (pas quand le scénario tourne seul, cause non trouvée) ;
pauses dans FreeCAD (estimation du temps de cycle, postprocesseur GRBL) et dans l'estimation des temps de la fiche.
Suite console : 509 tests OK (2 échecs attendus).

### Passe M1 — mémoire par opération (2026-11-04, FreeCAD 1.1.4 seulement)

`d5-memory-ops` seul, session neuve, 100 opérations (5 cycles de 20), 3 mesures avant / après alternées (avant :
`release_transients` neutralisé) : premier cycle +95 / +84 / +89 → +55 / +52 / +50 Mo ; moyenne des cycles 2 à 5
0,88 / 0,90 / 0,80 → 0,69 / 0,74 / 0,66 Mo par opération ; total sur 100 opérations 158 → 108 Mo en moyenne. Le
critère de 0,2 Mo n'est pas tenu en session neuve : le tas Windows se fragmente encore pendant les premiers cycles,
puis ~0,3 Mo par opération en régime établi (cycles 6 à 10), voir CHANGELOG [M1]. Dans la passe complète (tas déjà
établi), `d5-memory-ops` 0,00 et 0,02 Mo par opération. `run_all.py` : 508 tests OK (2 échecs attendus). Passe
complète finale des scénarios : `c3-memory-cycles` [60, 2] Mo, `d5-memory-ops` et `n5-journey` sans signalement ; 71 signalements,
tous des sondes d'interface figée de C2 (dont 44 dans `rv-bittray`), aucun dans `release_transients`.
