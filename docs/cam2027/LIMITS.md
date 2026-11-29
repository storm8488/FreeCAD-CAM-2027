# CAM2027 — Limites connues (version 0.1.0)

Statuts utilisés : **implémenté** / **testé automatiquement** / **vérifié visuellement** /
**validé sur machine**. Rien n'est validé sur machine à ce jour.

## Base et exécution

- L'atelier tourne sur les distributions officielles FreeCAD **1.0.2** et **1.1.4**
  (tests console et vérification graphique passés sur les deux). 26.3rc2 non testée.
- Génération suivante (build hebdomadaire 2026.10.21, « 27.1.0 ») : **préparée, pas une cible**
  (`cam2027/compat26.py`). Restent sur ce build : attaches au nombre demandé + 1 sur un contour simple (FreeCAD
  compte les arêtes porteuses, pas les attaches) ; ébauche 3D (adaptative de FreeCAD, avec ou sans le patch
  CAM2027) qui entame de 0,12 mm un relief laissé à 0,5 mm ; parcours de poche différent de l'essai livré 02 ;
  optimisations non portées (code amont réécrit) : poche 2D / 3D et adaptative en parallèle, réunion des fonds,
  Z constant en parallèle : FreeCAD calcule seul, plus lentement.
- Pas de compilation du fork (ni MSVC, ni CMake, ni LibPack). Aucun exécutable « CAM2027 »
  compilé : le lanceur démarre le FreeCAD installé avec l'atelier.
- Les postprocesseurs, le simulateur et toutes les stratégies sont ceux de FreeCAD CAM.

## Bibliothèque d'outils

- Les 20 types stockent la géométrie Fusion complète, mais seuls endmill, ballend,
  bullnose, chamfer/V-bit/engrave, drill, dovetail, threadmill (et radius/taperedball
  sur 1.1) ont une forme FreeCAD exacte. Taper, facemill, lollipop, slot, barrel, lens,
  ogive, taperbarrel, form sont **approximés** (fraise cylindrique ou sphérique, signalé
  dans `warnings`) : aucune stratégie FreeCAD n'exploite ces profils.
- L'aperçu coté est **2D** (profil de révolution, cotes D / Lc / L / sortie). L'aperçu 3D
  (bouton « Afficher en 3D ») n'est pas coté.
- Import Fusion : **validé sur un export réel** (Fusion 2.16, `tools.json` version 37,
  11 outils : fraises deux tailles, à surfacer, à chanfreiner/graver, conique torique)
  — fixture `tests/fixtures/fusion-library-lunyee.tools`, aucun champ inconnu, aucun
  outil ignoré. Non vérifié sur export réel : porte-outils et queues par segments
  (absents de cet export), sphérique/torique/tonneau/lentille/ogive/queue d'aronde/
  lollipop/rainurer/rayonner/tarauder/forets, unités pouces, autres versions de Fusion.
  Les `expressions` Fusion (formules liant les champs) ne sont pas importées.
  Réimport : un outil de même nom, type et géométrie qu'un outil de la bibliothèque est ignoré (listé) ; un numéro
  déjà pris est renuméroté après le plus grand. Bibliothèque en pouces : les valeurs des préréglages (avances,
  Vc) ne sont pas converties (non vérifié sur un export réel en pouces).
- Expressions entre paramètres : seulement les deux relations `n = 1000·Vc/(π·D)` et
  `Vf = n·z·fz` avec grandeur pilote déclarée. Pas de moteur d'expressions général,
  pas de détection de cycles (jalon C).
- Pas de matières/assemblages de matières au sens Fusion (préréglages étiquetés par
  matière et usage uniquement).

## Projet, brut, montage

- Brut : boîte à marges, boîte, cylindre. Pas de brut depuis un solide ni depuis le
  « brut restant » d'une opération précédente.
- Montage : repère G54–G59 + brides **visuelles** (boîtes). Les brides ne sont **pas**
  prises en compte par une détection de collision (il n'y en a pas).
- Un seul job par projet, un seul repère actif par job dans l'interface.
- **Le brut d'abord** (A) : « Dimensions du brut » crée le job sans pièce (brut boîte, cylindre ou barre du 4e axe
  posé autour de l'origine). La pièce importée ensuite est posée simplement : centrée en XY dans le brut, dessus au
  dessus du brut (barre : centrée sur l'axe), sans choix d'orientation ni de profondeur. Une deuxième pièce n'est
  pas ajoutée au job (seule la première importation est posée). Type « double face » : enregistré, la face B se
  règle ensuite par « Usinage recto-verso » (rappel dans le navigateur). Changer le brut d'un job qui a déjà sa
  pièce ne la déplace pas.
- **Recto-verso** (S3) : la face B est un second job ; le lien « Job » du projet désigne la face affichée.
  Retournement de 180° autour d'une droite parallèle à X ou à Y passant par le **centre du brut** (le brut doit
  être une boîte) : le brut garde ses cotes, le repère G54 se règle au même coin du brut. La copie retournée de la
  pièce est figée (`twosided.resync` après une modification de la pièce). Contrôle enchaîné : une colonne de la
  carte de hauteur ne connaît que son dessus ; après retournement, la matière laissée par la face A est
  `[zmin + zmax − hA, zmax]`, mais si la face B descend sous ce fond (débouche dans une poche de la face A),
  ce vide n'est pas vu (rapides et volume comptés comme dans la matière) — signalé ici, pas détecté.
  Les brides sont communes aux deux faces. Goujons : trous par plongées avec débourrage (opération « Custom »,
  pas de G81 sous GRBL), outil de même diamètre que le goujon ; jeu non géré.

- **Zones interdites** (S3) : boîtes rectangulaires vues de dessus seulement. La correction est faite à la fin
  du calcul de chaque opération FreeCAD (`ObjectOp.execute` complété) : les habillages (attaches, rampes, entrées
  et sorties) recalculés ensuite gardent leurs propres rapides tels quels (le contrôle de collision les voit). Le
  rapide relevé passe au-dessus de la zone (Z du dessus + marge) avec l'outil seul en compte vu de dessus : un
  porte-outil plus large que la fraise qui redescend contre le bord d'une zone n'est vu que par le contrôle de
  collision. Le premier déplacement de chaque opération passe au-dessus de toutes les zones (sa position de départ
  dépend de l'opération précédente). Les brides sont évitées seulement si l'option est cochée.

## Opérations

- **[N1]** Contour (moteur FreeCAD) et contour CAM2027 sans sélection sur une pièce de plusieurs corps : contour de
  la **silhouette réunie** de tous les corps, de la profondeur de départ à la profondeur finale ; la marche entre un
  corps posé sur un autre (plaque sur un socle plus large) n'est pas contournée (pour l'usiner : sélectionner les
  faces ou arêtes du corps du dessus, profondeur finale au dessus du corps du dessous).
- **[N1]** Recouvrement de la finition des plats : limite de 600 passes estimée sur la demi-largeur du **brut** (pas des
  zones planes, inconnues avant la création) ; un petit plat dans un grand brut peut être refusé à un recouvrement très
  fin qu'il supporterait. Résolution de l'ébauche sur brut : limite estimée sur la surface du brut et le rayon de l'outil.
- Stratégies exposées : contour, poche, adaptative 2D, perçage, surfaçage, gravure,
  V-carving, alésage hélicoïdal, rainure, fraisage de filets, chanfreinage, poche 2D,
  **finition 3D de surface et en Z constant** (OpenCamLib, 3 axes : balayage rotatif non exposé ;
  échantillonnage par défaut 0,05 mm : à 0,5 mm les segments entre échantillons coupaient le haut des
  parois (0,25 mm d'entaille réelle sur la plaque de test), à 0,1 mm encore 0,07 mm sur le casse-noix ;
  **ébauche 3D** = adaptative niveau par niveau ; pièce entière sur FreeCAD 1.1 : mode « modèle » (pièce
  et brut tranchés à chaque niveau, calcul arrêtable ; quand la réunion des projections d'une tranche
  échoue dans FreeCAD, « Wire is not closed », la réunion face par face est gardée) ; sur 1.0.2 : autour
  des faces en relief, refusée au-delà de 200 faces (calcul de plusieurs minutes), avec des marches
  entre niveaux ; sur un relief depuis une image, seule la surface du dessus sert de base),
  pas de reprise, pas de 4e axe, pas d'attaches/dogbones/rampes
  inline (les habillages FreeCAD restent utilisables dans l'atelier CAM standard sur le
  même document).
- **[S4] Finition à crête constante** (`scallop`) : fraise boule ou torique seulement (crête non définie
  pour une fraise plate) ; crête calculée à plat (`2 sqrt(h (2R - h))`) et pas mesuré le long de la surface
  décrite par le centre de l'outil : prudent sur les formes convexes, **plus grand que demandé dans les
  creux concaves de rayon proche de celui de la boule** (le pas au contact y est plus grand que celui du
  centre) ; grille de calcul au plus pas / 4 (au-delà de 4 millions de points, la grille de distance grossit jusqu'à
  pas / 4 **[B4]** ; les points des passes restent à l'intervalle demandé) ; au-delà de 2,5 millions de points de parcours, refus (plateau 220 × 220 mm à 0,02 mm : 4,3 millions, 8,6 Go) **[B4]** ; parois de plus de 75° non contrôlées hors du mode pentu / peu incliné (avertissement) ;
  coins concaves hors de portée de la boule non repris (pas de « pencil ») ; passes à Z constant du mode
  pentu recalculées point par point (Z exact de la surface à ± 0,01 mm près, pas strictement constant) ;
  liaisons longues par la hauteur de sécurité (pas de liaisons lissées comme Fusion) ; sens des passes non
  réglable (avalant / opposition) ; pas de reprise depuis une ébauche ; limite = boîte de la pièce ou du
  brut (pas de silhouette ni de sélection). Angle limite par défaut 45° (Fusion : défaut non documenté,
  30-45° conseillés). Le calcul utilise `scipy` (distance géodésique) et `contourpy` (courbes de niveau),
  livrés avec FreeCAD 1.0.2 et 1.1.4.
- **[S4] Projection sur la pièce** : gravure, contour, V-carving, poche 2D, rainure et chanfrein ; la
  profondeur est mesurée **verticalement** sous la surface au droit de l'axe de l'outil (pas normalement à
  la surface) : sur une pente, un V-bit élargit la gravure côté montée (`d / (1 - pente)` pour 90°) et la
  creuse plus que demandé quand la pente dépasse celle du cône (au-delà de 45° pour un V-bit 90°, non
  signalé) ; la forme du contour n'est pas recalculée sur la surface (décalage d'outil fait à plat, en XY) ;
  aucun contrôle des collisions de la queue avec la pièce autour ; un point hors de la pièce est relevé au
  niveau du haut de la pièce ; arcs découpés en segments. L'opération de base reste à plat dans le document
  (l'éditeur la modifie, la projection suit au recalcul). Le contrôle matière compte la gravure comme une
  entaille (elle est voulue sous la surface de la pièce).
- Ébauche 3D (mode « modèle ») et adaptatives à plusieurs régions : calculées dans des processus Python de
  FreeCAD (`bin/python.exe`, au plus 12 ; `CAM2027_PARALLEL_LEVELS=0` / `CAM2027_PARALLEL_ADAPTIVE=0` pour les
  garder dans FreeCAD). L'adaptative de FreeCAD n'est **pas déterministe** : deux calculs identiques ne
  donnent pas exactement les mêmes points (vérifié dans un même processus), le contrôle matière donne les
  mêmes résultats. Pendant le calcul, la vue 3D n'affiche plus la progression des trajets en direct.
- Poche 3D sur des faces traitées collectivement (fonds d'alvéoles choisis automatiquement) : découpe de
  l'enveloppe, intersections et niveaux calculés dans des processus Python de FreeCAD (`parallel_pocket`,
  `CAM2027_PARALLEL_POCKET=0` pour les garder dans FreeCAD ; installé seulement sur le code FreeCAD attendu,
  1.0.2 et 1.1.4). La poche de FreeCAD n'est **pas exactement reproductible** non plus sur une grosse pièce :
  sur le plateau à 135 alvéoles, le calcul en série donne d'une fois à l'autre 21 561 ou 21 545 commandes
  (739,8 ou 739,3 cm³ enlevés au contrôle, liaisons à la profondeur de coupe), sans entaille ; le calcul en
  processus retombe sur ces mêmes parcours. « Arrêter le calcul » n'arrête pas la poche (FreeCAD ne le
  prévoit pas pour elle) ; l'interface reste rafraîchie.
- **[N2]** Adaptative et ébauche 3D : ordre des passes au plus proche voisin (`project/rough_order.py`,
  `CAM2027_ROUGH_ORDER=0` pour l'ordre de FreeCAD) ; une passe n'est jamais avancée devant une passe dont le disque
  de la fraise la touche (grille de 1 mm, marge 0,5 mm), ni devant une passe où la queue ou le porte-outil de
  l'assemblage descendrait dans sa matière (assemblage inconnu : partie de rayon 25 mm supposée dès la fin de la
  longueur de coupe). Les descentes verticales en avance de plongée se font en rapide jusqu'à 1 mm au-dessus de la
  matière d'une carte de 0,25 mm (brut = boîte du brut, opérations précédentes ignorées, fraise simulée plus petite
  d'une demi-cellule, coupes inclinées ignorées : la matière est toujours surestimée). Un transit à la hauteur de
  dégagement entre deux passes descend à 1 mm au-dessus de la matière du couloir seulement si toutes les colonnes
  sous la fraise le long du couloir ont déjà été usinées par elle (à 0,25 mm près au bord du disque) ; sinon il
  reste à la hauteur de dégagement (une bride peut se trouver hors des zones usinées) ; les hélices restent
  en avance de plongée (FreeCAD n'a pas d'avance de rampe). Installé seulement sur le `GenerateGCode` attendu
  (FreeCAD 1.1.4). Régions des niveaux de l'ébauche 3D gardées pour la session (`CAM2027_LEVELS_CACHE=0` pour
  les recalculer à chaque fois).
- Adaptative et ébauche 3D : entrée en hélice seulement (pas de rampe ni de plongée) ; l'hélice démarre à
  0,95 x le diamètre et se réduit région par région jusqu'à 10 % du diamètre ; une région plus étroite que la
  fraise reste pleine (trou de 4 mm pour une fraise de 6). Fraise à coupe au centre conseillée.
- Ébauche 3D (mode « modèle ») : une face que FreeCAD ne sait pas projeter sur XY a une ombre approchée à
  0,01 mm (triangulation) ; une poche aux fils incohérents (découpe d'OpenCascade sur une pièce aux nombreuses
  petites faces) est réduite à son plus petit contour : de la matière peut rester pour la finition.
- Adaptative et ébauche 3D : liaisons « en zone dégagée » remontées d'une passe (`LiftDistance` = passe ;
  0 dans FreeCAD, l'adaptative en faisait parfois une à travers la matière). Le Z constant (OpenCamLib) ne
  s'arrête pas en cours de calcul : sur une grande pièce l'interface reste occupée (39 s sur le chauffage
  de test à 0,5 mm d'échantillonnage).
- Sans sélection, poche et adaptative usinent les fonds de poche : faces planes horizontales entre le dessous
  et le dessus **sans matière au-dessus** (un fond sous un surplomb est écarté : FreeCAD l'extruderait à
  travers le surplomb). Un fond partiellement couvert est écarté en entier : le sélectionner à la main.
- La poche FreeCAD (décalage/zigzag) **n'est pas** adaptative ; « adaptative » est
  l'opération Adaptive de FreeCAD (engagement contrôlé 2D, monothread).
- Poches à plusieurs profondeurs (fonds trouvés ou sélectionnés) : une opération par hauteur de fond (poche,
  poche 2D, adaptative). Le contour extérieur seul (trous débouchants ouverts) n'est pris que sans sélection,
  pour la poche 2D et l'adaptative. Ébauche 3D : pas de passe à la hauteur des plats ;
  un fond à moins de la surépaisseur sous un niveau garde jusqu'à un pas de matière.
- Surfaçage : faces planes (la pièce entière sélectionnée vaut sans sélection : faces du dessus, sinon dessus du
  brut) ; avec `ClearEdges` (activé par le dialogue) le centre de
  l'outil dépasse juste les bords de la face (la fraise déborde d'un rayon + 0,1 mm).
- Fraisage de filets (`Path.Op.ThreadMilling`) : un nom de filet (`ThreadName`) est résolu
  en diamètres/pas depuis les tables CSV de FreeCAD (`Mod/CAM/Data/Threads`) comme le fait
  le panneau FreeCAD ; le pas demandé doit rester dans la plage `pitch_min`..`pitch` de
  l'outil, sinon refus. **Approximations** : le nombre de dents de l'outil (`thread_teeth`)
  n'est pas exploité par le générateur FreeCAD (l'hélice parcourt toute la longueur du
  filet) ; la crête de l'outil est prise à 0 ; le col du ToolBit est forcé à
  min(queue, 0,8 × D) pour que l'esquisse FreeCAD se résolve ; sur 1.0.2 l'esquisse du
  ToolBit à fileter signale une arête nulle (crête 0) : forme 3D de l'outil dégradée,
  parcours inchangé (il n'utilise que les propriétés Diameter/Crest) ; le trou doit être
  pré-percé (aucune opération de dégagement liée ; le contrôle matière le dit : « filetage dans un trou pas
  encore percé »). Sans sélection, seuls les trous percés pour un même filet sont gardés (diamètre mineur de
  la table à 0,15 mm près) : le filet demandé s'il en a, sinon celui qui en a le plus parmi ceux que l'outil
  peut fraiser (les autres trous sont listés). Testé automatiquement : filet intérieur
  métrique 6H ; filets extérieurs et impériaux **non vérifiés**.
- Chanfreinage (`Path.Op.Deburr`) : arêtes sélectionnées (ou contour d'une face plane) avec
  une fraise à chanfreiner ou un V-bit ; la profondeur découle de l'angle de l'outil
  (largeur / tan(angle/2) + surprofondeur). Pas de contrôle de collision avec les parois
  voisines, pas de chanfrein « 2D » à largeur constante avec une fraise cylindrique.
- « Ajouter une opération » = nom, stratégie, assemblage, préréglage, géométrie
  sélectionnée, puis l'**éditeur d'opération** à onglets (Outil / Géométrie / Hauteurs et
  profondeurs / Passes / Stratégie / Filetage), non modal, généré depuis
  `project/paramspec.py` et les propriétés de l'objet FreeCAD ; il sert aussi à modifier une
  opération existante (double-clic dans le navigateur, espace Usiner). Annuler à la création supprime
  l'opération. Onglet Outil : changer de préréglage met à jour le ToolController, changer de
  coupant le remplace (ToolBit + ToolController) en conservant les réglages de stratégie ;
  rien ne change tant que l'utilisateur ne l'a pas demandé. Les propriétés non listées dans
  `STRATEGIES[...]["params"]` restent accessibles dans l'éditeur de propriétés FreeCAD.
  L'éditeur est exercé par `gui_smoke` (onglets, application d'une passe axiale) ; la
  sélection 3D dans l'onglet Géométrie n'est vérifiée que visuellement.
- Les paramètres non pris en charge par une stratégie sont listés (`ignored_params`) et
  affichés dans le navigateur (espace Usiner).
- Habillages : attaches (contours fermés seulement), rampe d'entrée et dogbones. L'habillage
  **remplace** l'opération dans le groupe « Operations » du job (sinon FreeCAD exporterait
  le parcours deux fois) ; l'opération de base reste dans le document et le registre reste
  indexé par son nom. Positions des attaches réparties automatiquement (nombre, largeur,
  hauteur, angle, rayon réglables ; déplacement individuel = panneau FreeCAD « Holding
  Tags » dans l'atelier CAM standard). Dogbones : angles détectés sur le parcours calculé
  (styles dogbone / T-bone, longueur adaptative, fixe ou personnalisée). Entrées/sorties en arc
  (`project/leads.py`, habillage `LeadInOut`) : contours et rainures seulement (pas la poche en zigzag :
  FreeCAD poserait un arc à chaque segment, dans les parois) ; sur 1.0, arc horizontal d'un quart de tour
  seulement (angle de balayage ignoré et signalé, arc vertical refusé) et pas de déplacement du point de départ
  (un arc qui toucherait la pièce est refusé, avec la position) ; contrôle des collisions fait à l'ajout et à la
  modification de l'habillage, pas quand l'opération de base change ensuite (le contrôle matière le voit) ;
  arc vertical d'une rainure : prolonge la rainure du rayon à chaque bout (comme Fusion). Pas de rampe sur
  perçage/hélice/filetage. Dupliquer une opération ne copie
  pas ses habillages.

- Dessin 2D dans un panneau : le dessin doit être plan ; il est posé à Z 0 (dessus du
  panneau), le panneau est une boîte englobant le dessin + marge (pas de forme de panneau
  quelconque). Les faces générées (`<vecteur>_Face`) servent à la poche 2D et au V-carving ;
  les contours et gravures se font sur les arêtes du vecteur. Contours ouverts : gravure seulement.
  Un projet a soit une pièce 3D, soit un dessin 2D dans un panneau (un seul job).

- Valeurs refusées à l'ajout et dans l'éditeur (nuit 3, T3) : passe axiale nulle ou négative, plus de
  2 000 passes de profondeur, recouvrement 0 % (adaptative, hélice), intervalle d'échantillonnage 0 (surface 3D,
  Z constant), échantillonnage des finitions 3D estimé au-delà de 25 millions de points (marge de contour comprise). Les autres valeurs extrêmes passent à
  FreeCAD : surépaisseur énorme ou poche trop étroite = « aucun parcours valide » (raison brute dans le rapport
  seulement : « invalid extra count », « list index out of range »…) ; ébauche sur brut à résolution 0 ou
  0,01 mm = calcul de plusieurs minutes (arrêtable) ; gravure sans profondeur finale saisie = départ moins une
  passe (comportement FreeCAD) ; la poche dans un dessin sur plusieurs fonds change de point de départ à chaque
  recalcul (G-code différent, même travail).

## Export et contrôles

- Contrôles statiques : unités (G21), codes autorisés (liste GRBL 1.1 uniquement ; autres
  contrôleurs « non vérifiable »), mots A/B/C vs axe rotatif déclaré, enveloppe XYZ vs
  courses, avance max, plage broche, Z sous le brut, présence d'un repère. Toute donnée
  machine inconnue produit « non vérifiable », jamais un « OK ».
- Simulation = le simulateur CAM de FreeCAD (commande « Simuler », `CAM_SimulatorGL`, repli
  `CAM_Simulator`) : CAM2027 choisit le job, décoche les opérations qui utilisent A (le simulateur
  ignore A : indexées hors A0, enroulées) en le signalant, puis lance la lecture ; sa fenêtre (lecture,
  pause, pas à pas, vitesse) et son panneau sont ceux de FreeCAD. Vérifié par le test graphique
  (fenêtre ouverte et capturée), pas le contenu de son rendu.
- Collisions (même commande) : à chaque mouvement, avant d'enlever sa matière, la queue (de la longueur
  de coupe à la sortie) et chaque tronçon du porte-outil sont comparés à la matière restante (brut +
  pièce) dans leur rayon ; l'assemblage entier est comparé aux brides (boîtes englobantes), rapides
  compris, exactement (plus courte distance de chaque mouvement à la bride, pas d'échantillonnage). Première
  collision de chaque type par opération, avec son n° de commande et la position de la pointe (pour une bride :
  là où la pénétration est la plus grande dans ce mouvement). Tronçons coniques pris à leur rayon maximal (prudent). Sans bride déclarée, sans
  porte-outil dans l'assemblage ou avec des opérations non simulées (axe A), le contrôle concerné est
  « non contrôlé », jamais « OK ». À l'export : collisions du dernier contrôle = erreurs bloquantes
  tant que les parcours sont identiques ; contrôle absent ou périmé = « non vérifiable ».
- Contrôle matière (Simuler > Contrôle matière et collisions) : carte de hauteur 3 axes à 0,5 mm ; une colonne ne
  voit que le dessus : parois verticales, contre-dépouilles et collisions porte-outil / brides ne sont
  pas contrôlées (dit dans le rapport). Fraises autres que plate / boule / torique / conique simulées
  comme plates (signalé). Brut rond (4e axe) : carte de rayon **[C4]**, voir « 4e axe ». Une entaille est un écart de plus de 0,02 mm sous
  le dessus de la pièce au centre d'une colonne, ou à 0,05 mm de lui (colonne pile sur une paroi
  verticale) ; les trous filetés sont comptés creusés jusqu'au diamètre majeur du filet. Dogbones : la zone balayée
  par la fraise le long de chaque os (aller-retour du coin à la pointe, fraise + une maille) est exclue des
  entailles, son dépassement voulu (r·(1 - 1/√2) dans un angle droit) est donné à part ; une vraie entaille dans
  cette zone, d'une autre opération, n'y est pas vue non plus. Un rapide compte
  dans la matière au-delà de 0,01 mm ; le dégagement vertical vers le haut n'est jamais compté.
  Chaque colonne signalée (toutes) est vérifiée en 3D sur la pièce triangulée : l'entaille
  retenue est la distance du point coupé à la surface (sous un surplomb, que le corps de la fraise traverse : celle du
  milieu de la première traversée de la pièce au-dessus), pas la hauteur de paroi
  qu'une fraise tangente fait perdre à la colonne ; une colonne sur le bord de la silhouette (pièce absente
  à 0,05 mm) n'est pas contrôlée.
  Balayage : fraise plate et boule exactes sur les pentes (disque et sphère balayés le long du segment 3D) ;
  conique (V-bit) au minimum exact de la plage couverte, sur tout le segment ; torique au plus bas de la plage
  couverte (section dorée) sur des morceaux de 0,5 mm / 0,05 mm de dénivelé ; queue et porte-outil : dessous du cylindre balayé (exact sur les rampes). Pièce triangulée à 0,01 mm.
  Segments traités par paquets vectorisés (pré-contrôles de la queue, du porte-outil et des rapides sur
  l'état d'avant le paquet, repli séquentiel quand ils signalent quelque chose : même résultat qu'un à un).
  Ordre de grandeur : 20 à 45 000 commandes par seconde (jour 3). Pendant le calcul, l'interface garde la main ;
  un appel C++ d'un seul tenant la fige jusqu'à sa fin (enveloppe des fonds de la poche 3D d'OpenCascade :
  0,9 s sur le plateau à 135 alvéoles, non déplaçable dans un processus à l'identique : l'aller-retour BREP décale
  la section de `Path.Area` jusqu'à 13,6 µm ; import d'un STL du plateau : conversion du maillage en solide, affinage
  et vérification, 0,6 à 1,3 s chacun).
- Fiche de préparation en Markdown (pas de PDF).
- Changement d'outil (GRBL) : pause `M5` + `M0` à chaque changement de numéro d'outil, pas au premier outil
  (chargé selon la fiche) ; pas de mesure de longueur d'outil (G43.1 / palpage après changement) : refaire le zéro Z
  à la main après chaque pause si les longueurs diffèrent. Deux outils sous le même numéro : export refusé.
- Contrôles GRBL 1.1 (voir CHANGELOG [B5]) : faits sur le texte du G-code, pas sur un contrôleur réel ; arcs vérifiés
  quand la position de départ est connue (pas après un palpage ou en G91) ; longueur de ligne 80 caractères (GRBL
  1.1 sur AVR, grblHAL accepte plus) ; M7 refusé sauf arrosage brouillard déclaré dans le profil.
- 4e axe indexé : la remontée avant rotation couvre le brut balayé, pas le mandrin ni la contre-pointe (non modélisés).

## Interface

- **Comparer et modifier des opérations** (S3) : seulement les paramètres de stratégie présents sur toutes les
  opérations cochées (contour + adaptative + poche : 5 lignes communes) ; outil, préréglage, avances, géométrie et
  habillages restent dans l'éditeur de chaque opération. Une saisie illisible est refusée sans rien écrire. Les
  opérations sans stratégie FreeCAD (positionnements A, gravure enroulée, angles vifs, trous de goujons) ne sont
  pas proposées.
- Thème sombre = pack « FreeCAD Dark » de FreeCAD, appliqué au profil du lanceur seulement
  (vérifié visuellement sur 1.1.4 ; 1.0.2 non vérifié). HiDPI : hérité de FreeCAD/Qt (non
  testé). Les barres d'outils FreeCAD standard (fichier, macro, structure) restent visibles.
- « FAO seule » = ateliers masqués dans le sélecteur, pas supprimés : les menus FreeCAD
  génériques (Édition, Affichage, Outils, Macro) restent ceux de FreeCAD.
- Pas de recherche de commandes propre (celle de FreeCAD, « What's This / Ctrl+F » selon
  version, reste disponible), pas de sauvegarde de récupération propre (autosave FreeCAD).
- Annulation/rétablissement : ceux du document FreeCAD ; les actions de la bibliothèque
  d'outils (hors document) ne sont pas annulables.
- Vérification visuelle : captures `tests/screenshots/` produites par `tests/gui_smoke.py`.

## Import et pièce

- 3MF : lu par le module Mesh de FreeCAD (testé sur un 3MF écrit par FreeCAD ; 3MF de trancheuse à plusieurs
  objets ou transformations non vérifié).
- Maillages (STL, OBJ...) : fermé et jusqu'à 200 000 triangles -> solide affiné ; ouvert ou plus gros ->
  **surface 3D** (faces du maillage, non cousues) : brut, surfaçage (dessus du brut jusqu'au haut de la pièce,
  limite = brut) et finitions 3D (surface, Z constant) seulement, avec `BoundBox = Stock` ; contour, poche, adaptative, ébauche 3D, perçage, gravure... refusés sur une
  surface. Sur FreeCAD 1.0 (pas de conversion sans couture), un tel maillage reste un maillage et ne peut pas
  être usiné (dit à l'import et au brut). Une surface de 215 000 faces pèse dans la vue 3D et dans le fichier.
- Annuler (Ctrl+Z) : les actions CAM2027 et celles de FreeCAD ; « Calculer » seul et les modifications de la
  bibliothèque d'outils ne sont pas des étapes. Après Annuler, les parcours ne sont pas
  recalculés : ceux d'avant l'action sont rétablis. Un ajout annulé reste dans « Rétablir ».
- Un fichier importé deux fois est signalé ; ses corps en double sont ignorés par « Brut et montage ».
  Une fusion qui ne donne pas un solide plausible est refusée (corps laissés séparés) : une forme vide
  fait boucler le brut de FreeCAD jusqu'au plantage.
- Plusieurs corps importés (assemblage STEP) : « Brut et montage » sans sélection les **fusionne** en une
  seule pièce jusqu'à 20 000 faces (environ 1 s pour 300 faces, 1 min pour 37 000) ; au-delà, ils restent
  séparés et le message le dit. Sélectionner les corps voulus avant « Brut et montage » pour n'en usiner
  que certains.
- Sans sélection, « Ajouter une opération » prend toute la pièce ; poche et adaptative prennent les fonds
  de poche (faces planes horizontales entre le dessous et le dessus), surfaçage le dessus ; rien de
  pertinent : l'opération n'est pas créée et le message dit quoi sélectionner.

## Flux 2D avancé

- **Fond plat** : la zone plate est la face réduite de la portée du V-bit (rayon de pointe + profondeur ×
  tan(demi-angle)) ; ses angles rentrants gardent le rayon de la fraise plate. À recréer si la
  profondeur du V-carving change (les trois opérations sont figées à leur création).
- **Incrustation** : géométrie d'Aspire (départ du mâle réduit la forme de Ps × tan(demi-angle)) ;
  vérifiée sur un rectangle par simulation des deux faces. Formes à angles rentrants : la cavité
  y est arrondie (diagonale du V-carving) alors que le bouchon y est vif, risque d'interférence
  non contrôlé automatiquement. Le mâle est un projet séparé, à enregistrer.
- **Imbrication** : par rectangles englobants seulement (une pièce en L ne reçoit rien dans son
  creux) ; un seul panneau ; pièces non placées rapportées. À faire avant « Brut et montage ».
  Mise à jour S3 : **forme réelle** par défaut. Grille d'environ 250 000 cellules par panneau (0,5 à 2 mm) :
  chaque bord de pièce peut perdre jusqu'à `res·√2/2` mm (0,4 mm sur 300 × 300) ; grand panneau
  (1220 × 2440, grille de 2 mm) : calcul plus long (une FFT par rotation et par pièce, non mesuré sur
  50 pièces). Placement glouton (dessus le plus bas), pas d'optimisation globale de l'ordre ; les trous des
  pièces ne reçoivent pas d'autres pièces (sauf une pièce gardée avec son cadre **[C4]**). **[C4] Sens du fil** :
  par pièce, libre, le long de X (0 / 180°) ou de Y (90 / 270°) ; le fil du panneau est toujours le long de son
  X (tourner le panneau = échanger largeur et longueur). **Pièces gardées ensemble** (même nom de groupe) : placées
  comme une seule pièce rigide, telles que dessinées l'une par rapport à l'autre (même rotation, même
  déplacement) ; angles permis = ceux communs aux sens du fil du groupe (contradiction refusée) ; les copies
  d'un dessin groupé sont placées seules (même sens du fil). Plusieurs panneaux : posés côte à côte
  dans le document ; le job « panneau » est créé sur le premier : les dessins des panneaux suivants sont
  alors hors du brut (à déplacer dans un autre projet avant « Brut et montage » ; pas de job par panneau).

## 4e axe

- **Indexé 3+1 seulement** : pour chaque angle A, la pièce est copiée et tournée exactement autour
  de l'axe A (droite parallèle à X passant par le centre renseigné), les opérations sont calculées en
  3 axes sur cette copie, et une opération « Index A… » (`G0 Z` dégagement puis `G0 A…`) est recréée
  automatiquement devant chaque changement d'angle. A ne bouge jamais pendant une coupe (contrôlé :
  erreur à l'export hors G93).
- **Continu : gravure enroulée seulement** (Usiner > Gravure enroulée). Le dessin est tracé à
  plat dans le repère déroulé (X le long de l'axe, Y = longueur d'arc sur le brut, Y 0 à A 0, un
  tour = 2πR) ; la fraise suit les traits à profondeur constante. Pas de compensation du rayon
  d'outil pour la gravure (voir l'usinage rotatif ci-dessous pour le contour, la poche et la 3D). Les coupes sont
  en G93 (F = 1 / durée en minutes, calculée à la longueur réelle au rayon de coupe) puis G94.
  Le brut rond doit être centré sur l'axe A du profil. La vue des parcours de FreeCAD ignore A :
  l'opération est masquée et remplacée par un aperçu « (preview) » du trajet réel sur la pièce.
- **[S4] Usinage rotatif continu** (Usiner > Usinage rotatif) : **contour et poche enroulés** d'un dessin
  déroulé et **finition 3D rotative** de la pièce, en G93 comme la gravure enroulée (mêmes contrôles d'export,
  même aperçu « (preview) »). Compensation du rayon d'outil faite dans le plan réel au rayon de chaque
  niveau (le dessin déroulé est à l'échelle du brut). Sans l'option « Parois radiales », l'outil reste radial
  (Y fixe) : les parois d'une poche enroulée ne sont pas des plans radiaux, elles s'écartent d'au plus
  `rayon outil × passe / rayon` entre deux niveaux (0,04 mm pour une fraise de 3 mm, passe 0,5 mm, R18 ; 0,26 mm
  en une passe de 3 mm à R17). **[C4] Parois radiales** (case cochée par défaut dans le dialogue, fraise plate
  seulement ; projets existants inchangés) : après le vidage de chaque niveau, une passe de paroi tourne A
  jusqu'au contact et décale la fraise en Y d'un rayon d'outil (X, Y, Z et A ensemble, G93) ; paroi droite le
  long de X ou de l'angle : plan radial à 0,004 mm mesuré ; paroi oblique dans le dessin déroulé : surface
  hélicoïdale, la normale est prise au rayon du niveau (écart non mesuré au-dessus) ; aux angles rentrants la
  fraise pivote sur place d'une paroi à l'autre (avance comptée sur un quart du déplacement de l'axe de la fraise
  à la surface du brut). Angles de la poche au rayon de la fraise. Contour : extérieur / intérieur / sur le trait, pas d'entrée en
  arc ni d'attaches ; poche : anneaux décalés du centre vers les parois, plongée verticale (pas de rampe ni
  d'hélice), liaisons à la profondeur seulement dans la zone déjà vidée. Finition 3D rotative : lignes le long
  de l'axe (aller-retour) ou spirale **[B4]** (A sur autant de tours que de pas le long de X : refusée si la course
  de l'axe A du profil machine est plus courte), pas de passes circulaires ; une ligne par angle (pas
  angulaire = pas / rayon maximal de la pièce), chaque ligne relevée à la hauteur de sécurité ; hauteurs par
  OpenCamLib sur la pièce tournée (exactes pour une fraise pointée vers l'axe) ; surépaisseur appliquée
  radialement (pas normale à la surface) ; niveaux d'ébauche radiaux optionnels depuis le brut rond, sans
  contrôle d'engagement (passe pleine largeur) ; contre-dépouilles par rapport à la direction radiale non
  usinées. **[C4] Contrôle matière sur brut rond** (`sim_rotary.py`, même commande) : carte de rayon sur le
  cylindre déroulé (0,5 mm en X et en arc au rayon du brut) ; toutes les opérations (enroulées, parois radiales,
  indexées, 3 axes à A = 0) simulées par la même géométrie (fraise verticale dans le repère tourné : plate,
  boule, conique, torique). Entaille = rayon de la pièce (triangulée, à 0,05 mm près latéralement) moins le rayon
  le plus bas atteint par la fraise. La carte ne garde qu'une surface par rayon : une coupe qui laisse de la
  matière au-delà de la fraise sur un même rayon (trou sous la surface) n'abaisse pas la surface (reste
  surestimé) et un rapide n'y est pas compté ; pièce vue de l'axe (contre-dépouilles non contrôlées) ;
  porte-outil, longueur de coupe et brides « non contrôlé ». Opérations figées à leur création pour
  l'outil et le dessin (recréer pour les changer), recalculées à chaque « Recalculer ».
- FreeCAD 1.0 replie A dans ±180° avant le postprocesseur, même pour un placement neutre
  (`PathUtils.getPathWithPlacement` → `Command.transform`). Pendant l'export, CAM2027 applique la
  règle de FreeCAD 1.1 (parcours rendu tel quel si le placement est neutre) ; un saut de A de plus
  de 45° dans un seul mouvement de coupe est refusé à l'export, quelle qu'en soit la cause.
- Rien n'est supposé : sans centre de l'axe A ni sens positif dans le profil machine, les opérations
  indexées sont refusées. Sens « main droite » = A positif antihoraire vu depuis +X (RS274) ;
  « main gauche » inverse le signe écrit.
- Une opération indexée exige une géométrie sélectionnée (faces / arêtes choisies sur la pièce
  affichée, reportées sur la copie tournée), sauf perçage / hélice / filetage (trous détectés sur la
  copie) et ébauche 3D (faces en relief). Les copies tournées sont figées : réindexer (éditeur,
  champ « Index A ») si la pièce change. Elles restent hors du modèle du job : les opérations
  « toute la pièce » ne voient que la pièce réelle.
- Vue 3D : les parcours sont tracés en coordonnées machine ; ceux d'un index s'affichent donc sur la
  pièce telle qu'elle est à A0 (masquer les autres opérations pour les examiner).
- GRBL 1.1 standard n'a pas d'axe A : l'export le signale (firmware 4 axes nécessaire, ex. grblHAL).
  Le postprocesseur `grbl` de FreeCAD écrit bien les mots A.
- Poche 3D (`pocket`) sur une copie tournée : le dernier niveau peut manquer si la profondeur finale
  est exactement celle du fond (cause FreeCAD non identifiée) ; utiliser la poche 2D ou une
  profondeur finale 0,001 mm plus basse.
- Pas de contrôle de collision avec le mandrin, les mors ou la contre-pointe (champs du profil non
  exploités).

## Reprise de matière, zone, finitions des plats et des angles (nuit 2, flux S1)

- **Reprise de matière** (`project/rest.py`, Fusion « Rest machining » depuis les opérations précédentes) :
  l'opération est calculée en entier par FreeCAD sur sa géométrie, puis seules les coupes où la fraise
  rencontre de la matière restante sont gardées (Fusion recalcule seulement les zones restantes : le temps de
  calcul de l'opération n'est pas réduit, celui d'usinage l'est). Brut restant = carte de hauteur des
  opérations actives placées avant (mêmes limites que le contrôle matière : grille 0,25 mm par défaut,
  agrandie au-delà de 1,5 million de cellules, 3 axes, opérations indexées hors A0 et enroulées ignorées,
  brut rond refusé). Décision par colonne : matière sous le disque de la fraise (rayon moins une demi-cellule)
  plus haute que la pointe de plus de « Ignorer moins de » ; la fraise est vue comme plate (une boule garde un
  peu plus de parcours que nécessaire). Entrées dans les morceaux gardés : plongée verticale en avance de
  plongée depuis la hauteur de sécurité (pas d'hélice ni de rampe) : fraise à coupe au centre nécessaire ; sur
  une adaptative, beaucoup de petits morceaux = beaucoup de remontées (480 sur le plateau de test).
- **Poche 2D par décalages** (`offsetpocket`, `project/offsetpocket.py`) : décalages OpenCascade (une zone plus
  étroite que la fraise est sautée et signalée) ; motif « décalé » seulement (pas de zigzag ni de spirale) ; hélice
  seulement là où elle tient (sinon plongée droite, signalée) ; pas de contrôle d'engagement ; toute la matière
  de la zone est supposée présente (pas de reprise du brut restant) ; parois verticales seulement.
- **[D1] Contour CAM2027** (`contour2027`, `project/contour.py`) : contours fermés seulement (arêtes ouvertes
  ignorées et signalées) ; parois verticales (pas de contre-dépouille ni d'outil de forme) ; la liaison entre deux
  niveaux suit la saignée quand la ligne droite couperait un coin (trajet plus long) ; les arcs d'entrée / sortie
  coupent une passe axiale de matière côté libre à chaque niveau ; attaches placées automatiquement seulement (pas
  de position choisie à la main), pentes à 45° ; la passe de finition descend verticalement dans la saignée déjà
  ouverte ; silhouette d'un maillage STL faite de petits segments (chaque facette reste un segment, arcs aux
  sommets).
- **Ébauche 2,5D sur le modèle de brut** (`stockrough`, `project/stockrough.py`) : fraise plate seulement (le profil
  de la carte est un disque) ; la pièce est vue aux centres des cellules (résolution 0,5 mm par défaut) : plancher
- **Ébauche 2,5D sur le modèle de brut** (`stockrough`, `project/stockrough.py`) : fraises plate, torique et boule
  (profil réel dans le plancher ; boule : festons entre passes sur les fonds plats, hauteur selon le recouvrement ;
  torique : brut du planificateur mis à jour par disques plats empilés, matière enlevée sous-estimée d'au plus
  0,1 mm, d'où quelques passes en l'air) ;
  la reprise des marches compte la marche au-dessus de la surface atteignable par la fraise sur la grille (pas des
  festons entre les lignes du balayage) et multiplie les niveaux (un tous les « marche maximale - 0,1 mm ») : plus
  de commandes et de calcul ; la pièce est vue aux centres des cellules (résolution 0,5 mm par défaut) : plancher
  dilaté de 0,75 cellule en plus du rayon, donc jusqu'à 0,4 mm de matière en plus le long des parois, et des marches
  d'un pas axial sur les pentes sans la reprise des marches (prévoir une finition 3D) ; pas de contrôle d'engagement (balayage plein) ; hélice
  seulement là où elle tient (sinon plongée droite, comptée dans le rapport de l'opération) ; la sélection de faces
  est ignorée (toute la pièce protège, tout le brut accessible est dégagé) ; reprise de matière : brut rectangulaire
  seulement, opérations précédentes à A0 (indexées et enroulées ignorées), même résolution que l'opération.
- **Finition des zones plates** (`flat3d`, `project/flatfinish.py`) : faces planes horizontales seulement (pas de
  plat incliné) ; passes décalées (pas de type « Parallel ») ; zone réduite du rayon de la fraise : une zone plus
  étroite que la fraise est sautée et comptée dans le rapport de l'opération (« zone(s) trop étroite(s) ») ; la
  bande le long d'un bord ouvert (marche vers le bas) n'est pas finie (fraise contenue, comme Fusion). Entrée
  dans chaque zone : plongée verticale à la hauteur du plat (à lancer après l'ébauche) ; passage d'une passe à
  la suivante en restant en bas quand le milieu du trajet reste dans la zone, sinon remontée. Contours
  discrétisés à 0,01 mm. Le panneau de tâches de FreeCAD (double-clic dans l'arbre) renvoie à l'éditeur CAM2027.
- **Reprise des angles** (`pencil`, `project/pencil.py`) : fraise boule seulement ; l'outil de référence est vu
  comme une boule (une finition précédente à la fraise plate ou torique n'est pas modélisée) ; zones calculées sur
  une carte de hauteur de la pièce (0,1 mm, agrandie au-delà de 2 millions de cellules) : un angle plus fin que la
  grille peut être manqué, jamais entaillé (hauteurs finales par OpenCamLib). Chaque passe part de la hauteur de
  sécurité (pas de liaison au contact). Contre-dépouilles non vues (carte de hauteur). Le pas suit la pente ; sur
  un congé vertical d'angle de poche, une fine bande peut rester contre la paroi (20 mm³ sur l'essai).
- **Limiter à une zone** (`project/trim.py`) : zone dans le plan XY seulement (pas de limite en Z), un seul
  contour (le plus grand de la sélection) ; un bord est trouvé à 0,2 mm près puis affiné par dichotomie ; les arcs
  coupés deviennent des segments ; entrée de chaque morceau par plongée verticale (pas d'hélice ni de rampe) ; les
  liaisons recalculées passent par la hauteur de dégagement.

- Motifs de parcours (Usiner > Motif, `project/patterns.py`) : copies du parcours calculé, sans contrôle de la
  géométrie sous chaque copie (une copie posée hors de la pièce ou sur un autre relief usine quand même : le
  contrôle matière le montre) ; translation dans le plan XY ou rotation autour de Z seulement (pas de copie en Z,
  pas de miroir, pas d'aléa) ; une copie du motif par opération (pas de motif commun à plusieurs opérations
  usiné copie par copie) ; « moins de changements d'outil » regroupe les opérations choisies par outil, dans
  l'ordre de leur première apparition, sans savoir si une opération d'un autre outil doit passer entre elles
  (perçage avant taraudage : à vérifier dans la liste) ; réglages modifiables ensuite dans les propriétés de
  l'habillage (pas encore dans l'éditeur d'opération).

- Perçage intelligent (`project/holes.py`) : trous d'axe Z ouverts par le dessus seulement (pas de trous
  inclinés ni par en dessous, pas de trous partiels) ; un lamage ou un trou étagé donne un groupe par diamètre,
  chacun usiné depuis son propre haut (pas de lamage à la fraise) ; taraudage (`Path.Op.Tapping`) non proposé :
  la bibliothèque n'a pas de type « taraud » (filetage à la fraise à fileter seulement, désignation choisie à la
  main : la géométrie STEP ne dit pas qu'un trou est taraudé) ; forets choisis au diamètre exact (± 0,02 mm),
  pas d'alésoir ; pointage à 0,9 × diamètre (pas de valeur Fusion documentée) ; un trou borgne garde le cône
  de pointe du foret sous son fond plat (comme une vraie pièce percée). Les cycles de perçage sont simulés sans
  les remontées de débourrage (même matière enlevée).

- Palpage de l'origine (`project/probe.py`) : GRBL seulement (G38.2, G10 L20 / G92, sans variables) ; centre de
  trou par le diamètre nominal (pas de mesure des deux côtés) ; coin palpé par l'extérieur seulement (pas de coin
  intérieur ni de bossage) ; aucune vérification que le trajet de palpage est libre (l'opérateur place le
  palpeur ; un contact absent déclenche l'alarme GRBL) ; pas d'inspection de surface ni d'alignement (Fusion
  *Part Alignment*) ; les réglages du palpeur se saisissent dans le dialogue de palpage, pas encore dans le
  dialogue Profil machine.
## Flux Aspire : modèles, dessin, images (nuit 2, S5)

- **Modèles de parcours** : seules les opérations posées sur des vecteurs du dessin 2D sont enregistrées
  (pas celles sur « toute la pièce », ni le fond plat, l'incrustation ou la gravure enroulée, générés). Une
  opération recréée prend **tous** les vecteurs du calque ciblé ; sans calque, les vecteurs du même nom
  (identifiant SVG). L'outil est cherché par nom, sinon par type et diamètre, dans la bibliothèque du
  projet ; les habillages (attaches, rampes) ne sont pas enregistrés. Calques DXF : seulement quand l'import
  de l'interface les crée (groupes / calques Draft) ; en console, le lecteur DXF ne les garde pas.
- **Dessin vectoriel** : **[C4]** rectangle (coins arrondis, rotation), cercle, polygone régulier et texte sont des
  objets paramétriques (« Modifier le vecteur », double-clic) ; « Modifier les nœuds » : tableau X / Y (déplacer,
  supprimer, fermé ou non) pour les formes à côtés droits seulement (rectangle sans arrondi, polygone, polyligne ;
  un rectangle ou un polygone devient alors une polyligne) ; pas d'ajout de nœud, pas de courbes de Bézier, pas
  de glisser-déposer dans la vue 3D, pas de dessin à main levée. Les vecteurs importés (SVG / DXF) et les
  résultats de décalage / booléens / miroir / copies restent figés. Après modification, les opérations qui
  usinent le vecteur ou sa face reprennent **toutes** ses faces / arêtes (une sélection partielle de quelques
  lettres devient le texte entier). Contours de
  police approchés par des polygones à 0,01 mm (sortie en G1). Le texte sur courbe suit le côté gauche du
  vecteur (inverser le vecteur pour passer de l'autre côté) ; une courbe à plusieurs arêtes est approchée par
  une B-spline. Les booléens et le décalage travaillent sur les contours **fermés** seulement. Polices
  proposées : celle de FreeCAD (osifont) et les polices Windows courantes présentes.
- **Vectorisation d'image** : contours polygonaux (pas de courbes de Bézier, pas de `potrace`) ; image
  rééchantillonnée à 400 pixels au plus sur le grand côté ; un seul seuil (pas de couleurs séparées). Le
  bord d'une zone touchant le bord de l'image est fermé sur le bord.
- **Photo V-Carve** : lignes horizontales seulement (pas d'angle de lignes ni de lignes croisées), profondeur
  proportionnelle au sombre (correction gamma), V-bit seulement. L'opération est générée (`Path.Op.Custom`) :
  pour changer l'image ou les réglages, la supprimer et la recréer ; elle n'est pas dupliquée ni enregistrée
  dans un modèle de parcours.
- **Temps estimé** : profil trapézoïdal par segment, vitesse en virage selon la *junction deviation* de GRBL
  (0,01 mm) et planificateur à anticipation complète (GRBL n'anticipe que 16 blocs : sur des milliers de
  segments très courts, la machine peut être plus lente que l'estimation). Une seule accélération pour tous
  les axes ; temps de changement d'outil, de mise en route de la broche et de pause (M0) non comptés. Accélération
  inconnue : 500 mm/s² supposés ; rapides : avance maximale XY du profil, sinon 3000 mm/min supposés (écrit
  sur la fiche). Cycles de perçage (G73, G81 à G89) développés selon RS274NGC : débourrages de Q, reprise à
  5 % de Q au-dessus du fond précédent (0,5 mm au plus), arrêt P du G82 / G86 / G89 compté, retrait
  entre débourrages au plan R (le post grbl remonte, lui, à la hauteur de départ en G98).
- **Fiche PDF** : produite depuis l'interface seulement (Qt `QPdfWriter` exige une application graphique) ;
  mise en page simple (texte et tableaux de la fiche Markdown), sans image de la pièce.
- **Moulure** : sections prédéfinies seulement (pas de section dessinée), fraise boule ; au pied d'une section
  à flanc vertical (quart-de-rond), un congé du rayon de la boule reste ; la boule déborde d'un rayon du
  côté du bord (prévoir le bord de la planche ou une chute). Rail courbe : décalage latéral par les
  normales du rail (une section plus large que le rayon de courbure intérieur se recoupe). Pas de coin
  d'onglet aux angles d'un rail fermé (les passes tournent avec le rail).
- **Cannelures** : profondeur seule réglable (la largeur suit la forme de l'outil) ; rampes linéaires.
- **Texture** : coups horizontaux seulement (pas d'angle ni de motif croisé), forme de coup en arc fixe.
- **Prisme** : V-bit seulement, biseau vers l'intérieur (prisme en relief) ; le flanc extérieur coupe aussi hors
  du contour sur `p · tan(α/2)` (pocheter les alentours à la même profondeur, comme dans Aspire) ; pas de
  prisme en creux.

