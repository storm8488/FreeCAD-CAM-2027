# CAM2027 — Historique

## 0.3.0 — 2026-12-03 (Fraiz 0.3.0)

Titre de la fenêtre « Fraiz 0.3.0 » (plus « alpha » dans le titre ; le repère ALPHA de la barre d'état reste).

- **G-code : mouvements de longueur nulle supprimés** à l'export et dans l'aperçu (1 884 dans une finition en
  lignes de niveau de la figurine) ; un F écrit sur une ligne supprimée passe au mouvement suivant. Test
  `test_n7_null_moves`.
- **Contrôle matière : conseils chiffrés** pour la longueur de coupe (« plus longue d'au moins {d} mm ») et la
  collision du porte-outil (« augmenter la sortie d'outil d'au moins {d} mm »). Test `test_n7_collision_advice`.
- **Œil du navigateur sur les aperçus 4 axes** : il cache et montre vraiment le parcours 4 axes (objet
  « (aperçu) ») et lit la visibilité réelle, pas une icône périmée. Test `test_n7_oeil`.
- **Export en .gcode** : le fichier proposé finit par `.gcode` au lieu de `.nc` (même G-code) ; `.nc` et `.ngc`
  restent proposés et un chemin déjà choisi dans un projet est gardé. Test `test_n7_exppath`.
- **Finition 4 axes : hauteur de crête par défaut 0,001 mm** au lieu de 0,01 mm (grain d'Aspire sur un relief fin,
  environ 3 fois plus de lignes et de durée d'usinage) ; les opérations existantes gardent leur réglage, la finition
  3D rotative reste à 0,01 mm. Test `test_n6_scallop`.
- **Finition 4 axes plus fine** : les parois raides sont suivies par des droites vérifiées au lieu de marches de la
  largeur de l'échantillon (carpe koï, T11 : marches jusqu'à 0,55 mm, 0 % au-dessus de 0,02 mm après), les creux
  entre deux points sont suivis à 0,01 mm, les descentes raides se font à l'avance de plongée (révision GEN4 5 :
  les anciens parcours 4 axes sont recalculés une fois à l'ouverture). Test `test_finish4_detail`.
- **Premier recalcul des projets 4 axes existants** : une seule fois (révision GEN4 5), avec la hauteur de crête
  enregistrée dans chaque opération (0,01 mm pour celles créées avant la 0.3.0 : durée du même ordre qu'avant). Une
  nouvelle finition 4 axes, à 0,001 mm par défaut, est environ 3 fois plus longue à calculer et à usiner.
- **Marge renforcée près du mandrin** : une descente raide gardée en droite près du mandrin ou de la contre-pointe
  reste à 0,5 mm de plus que la marge de 2 mm tout le long, sinon la marche d'avant est gardée. Le contrôle du test
  du mandrin se fait le long de chaque segment. Tests `test_fc_keepout`.
- **Carte graphique automatique** (OpenCL) pour les calculs lourds, avec repli sur le processeur.
- **Réouverture sans recalcul** : un projet 4 axes rouvert garde ses parcours enregistrés ; seules les opérations
  périmées sont recalculées, une seule fois. Test `test_n7_reopen`.
- **Palpage dans le repère de la pièce** : valeurs Z (dessus du brut + plaque) et coin (bords du brut) ; le
  changement d'outil reprend le dessus du brut.
- **Entaille de la finition 3D rotative avec la T11 corrigée** (C318 : affinage entre les points de descente,
  plongée sur les marches verticales). Tests `test_n7_t11gouge`, `test_n7_t11gouge_feed`.

## 0.2.0 — 2026-10-29 (non publiée)

- **[RV]** **Face B d'un gros maillage affichée tout de suite** : une pièce issue d'un gros maillage (surface 3D,
  215 552 triangles pour le casse-noix) était montrée en face B par le clone de la surface retournée, triangulé
  pour la vue à la première bascule : **26,8 s** d'interface figée, ramenées à **0,02 s**. La face B est montrée,
  comme la face A, par le maillage d'origine retourné (`<maillage>_FlipB`, masqué en face A) ; la surface retournée
  reste une surface 3D (mêmes limites qu'en face A : finitions 3D seulement, enveloppe = brut). « Créer les deux
  faces » ne copie plus la forme (5 s) et masque la copie retournée avant de lui donner sa forme (triangulée
  sinon) : import du casse-noix 61,5 s → 24 à 28 s, plus longue pause hors conversion du maillage 33,95 s → 2,7 s.
  Les copies retournées ne sont plus proposées comme pièces (`model_candidates`). Test
  `test_recto_verso.test_mesh_surface_side_b_shown_by_flipped_mesh`, scénario `rv-big-mesh` (bascules chronométrées).
- **Fluidité : les parcours inchangés ne sont plus relus.** L'empreinte des parcours (validité du dernier contrôle
  de collisions) réécrivait tout le G-code à chaque appel (`toGCode`, 0,5 à 6,5 s sur l'ébauche du bitTray) : trois
  fois à la fin d'un contrôle matière recto-verso, trois fois jusqu'à l'export, à chaque rafraîchissement de
  l'espace Vérifier ; le panneau Projet copiait chaque parcours à chaque rafraîchissement pour retrouver ses
  statistiques (1,6 à 3,9 s en fin de longue session). Statistiques et empreinte sont gardées par objet et oubliées
  dès que sa propriété `Path` change (observateur du document : calcul, Ctrl+Z, habillage, suppression)
  (`operations.path_cache`, `op_path_stats`, `path_digest`). Un contrôle enregistré par une version précédente est
  annoncé « non vérifié pour ces parcours » une fois, jusqu'au contrôle suivant. Tests `test_sim.TestPathDigest`.
- **Fluidité : aperçu de l'export limité à 20 000 lignes** (« … {n} lignes de plus, non affichées ici ») : Qt
  figeait l'interface 15,9 s pour afficher les 370 000 lignes de l'ébauche du bitTray ; les fichiers écrits sont
  complets. Test `test_ui_verification.TestExportPreviewText`.
- **Contrôle matière de l'interface face à une vraie entaille** (signalement resté ouvert : « 0,93 mm affiché, fraise
  à 10,9 mm dans la pièce », depuis 0.1.6) : corrigé depuis [T1] (`sim.REFINE_BELOW`), vérifié par l'interface
  avec le scénario `n1-heater-through-check` (corps du chauffage Vz330 séparés, contour FreeCAD d'origine : fraise
  à 10,95 mm dans le socle, la page Vérification affiche 30,80 mm / 3 544 cellules ; 0,93 mm / 52 cellules et le
  scénario en échec quand le correctif est retiré).
- **[M1]** **Mémoire par opération** : les opérations FreeCAD gardaient sur leur proxy, après le calcul, leurs
  données de travail (liste des commandes, doublon de `obj.Path` ; contours de l'adaptative ; sections et formes
  d'enlèvement OpenCascade de la poche et du contour ; niveaux de la poche 2D préparés par Fraiz), pour chaque
  opération vivante et chaque opération supprimée encore dans la pile d'annulation. Elles sont libérées après chaque
  calcul (`operations.release_transients`, par tranches de 20 000 éléments : libérées d'un coup, les commandes de
  l'ébauche 3D de `rv-bittray` figeaient l'interface 2,5 s dans la passe complète). `d5-memory-ops` (100 opérations, session neuve, 3 mesures avant / après alternées) : premier cycle
  +89 → +52 Mo, cycles suivants 0,86 → 0,70 Mo par opération, total 158 → 108 Mo ; tas en usage après le premier
  cycle 368 → 347 Mo. Passe complète des scénarios (30-10 → deux passes du 2026-11-04) : `d5-memory-ops`
  0,66 → 0,00 / 0,02 Mo par opération, `c3-memory-cycles` [116, 31] → [80, 3] / [60, 2] Mo par cycle (limite 80). G-code identique sur 13 stratégies × 2 pièces, au calcul et
  au recalcul (l'adaptative change d'un calcul à l'autre, avec ou sans le correctif). Test `test_m1_memory`.
- **[M1]** Ce qui reste en session neuve (mesuré : tas Windows, arènes Python, références) : la montée des premiers
  cycles est surtout du tas Windows fragmenté (place libre engagée qui grandit, `HeapCompact` n'y change rien) ;
  en régime établi (cycles 6 à 10) environ 0,3 Mo par opération, dont ~2 Mo par cycle de 20 opérations de blocs
  C++ jamais rendus (pour l'essentiel sans table virtuelle, donc d'origine non identifiée ; quelques centaines
  d'objets de libarea, de Qt et de l'automatisation d'interface de Windows) et ~10 000 références faibles perdues par cycle
  (défaut de FreeCAD 1.1.4 `PyObjectBase::trackAttribute`, voir CONTRIBUTIONS-FREECAD.md), hors de portée de
  l'atelier.
- **[M1]** Scénario `n5-journey` : l'ébauche prend la fraise de 6 mm de départ, choisie comme l'utilisateur (dans la
  passe complète, l'outil proposé dépendait des outils laissés par les scénarios précédents : fraise de 3 mm,
  12 mm de coupe pour 15 mm de brut, export bloqué à raison).

- **[RV]** **Recto-verso : chaque face n'affiche que sa pièce.** Sur la face B, la pièce importée de la face A
  restait affichée (et cliquable) par-dessus la pièce retournée, décalée de 2 mm : un surfaçage de la face B fait
  sur la face cliquée partait à -30 mm (bitTray, toute l'empreinte creusée). Face A : objets importés visibles,
  clones et pièce retournée masqués ; face B : pièce retournée (clone du job B) seule, pièce A, son brut et ses
  opérations masqués (`twosided.display_plan` / `apply_display`). Le panneau Projet remet l'affichage de la face
  courante après Ctrl+Z d'une bascule et à la réouverture (`sync_display`) ; une opération masquée par
  l'utilisateur le reste au retour sur sa face. Tests `test_recto_verso`.
- **[RV]** **Recto-verso : la géométrie d'une opération est celle de la face courante.** « Ajouter une
  opération », l'éditeur (limite d'usinage) et `add_operation` / `set_operation_base` passent par
  `twosided.guard_base` : la copie retournée `_FlipB` cliquée devient le clone de la face B ; une face de la pièce,
  du brut ou d'une opération de l'autre face est refusée avant toute création, avec un message qui dit de
  sélectionner la pièce affichée ou de changer de face (avant : « Surfaçage 2 » de la face B basé sur la pièce A,
  sans avertissement).
- **[RV]** **Projets déjà faits : une opération dont la géométrie n'est pas sur la pièce de sa face passe en
  échec au recalcul** (parcours vidé, habillages compris : ni le contrôle matière ni l'export ne l'usinent), avec
  le message « sa géométrie (…) n'est pas sur la pièce de la face B : refaites la sélection des faces sur la pièce
  affichée sur la face B » dans la liste des problèmes et après « Recalculer » ; l'export recto-verso est refusé
  tant qu'il en reste une (`twosided.foreign_base_ops` / `fail_foreign_ops`).
- **[RV]** **Import « Créer les deux faces » fiable** : la face B est créée dès que l'option est proposée (projet
  double face réglé dans « Dimensions du brut », brut boîte) et cochée, quelle que soit l'étape affichée de la page
  d'import (le test `isVisible()` de la case la faisait sauter quand l'import partait de l'étape Taille). Une pièce
  importée en plus dans un projet déjà recto-verso entre aussi dans la pièce de la face B (`twosided.resync` ne
  refaisait que les copies retournées).
- **[RV]** **Simuler la face B : annoncé dans la fenêtre du simulateur.** Le simulateur de FreeCAD part d'un brut
  plein : une boîte, ou un maillage limité à 65 535 sommets (indices 16 bits de `DlgCAMSimulator::GetMeshData`),
  où la carte de hauteur laissée par la face A n'entre pas proprement. Tant que le job choisi est celui de la face B,
  la fenêtre dit en tête « Face B simulée sur un brut plein : ce que la face A a laissé n'apparaît pas ici. Le
  contrôle matière usine la face A, puis la face B sur ce que la face A a laissé. »
- **[RV]** **Simuler la face B part du brut laissé par la face A, retourné.** Les parcours de la face A sont
  balayés sur une carte de hauteur (sans contrôle), retournée, regroupée par blocs de colonnes (le plus bas des
  dessous : la matière gardée n'est jamais moindre) jusqu'à tenir dans les 65 535 sommets du simulateur, puis
  donnée comme solide en colonnes (dessus plat, dessous en marches, faces fusionnées en bandes) à la place du brut
  du job quand la lecture démarre sur la face B (`twosided.side_b_sim_stock`). La fenêtre dit « La face B part du
  brut laissé par la face A, retourné (colonnes de 1.5 mm) » ; l'avertissement du brut plein ne reste qu'en repli
  si la conversion échoue. bitTray : 24 888 sommets, colonnes de 1,5 mm, fenêtre ouverte en 6 s.
- **[RV]** Le corps de l'outil créé avec une opération (« Revolution », fraise de 50 mm de haut) ne reste plus
  affiché à l'origine : tout le corps de la forme d'outil est masqué (`bridge.hide_bit_body`).
- **[RV]** **Deuxième opération avec une fraise à surfacer refusée** (« could not convert string to float:
  '12.0000 mm' ») : le partage du ToolBit ([N4]) lisait sa cote « FlatRadius », une chaîne, avec `float()`.
  Surfaçage de la face A puis de la face B avec la même fraise : la face B n'avait pas de surfaçage (vu dans la
  passe complète des scénarios, aussi dans `c3-memory-cycles`, `d5-memory-ops`, `n4-crash-repro`, `t3-undo-burst`).
- **[RV]** Scénario `rv-bittray` (comme l'utilisateur : projet recto-verso 240 x 250 x 32, copie du bitTray, « Créer
  les deux faces », surfaçage + ébauche adaptative 3D en face A, bouton « Face B », clic souris réel sur la pièce
  affichée, simulateur, contrôle matière enchaîné, export, réouverture, Ctrl+Z de la bascule) : face B surfacée à
  -2, G-code de la face B sans Z sous -2, entaille 0. Le scénario `two-sided` clique sur l'objet affiché (plus
  `Model.Group[0]`).

- **Identifiant interne Fraiz** : `ExeName` / `ExeVendor` de `branding.xml` passent de CAM2027 à Fraiz ; le dossier
  de réglages devient `%APPDATA%\Fraiz`. `scripts/install-shortcut.ps1` y copie l'ancien `%APPDATA%\CAM2027` s'il
  n'existe pas encore (réglages, profil machine, bibliothèque d'outils ; ancien dossier gardé, jamais écrasé) ;
  `uninstall.ps1` supprime les deux. Version 0.2.0 (titre « Fraiz 0.2.0 alpha »). Test
  `test_upgrade_copies_cam2027_settings_to_fraiz`.

- **[N1]** **Contour (moteur FreeCAD) sur une pièce de plusieurs corps empilés** : sans sélection, FreeCAD
  contournait chaque solide seul, de la profondeur de départ à la profondeur finale, et le contour du corps du
  dessus descendait à travers celui du dessous (chauffage Vz330 : fraise à 10,9 mm dans le socle, 30,8 mm
  d'entaille au contrôle matière, en 0.1.6 aussi ; même défaut qu'en [T1] pour le contour CAM2027). Les
  enveloppes des solides sont réunies avant le calcul (`operations.patch_profile_models`, correctif à
  l'exécution gardé par l'empreinte du code FreeCAD 1.1.4, posé à la création et à la réouverture) : contour
  de la silhouette de toute la pièce, 743 commandes, 0 entaille sur le chauffage ; un seul corps : parcours
  inchangé. Tests `test_nuit4_n1`, scénarios `n1-stacked-profile`, `n1-heater-profile`.
- **[N1]** **Poche 2D par décalages : plus de liaison en coupe à travers un îlot.** Une liaison entre deux passes
  restait à la profondeur de coupe quand son milieu et sa fin étaient dans la zone permise ; tout le trajet est
  maintenant vérifié (un point tous les demi-rayons). Chauffage Vz330 : liaison de 207 mm à Z 45 à travers un
  îlot de la plaque du dessus, **1,62 mm d'entaille -> 0** (en 0.1.6 aussi).
- **[N1]** Valeurs limites refusées avant toute création, avec la valeur admise dans le message : rayon de départ
  de l'alésage hélicoïdal plus grand que le brut (1 000 000 mm : parcours à X 1 000 006, T3-14) ; résolution de
  l'ébauche sur brut trop fine pour le brut et l'outil (0,01 mm : plus de 25 min ; 0,06 mm : 219 s ; admis : 0,1 mm,
  27 s, sur 86 x 66 mm avec une fraise de 3 mm) ; recouvrement de la finition des plats donnant plus de 600 passes
  par zone (1 % d'une fraise de 3 mm : 144 s, T3-15).
- **[N1]** **Poche dans un dessin reproductible** (T3-4, en 0.1.6 aussi) : la découpe en niveaux de FreeCAD rend les
  contours d'un même niveau (restes des angles, contours de part et d'autre d'un îlot) dans un ordre qui change à
  chaque calcul ; la poche partait d'un autre angle à chaque recalcul (X32 Y21, X14 Y14, X14 Y21). Ces contours
  (même nombre d'arêtes, disjoints) sont rangés par position (`operations.stable_wire_order`) : même G-code d'un
  recalcul à l'autre, ordre des niveaux inchangé.
- **[N2]** Ébauche adaptative 3D (et adaptative 2D) : les passes sont reprises au **plus proche voisin**, une
  alvéole vidée niveau après niveau au lieu de traverser toute la pièce à chaque niveau ; deux passes dont les
  disques de fraise se touchent (ou dont la queue / le porte-outil de l'assemblage passerait dans la matière de
  l'autre) gardent leur ordre, donc la matière enlevée est la même. Les **descentes en avance de plongée** dans le
  vide (depuis la hauteur de sécurité, après chaque liaison) se font en rapide jusqu'à 1 mm au-dessus de la
  matière simulée. Plateau de l'utilisateur : sauts de plus de 30 mm 769 → 7, rapides 129 → 81 m, coupe en avance
  de plongée 62 → 44 m, temps estimé de l'ébauche 3 h 27 → 2 h 49 ; carte du contrôle matière identique, aucune
  entaille, aucun rapide dans la matière. Les régions de chaque niveau sont gardées pour la session : un recalcul
  sans changement de pièce, de brut ni de niveaux prend 6 s au lieu de 12 s.
- **[N5]** Navigateur Usiner lisible à 320 px (T2-10) : la liste des opérations ne déborde plus du bord, les colonnes
  État / Outil / Temps restent entières, le nom complet et l'état sont dans l'info-bulle de chaque case ; Supprimer
  rejoint ▲ ▼ sur la seconde ligne. Après l'export, « Ensuite » propose d'enregistrer le projet.
- **[N5]** Navigateur à 320 px dans tous les espaces : Préparer, Dessiner et Vérifier débordaient de 17 à 65 px (bords
  droits des boutons cachés). Titres des lignes sur deux lignes, libellés courts des outils de dessin (« Vectoriser »,
  « Relief d'image », « Importer », commande complète en info-bulle), « Aligner et répéter » réuni à « Organiser » : à
  150 % (1280 × 720), « Importer un dessin » ne passe plus sous le bord (T2 #7).
- **[N5]** Après Alt+Tab, le focus revient au champ de la page ouverte au lieu de la vue 3D (T2-11) ; une fenêtre
  reprise par un clic garde le clic.
- **[N5]** Page Profil machine : plus de champs coupés à droite dans le panneau (la liste du sens de l'axe A prenait la
  largeur de son plus long choix).
- **[N5]** Import dans un **brut rond** : dépassement autour de l'axe chiffré exactement (« R 5,36 ») et montré en rouge,
  centrage sur l'axe exact ; virgule décimale dans les textes de la page en français. Projet **double face** : option
  « Créer les deux côtés » (la face B usine le modèle retourné autour de X), dans la même étape d'annulation.
- **[N5]** Recto-verso : une face sans opération (face B pas encore préparée) n'empêche plus l'export de l'autre ; elle
  est signalée (« la face B n'a aucune opération, elle n'est pas exportée ») au lieu d'un refus « aucune opération à
  exporter ».
- **[N5]** Import DXF : une seule étape d'annulation (T2-9). Le post-traitement DXF de FreeCAD ouvrait sa propre
  transaction au milieu de l'import : deux Ctrl+Z, et les traits réunis après coup restaient hors de toute étape.
- **[N4]** **Plantage en longue session corrigé** (tas corrompu, `d5-memory-ops` 2 fois sur 3, T4-6) : le champ
  « Index A » d'« Ajouter une opération » et de l'éditeur, créé sans parent, n'était posé dans aucune page sans axe
  rotatif ; il restait une fenêtre cachée que le ramasse-miettes de Python détruisait côté C++ à un moment
  quelconque, au besoin pendant que PySide parcourait la liste des widgets de l'application. Champ (et nom interne
  de la bibliothèque d'outils) créés avec leur page pour parent ; listes des widgets de `qtrelease` lues
  ramasse-miettes suspendu. Scénario `n4-orphan-widgets`.
- **[N4]** Les opérations d'un même outil **partagent son ToolBit** FreeCAD (et le corps de sa forme : une douzaine
  d'objets de moins par opération dans le projet) ; il part avec la dernière opération qui l'utilise. Mémoire par
  opération ajoutée puis supprimée 0,88 → 0,63 Mo (régime établi), premier cycle de `d5-memory-ops` 140 → 73 Mo.
- **[N4]** Contrôle matière : la pièce n'est plus triangulée deux fois (hauteurs puis vérification 3D des
  entailles) : une pause de l'interface de moins (0,6 s sur le dragon).
- **[N4]** Fluidité : « Perçage intelligent » reconnaît les trous sous la fenêtre de progression (l'interface
  restait figée 1,4 s d'un tenant sur une pièce en plusieurs corps, et jusqu'à 3 s en longue session ; 0,2 s
  maintenant, « Arrêter le calcul » possible) ; la face d'un dessin est cachée avant de recevoir sa forme
  (« Brut et montage » du dragon : pause 0,6 → 0,2 s, commande 1,8 → 1,5 s) ; les pages du flux 2D ne listent plus
  les arêtes de la pièce pour trouver les dessins (incrustation : pause 0,4 → 0,1 s).
- **[N4]** La question « modifications non appliquées » du panneau et de l'éditeur est détruite après la réponse
  (chaque boîte restait, enfant de la fenêtre principale, jusqu'à la fermeture : 72 widgets par tour de
  `t4-endurance`).
- **[N4]** Reprise de matière : les cartes de hauteur mises en cache sont retirées à la fermeture de leur projet
  (elles restaient jusqu'à la réouverture d'un document du même nom).
- **[N4]** Mémoire : le navigateur relisait à chaque rafraîchissement des propriétés FreeCAD par `obj.Propriété`,
  qui laisse dans FreeCAD 1.1.4 une référence jamais libérée à chaque lecture (80 à 270 octets) ; lecture par
  `getPropertyByName` (`docobjects.prop`). L'éditeur ne lit plus les signaux de chaque widget de la page.

- **[N3]** Page de réglage du parcours **en blocs à pictogramme**, dans l'ordre d'Aspire : Outil (Choisir… / Modifier…, préréglage, passe axiale, recouvrement), Profondeurs de coupe, **Limite d'usinage** (contour du modèle, contour du brut pour les finitions 3D, géométrie sélectionnée avec la liste et la prise de la sélection 3D, décalage de la limite), Surcote, Stratégie (motif, sens, ordre, angle, profil de finition, « éviter les zones déjà usinées »), Filetage, Descente en rampe, Dégagement Z et position initiale, Nom ; seuls les blocs qui ont un sens pour la stratégie sont montrés, les avances, entrées / sorties / attaches, réglages de calcul et la zone restent dans « Réglages avancés », replié. Bouton **Calculer** (Entrée : calcule et ferme la page) ; **Ctrl+Entrée** applique et reste sur la page (il la fermait aussi). « Ajouter une opération » suit les mêmes blocs. Une valeur fine (déflexion 0,0025 mm) n'est plus arrondie à 3 décimales et réécrite par « Calculer » sans qu'on y ait touché.
- **[C]** Bibliothèque d'outils en **fenêtre libre**, comme Aspire : non modale (la vue 3D et le panneau restent
  utilisables), au-dessus de Fraiz, déplaçable et redimensionnable, sa taille et sa place gardées d'une fois sur
  l'autre ; outils rangés en **arbre par type** (numéro T, Ø, longueur de coupe, dents), recherche, fiche et
  dessin de l'outil. Le bloc **Outil** de l'éditeur d'opération et d'« Ajouter une opération » montre le
  pictogramme et le nom de l'outil avec « Choisir… » et « Modifier… » ; « Choisir » dans la bibliothèque applique
  l'outil et le préréglage choisis (contrôleur d'outil recréé, parcours recalculés, Ctrl+Z rend l'outil d'avant),
  « Fermer » la referme ; la commande Bibliothèque d'outils ouvre la même fenêtre, sans « Choisir ». Un outil
  présent dans le projet sous un autre identifiant (même nom, type et cotes) est retrouvé au lieu d'être ignoré.
- **[A]** Le brut d'abord : « Nouveau projet » ouvre « Dimensions du brut » (type de projet simple face / double
  face / rotatif, taille X / Y / Z en mm ou en pouces, zéro Z sur le dessus du brut ou sur le lit, origine XY sur
  9 positions avec décalage, résolution du contrôle matière avec le nombre de points, couleur du brut). OK crée le
  job sans pièce, le brut se voit tout de suite ; la pièce ou le dessin importé ensuite est posé dans le brut
  (centré, dessus au dessus du brut) et devient la pièce du job. Annuler garde l'ancien ordre (import puis brut).
  « Brut et montage » se rouvre avec les mêmes blocs et les valeurs du brut (relues sur le brut d'un projet
  d'avant, sans rien changer). Le navigateur Préparer suit l'ordre Brut et repère → Pièce ou dessin → Machine →
  Montage.
- **[B]** Importer une pièce 3D (STEP, IGES, BREP, STL, OBJ, 3MF) quand le brut existe la place **dans** le brut, en
  deux étapes du panneau : « Transformer » (face du modèle tournée vers le haut, rotation de ±90 / 180° autour de Z,
  taille X / Y / Z avec proportions gardées et « Appliquer la taille », mm ou pouces, centrage dans le brut) puis
  « Position » (profondeur du plan zéro sous le dessus du brut, curseur et valeur, rejet de ce qui est sous le plan
  zéro, dépassements du brut chiffrés et montrés en rouge) ; Retour / Importer / Annuler. Aperçu en direct dans la
  vue 3D, rien n'entre dans le projet avant « Importer ». Le modèle placé est ajouté à la pièce du job ; le brut ne
  change pas (un brut « autour du modèle » devient une boîte de mêmes dimensions). Sans brut, l'import reste comme
  avant.

- **[T5]** Postprocesseurs `dynapath`, `rml`, `heidenhain`, `comparams` : plus de fichier parasite « - » laissé
  dans le dossier d'où Fraiz est lancé ; `dynapath` (qui ne renvoyait que « None ») donne de nouveau son programme.

- **[T5]** Export bloqué par des cycles de perçage (G81...) avec un contrôleur GRBL : le message indique la
  solution (post `grbl`, ou `--translate_drill` dans les arguments de `refactored_grbl`).
- **[T5]** Banc G-code stratégie × postprocesseur (`tests/machine_trials/t5_matrix.py` + `t5_check.py`) : relecture
  indépendante du G-code de chaque post, positions comparées au parcours à ± 0,01 mm, arcs, avances, broche,
  courses, hauteurs, en-tête ; posts GRBL passés dans le simulateur GRBL de cncjs. Version réduite dans les tests.

- **[T5]** Perçage et fraisage de filet ajoutés par « Ajouter une opération » : plus d'état « Avertissement —
  paramètres ignorés : StepDown » sur l'opération neuve (passe axiale donnée par les réglages initiaux).

- **[T5]** L'avance maximale Z du profil machine est maintenant contrôlée à l'export : une plongée (G1 en Z seul)
  plus rapide bloque l'export comme une avance XY trop forte. Le champ était saisi mais lu nulle part.

- **[T5]** Postprocesseurs `fanuc`, `fangling`, `KineticNCBeamicon2`, `wedm` : après la fermeture d'un projet,
  l'export d'un autre projet échouait (« deleted object ») jusqu'au redémarrage (liste partagée de FreeCAD 1.1 qui
  gardait les jobs fermés). Liste vidée avant chaque export.

- **[T5]** Argument de postprocesseur mal tapé (« --precison=3 ») ou manquant (post `snapmaker` sans
  `--machine`), ou `--help` : argparse appelait `sys.exit`, et Fraiz se fermait sans enregistrer au clic sur
  Aperçu ou Exporter. Message à la place (« argument inconnu … (voir le champ Arguments) »), rien n'est écrit.

- **[T4]** Panneau Projet plus fluide avec de gros parcours : chaque opération n'est plus lue qu'une fois par
  rafraîchissement (le résumé puis l'état copiaient chacun le parcours et recalculaient son empreinte : 0,24 s
  par opération de 270 000 commandes). Plateau, poche + adaptatif : 0,53 s → 0,23 s par rafraîchissement,
  mêmes états et résumés.
- **[T4]** Scénarios d'interface : `t4-fluidity` (pauses de l'interface pendant l'ajout, le recalcul et le
  contrôle, changement d'espace et ouverture de l'éditeur, en ms) et `t4-endurance`
  (`CAM2027_T4_ENDURANCE_MIN` minutes de tours de scénarios dans la même instance, mémoire par tour). La sonde
  de pauses de C2 signale maintenant chaque pause sous le nom du scénario en cours (elle reprenait celui du
  dernier scénario C2, `c2-holes`).
- **[T4]** Panneau sous un dessin tracé beaucoup plus rapide : les faces des contours imbriqués sont faites
  directement (imbrication calculée sur les polygones, contours orientés) au lieu de `FaceMakerBullseye`. Dragon
  tracé (186 contours) : création du panneau 0,8 s au lieu de 34-36 s d'interface figée, mêmes 26 faces dans le
  même ordre, parcours de V-carving identique (174 692 commandes). Repli sur Bullseye si les contours ne sont
  pas plans ou si une aire diffère.
- **[T2] Interface éprouvée comme un utilisateur** (nuit de tests 3) :
  - l'éditeur d'opération ouvert suit Ctrl+Z / Ctrl+Y (il gardait la valeur annulée, que le prochain
    « Appliquer » remettait en silence) ; le focus clavier reste où il était ;
  - liste des opérations au clavier : Entrée ouvre l'opération, Suppr la supprime (avec la question, par la
    suppression du projet et non celle de FreeCAD) ; « Recalculer les parcours » sur sa propre ligne (libellé
    coupé en français) ; à 1366 × 768, les boutons Modifier / Supprimer / Recalculer d'Usiner ne passent plus
    sous le bord du navigateur (la pile des espaces prenait la hauteur de Dessiner), ni ceux d'« Organiser » dans
    Dessiner (la liste des vecteurs n'impose plus sa hauteur) ;
  - éditeur à 150 % : montrer une section ne décale plus le contenu vers la gauche (début des libellés coupé) ;
    les lignes longues des réglages se replient (libellé au-dessus du champ) ;
  - import DXF : plus de boîte « Importation des fichiers DXF » de FreeCAD au premier import (modale, et
    « Annuler » n'importait rien) ; les traits bout à bout sont réunis en un contour (un rectangle exporté en
    4 lignes n'était pas un contour : le contour échouait sans message) ;
  - scénarios `t2-journey`, `t2-imports`, `t2-keyboard` (`tests/gui_scenarios_t2.py`) en français et en anglais,
    à 100 et 150 %, tests `test_nuit3_t2`.
- **Nouveau nom : Fraiz** (anciennement CAM2027). Nouveau symbole (le Z est un parcours d'outil, le point
  orange la fraise) rendu depuis `Resources/icons/CAM2027.svg` par `scripts/make-branding.py` : logos clair /
  sombre, écran de démarrage, icône. Nom affiché dans le titre, les menus, les dialogues, l'accueil, la fiche de
  préparation, le G-code de palpage et les formulaires de retour ; exécutables `Fraiz.exe` / `FraizCmd.exe` et
  raccourci « Fraiz ». Identifiants internes inchangés (module `CAM2027`, commandes `CAM2027_*`, dossier de
  réglages `%APPDATA%\CAM2027`, bibliothèques `.cam2027tools`) : projets, réglages et bibliothèques des testeurs
  restent lus tels quels. Le dépôt GitHub garde son nom tant qu'il n'est pas renommé.
- **[T6] Installation et désinstallation sûres.** `install-shortcut.ps1` retire l'ancien raccourci « CAM2027 »
  devenu mort après la mise à jour (il visait `bin\CAM2027.exe`, absent de la distribution Fraiz) ; un raccourci
  « CAM2027 » qui vise autre chose est laissé. `uninstall.ps1` sauvegarde la bibliothèque de chaque profil dans
  son propre sous-dossier (les deux profils ont un `library.cam2027tools` : le second écrasait le premier dans la
  sauvegarde, puis les deux profils étaient supprimés) et s'arrête à la première erreur. Les deux scripts
  prennent leurs dossiers en paramètres (`-ShortcutDirs`, `-Profiles`, `-Backup`, séparés par « ; ») et
  refusent un paramètre inconnu (`[CmdletBinding()]` ; avant, il était ignoré en silence et le script agissait
  sur le vrai Bureau). Tests `test_nuit3_t6.py`, lancés sur des dossiers temporaires.
- **[T6] Mémoire engagée au démarrage divisée par 7.** Dans Fraiz autonome, `import numpy` réservait un tampon
  OpenBLAS par cœur : 3 003 Mo de mémoire engagée par processus sur 24 cœurs (Fraiz.exe comme FraizCmd.exe),
  assez pour faire échouer des allocations (« Not enough memory available ») quand plusieurs instances tournent.
  `Init.py` limite OpenBLAS à 4 fils avant le premier import (`standalone.limit_blas_threads`) : 435 Mo. Le code
  n'utilise pas d'algèbre linéaire multi-fil ; temps des tests de contrôle matière et de simulation inchangés
  (16,9 à 17,2 s, alternés, 2 répétitions). Valeur posée par l'utilisateur respectée ; FreeCAD ordinaire non
  touché.
- **[D1] Contour CAM2027** (`project/contour.py`, stratégie `contour2027`, en tête de « Contour et découpe »,
  le contour FreeCAD reste proposé en moteur alternatif). Contours fermés (pièce vue de dessus sans sélection,
  faces planes, arêtes fermées, dessins) décalés exactement par OpenCascade et émis en G1 / G2 / G3 (courbes
  libres en biarcs) ; extérieur / intérieur / sur la ligne, avalant / opposition, passes de profondeur,
  surépaisseur et passe de finition (arcs tangents dans la saignée de l'ébauche), descente en rampe le long du
  contour ou en hélice, arcs tangents d'entrée / sortie côté libre (rayon réduit s'il ne tient pas, retour par la
  saignée si la liaison couperait un coin), attaches placées automatiquement sur les plus longs segments droits
  (pentes à 45°), dogbones en option. Aucune plongée verticale dans la matière. Tests `test_jour5_d1.py`.

- **[D2]** **Contrôle matière du V-carving 15 à 23 fois plus rapide** (dragon vectorisé, 174 692 commandes, V-bit
  60° : 980 / 1 523 s → 65 / 66 s, mesures alternées). Deux changements dans `project/sim.py` : (1) le dessous
  d'une **conique sur une pente** est pris au minimum exact de la plage couverte (fonction convexe : bornes, zéro
  de la dérivée de la partie conique, bords de la pointe plate) au lieu de 17 évaluations de section dorée, et le
  segment n'est plus découpé en morceaux de 0,5 mm / 0,05 mm (le minimum sur tout le segment est le même) ;
  (2) les **pentes et plongées** de tous les profils sont balayées sur les seules cellules de la capsule de chaque
  segment (paires segment-cellule, comme la boule à Z constant) au lieu de fenêtres communes de 512 segments.
  Même rapport : dragon 0 entaille, 8,064 cm³, carte au plus 0,019 µm plus basse (minimum exact) ; plateau
  (Z constant boule) et chauffage (ébauche plate + finition boule, 439 466 commandes, 3 collisions) cartes
  identiques bit à bit, même volume, mêmes collisions. Tests `test_jour5_d2`.
- **[D3] Ébauche sur le modèle de brut avec fraises torique et boule, reprise des marches** (`project/stockrough.py`).
  Le plancher de la pointe est l'enveloppe du profil réel de la fraise (`tip_floor` : une cellule de la pièce à la
  distance d de l'axe autorise la pointe jusqu'à `lift(d)` sous elle), et non plus le disque d'une fraise plate :
  la torique et la boule descendent plus près des pentes sans entailler. Profil lu sur l'outil de la bibliothèque
  (le même que le contrôle matière), sinon sur le ToolBit (`CornerRadius` en 1.1, `FlatRadius` en 1.0) ; cité dans
  le rapport de l'opération. Option **« Reprise des marches »** (+ « Marche maximale », 0,5 mm) : après les niveaux
  principaux, niveaux intermédiaires de haut en bas, limités aux cellules dont la marche au-dessus de la surface
  atteignable par la fraise (`reach_surface`) dépasse la consigne. Fraise plate sans l'option : parcours identique
  à la 0.1.6 (même G-code octet pour octet sur le plateau et le chauffage). Brut du planificateur mis à jour,
  pour la torique, par un empilement de disques plats contenus dans la fraise (`sweep_stock`, matière enlevée
  sous-estimée d'au plus 0,1 mm) : plateau en torique 6 mm R1,5 calculé en 15 s au lieu de 257 s. Tests
  `test_jour5_d3`, scénario `d3-stockrough-ball`.
- **[D4] Fonctions secondaires dans le panneau de tâche** (`gui/dialogpage.py`, `inspector.py`). Recto-verso,
  imbrication, incrustation, usinage rotatif et gravure enroulée, motif, relief, dessin (texte, formes, décalage,
  combinaison, miroir, copies circulaires, nœuds), zones interdites, perçage intelligent, palpage, projection,
  fond plat, vectorisation, Photo V-Carve, moulure, cannelures, texture et prisme s'ouvrent comme pages du
  panneau de tâche au lieu de fenêtres modales : mêmes champs et même validation, bouton principal grisé tant
  que le OK du dialogue l'était, formulaire replié pour un panneau de 360 px, une étape d'annulation par
  application. **Clavier** sur toutes les pages : Entrée applique (le bouton qui a le focus garde Entrée),
  Échap annule (question si des champs ont changé), premier champ prêt à la saisie, raccourcis écrits sous les
  boutons. Reste modale : la comparaison des opérations (tableau large).
- **[D5]** Page de tâches FreeCAD d'une opération : exception intermittente à l'ouverture (scénario
  `b3-reopen`, ~1 passage sur 11 machine chargée : `form.tc_layout` ou `controller.tcNumber` vus comme
  `QDialogButtonBox`, une liste déroulante comme `QFrame`, parfois violation d'accès). Les enveloppeurs PySide
  de la page fermée restaient valides après la destruction de leurs widgets et la page suivante, à la même adresse
  mémoire, recevait l'ancien. À la fermeture de la page (`gui/qtrelease.py`, appelé par le `cleanup` déjà
  enveloppé), les enveloppeurs qu'elle tient sont invalidés et le dialogue orphelin de l'éditeur du contrôleur
  d'outil (un par ouverture de page, jamais détruit) est détruit. Scénario `d5-task-page-release` : 8 pages
  ouvertes et annulées, 7 dialogues orphelins et 48 enveloppeurs valides restants avant, 0 et 0 après.

- **[D5]** Supprimer une opération ne laisse plus le corps de sa forme d'outil dans le projet
  (`tools/bridge.remove_toolbit`) : le ToolBit FreeCAD copie à sa création un corps (`BitBody` : corps,
  origine, axes, plans, `PropertyBag`) que `doc.removeObject` laissait orphelin — 12 objets restants pour
  3 opérations ajoutées puis supprimées, gardés avec leurs fournisseurs de vue jusqu'à la fermeture et enregistrés
  dans le fichier ; aussi pour l'outil par défaut que `Job.Create` ajoute et pour le changement d'outil d'une
  opération. Test `test_jour5_d5`.
- **[D6]** **Compatibilité FreeCAD 26 préparée** (`cam2027/compat26.py`, build hebdomadaire 2026.10.21, qui se
  déclare 27.1.0) : chaque écart est détecté sur le code ou l'objet FreeCAD (nom de propriété, signature,
  empreinte SHA-1), rien ne change sous 1.1.4. Propriétés et valeurs renommées traduites (`ZigZagAngle` → `Angle`,
  `HelixDiameterLimit` mm → `HelixMaxDiameterPercent`, `StepOver` → `StepOverPercent` de l'adaptative, « Drill Tip »
  → « Tool Tip », « ZigZagOffset » → « ZigZag » + passe de finition…) ; habillages `ObjectDressup(obj, base)`,
  `generateTags(obj)`, `holeDiameter` / `holePosition` sans `obj`, `getDrillableTargets(toolDiameter)`, trous
  cherchés après la pose de l'outil ; calcul parallèle de l'adaptative non installé sur la nouvelle
  `Adaptive2d` ; patchs d'ébauche par régions et de V-carving acceptés sur le code 26 (seuls du code mort et des
  caches de débogage y changent) ; processus de calcul : `import FreeCAD` retire `json`, `time`… des globales du
  script en 26, rétablies ; commentaire « (libellé)) » du nouveau post grbl aplati. Suite sur le build
  hebdomadaire : 29 écarts → 6 (5 tests ignorés en 26 avec la raison : optimisations dont le code amont est
  réécrit). Suite 1.1.4 inchangée (303 tests OK, 2 échecs attendus).
- **[T3]** **Projet rouvert dans une session neuve : recalculé par le code FreeCAD d'origine.** Les correctifs Fraiz
  des stratégies FreeCAD (V-carving : morsure des coins et 25 min de calcul, poche dans un dessin, fusion des
  faces, modèles maillés et Z constant parallèle) n'étaient posés qu'à la création d'une opération. Un projet 0.1.6
  rouvert puis recalculé donnait un V-carving de 1 098 commandes au lieu de 4 366. Ils sont posés dès qu'un
  document est reconnu comme projet (`Project.install_patches`) : les 20 stratégies du projet 0.1.6 se recalculent
  à l'identique.
- **[T3]** **Passe axiale nulle ou négative, profondeur démesurée : refusées au lieu de figer le calcul.** La poche
  Fraiz (`offsetpocket`) et l'ébauche sur brut (`stockrough`) bouclaient sans fin sur leurs niveaux avec une
  passe de 0 ou −2 mm (6 à 9 Go en moins de 30 s, plantage assuré) ; le contour Fraiz faisait une seule passe à
  pleine profondeur ; une profondeur finale de −100 000 mm figeait la poche, la poche dans un dessin, l'adaptative
  et le surfaçage FreeCAD (plus de 150 s, 4 à 6,5 Go) ; une passe nulle donnait « float division by zero » dans
  le contour, la poche, la surface 3D… (« aucun parcours valide » dans l'interface). Niveaux communs
  (`stockrough.depth_levels`, au plus 2 000) et contrôle à l'ajout et dans l'éditeur (`operations.check_params`) :
  message clair, valeur non appliquée (le chanfrein à passe −2 mm montait aussi à 6 Go). Recouvrement 0 % refusé
  pour l'adaptative et l'hélice (« Caught an unknown exception! »), intervalle d'échantillonnage 0 refusé pour la
  surface 3D et le Z constant (6 Go, plantage natif) ainsi qu'un échantillonnage estimé au-delà de 25 millions
  de points, marge de contour comprise (Z constant à 0,001 mm : 6,4 Go ; surface 3D à 0,0001 mm : plus de 300 s ;
  marge de 10 000 mm : plantage natif), surépaisseur plus grande que le brut (ébauche 3D figée plus de 390 s),
  chanfrein plus large que le rayon de l'outil (10 000 mm : coupe à Z −17 301), angle d'hélice d'entrée borné à 0,5–89° (0° : division par zéro dans la poche Fraiz).
- **[T3]** **Finition 3D sur une surface sans triangle : plantage de FreeCAD.** OpenCamLib (« KDTree::build_node()
  called with tris->size()==0 ») faisait une erreur de segmentation, vue pendant la suite complète sur le scallop
  d'une pièce de 1 mm³. Refus clair avant OpenCamLib (scallop, reprise des angles, modèles de la surface 3D) ;
  usinage rotatif sans facette sous la fraise : hauteur inconnue au lieu du plantage.
- **[T3]** **Processus de calcul parallèle figé : plus d'attente sans fin.** Un processus de niveaux de l'ébauche 3D
  est resté immobile 10 min pendant un test (1 s de processeur ; relancé seul, il finit en 1 s) et le calcul
  l'attendait sans limite. `project/workers.py` : un processus encore là 30 s + 4 × le temps du premier fini est
  arrêté et le calcul refait en série (même résultat) ; niveaux de l'ébauche 3D, poche, adaptative, Z constant.
  FreeCAD arrêté pendant un calcul (plantage, fermeture) laissait aussi ses processus de calcul tourner seuls
  (7 orphelins figés à 3 Go chacun, 19 Go de mémoire virtuelle) : ils sont rattachés à un objet « job » Windows
  et s'arrêtent avec FreeCAD. Ébauche sur brut : résolution 0 refusée (plus de 150 s sur une petite pièce).
- **[T3]** Import d'un SVG qui n'est pas du XML, d'un STEP tronqué… : « fichier illisible ou abîmé » au lieu de
  « syntax error: line 1, column 0 ». Accueil, liste « Récents » : un projet abîmé (« Impossible d'ouvrir … ») ou
  supprimé depuis l'affichage (« … n'existe plus ») donne un message au lieu de ne rien faire. Tests `test_nuit3_t3.py` (géométries dégénérées, fichiers vides ou abîmés,
  images blanches, pièce plus petite que l'outil, enregistrement / réouverture de chaque stratégie, projets
  corrompus, lecture seule, 200 actions avec Annuler / Rétablir), pilote de paramètres aléatoires et limites
  `tests/fuzz_t3.py` + `fuzz_t3_run.py`, scénarios `t3-undo-burst`, `t3-editor-limits` et `t3-open-broken`.
- **[T1]** **Contour CAM2027 sur une pièce de plusieurs corps empilés** : sans sélection, chaque corps était
  contourné seul, et le contour du corps du dessus descendait à travers celui du dessous jusqu'au fond (chauffage
  Vz330 : fraise à 10,9 mm dans le socle, 30,8 mm d'entaille). Les silhouettes de tous les corps sont réunies
  (`contour.target_faces`) ; pièces d'un seul corps : parcours inchangé. Test `test_nuit3_t1`.
- **[T1]** **Contrôle matière : une coupe qui traverse la pièce jusqu'au fond n'est plus effacée** (préexistant en
  0.1.6). Le point coupé tombe sur la face du dessous de la pièce, ou 0,000001 mm au-dessus (le contour FreeCAD
  s'arrête à Z 0,000001) ; le test dedans / dehors de `sim.refine_gouges` le comptait dans la pièce ou non selon le
  bruit de 1e-14 de l'import, et ramenait alors l'entaille à 0. Chauffage Vz330, contour FreeCAD : 0,93 mm dans
  l'interface, 30,8 mm sous FreeCADCmd ; maintenant **30,8 mm / 3 544 cellules dans les deux**. Le test part
  désormais de 0,001 mm sous le point coupé (`sim.REFINE_BELOW`). Test `test_nuit3_t1.TestThroughCutGouge`.
- **[T1]** Matrice de non-régression contre une version de référence (`tests/run_matrix_t1.py`,
  `t1_matrix_case.py`, `compare_matrix_t1.py`) : chaque case dans son propre `freecad.exe`, par le chemin de la
  page « Ajouter une opération » (`addop.create_operation`) ; l'ancienne `run_strategy_matrix.py` s'arrête sur
  « no-job » depuis que « Brut et montage » et « Ajouter une opération » ont quitté les dialogues.

- **Refonte UX/UI : une organisation métier unique** (`gui/shell.py`, `navigator.py`, `inspector.py`, `addop.py`,
  `preparepages.py`, `exportpage.py`, `opeditor.py`, `project/families.py`). Barre des espaces en haut
  (identité, projet et état d'enregistrement, Nouveau / Ouvrir / Enregistrer / Annuler / Rétablir / Cadrer,
  **PRÉPARER | DESSINER | USINER | VÉRIFIER ET EXPORTER**, Ctrl+1…4) ; navigateur métier à gauche adapté à
  l'espace ; **un seul panneau de tâche** à droite (brut et repère, profil machine, ajout d'opération, éditeur,
  vérification, export), fermé quand aucune tâche n'est ouverte ; barre d'état : sélection, calcul en cours,
  problèmes à consulter. Sans document : accueil seul (plus de Nouveau / Ouvrir en double). En dessous de
  1600 px un seul panneau latéral développé ; la vue centrale garde 834 px sur 1280. Arbre FreeCAD et
  éditeur de propriétés en mode avancé seulement ; bibliothèque d'outils sur demande ; barres FreeCAD et
  anciennes barres CAM2027 / Dessin rangées dans le logiciel (menus et raccourcis conservés).
  **Ajouter une opération** : page par familles (Surfaçage, Poche, Contour / découpe, Perçage, Gravure /
  V-carving, Ébauche, Finition 3D) → stratégie (nom court, usage, sélection attendue, outils compatibles)
  → moteur alternatif en choix secondaire (« CAM2027 (recommandé) » / « Poche (moteur FreeCAD) ») → outil et
  préréglage → nom ; « Créer l'opération » calcule puis ouvre **le même éditeur** à la même place.
  **Éditeur** en sections dépliables dans l'ordre du métier (géométrie avec surbrillance, outil, profondeurs
  et passes, avances, entrées / sorties / attaches, réglages de la stratégie repliés, filetage, reprise et
  zone), bandeau des valeurs clés toujours visible (Ø, S, F, plongée, profondeur, passe, hauteurs), résumé
  avant calcul, actions « Appliquer et calculer » / « Annuler les modifications » / « Fermer » ; les
  modifications non appliquées sont demandées explicitement (appliquer / abandonner / rester), jamais perdues
  par un changement d'espace. **Liste des opérations** : coche « inclure » (fabrication et export) et œil
  « afficher » (parcours visible) séparés ; Recalculer en bleu quand des parcours sont périmés ; fonctions
  spécialisées dans « Plus… ». **Vérifier et exporter** : parcours (calculés / périmés), simulation (aperçu
  exécuté), contrôle matière (non exécuté / périmé / fait / problèmes), export, fiche ; problèmes classés
  bloquant / avertissement / information avec accès direct au réglage ; vérification en cartes avec portée ;
  export avec récapitulatif, contrôles, G-code, fiche, mêmes protections (`ExportBlocked`). Thème : styles de la
  barre, des sections, des lignes ; icônes `space-*`, `panel-left/right`, `visibility-off`. Menus par espace.
  Tests `test_families` (4), `test_shell_rules` (5) ; scénarios d'interface et `gui_smoke` adaptés (pages du
  panneau pilotées comme les dialogues, `page.select_strategy`). Détails, relevé avant / après et
  correspondance des anciennes commandes : DESIGN.md.

- **Charte « Atelier », trois écarts comblés**. (1) Éditeur d'opération dans l'ordre de la charte : Géométrie,
  Outil, Hauteurs, Passes, **Avances et vitesses** (nouvel onglet), Entrée / sortie, Stratégie. (2) Origine des
  valeurs : broche, avance et plongée affichées avec leur source (« Du préréglage : … ») et modifiables pour
  l'opération seule (« Modifiée pour cette opération (préréglage : …) »), bouton « Revenir aux valeurs du
  préréglage » ; la surcharge est gardée dans le registre, appliquée au contrôleur d'outil, effacée par un
  changement d'outil ou de préréglage. (3) Le contrôle matière ouvre un **panneau de vérification** : un tableau
  contrôle / statut / résultat / portée (entailles, matière restante, rapides, longueur de coupe, porte-outil,
  brides, opérations non simulées, limites machine « contrôlées à l'export », ce qui n'est pas contrôlé ici), avec
  un statut d'ensemble : un contrôle non exécuté rend la vérification « incomplète », jamais « réussie » ; bouton
  « Copier le rapport ». Tests `test_ui_verification` (7).
- **Reprise de matière dans l'ébauche sur le modèle de brut** (case « Reprise de matière » de `stockrough`). Le brut
  de départ est la carte simulée des opérations précédentes (liste tenue à jour avec l'ordre et l'activation,
  comme l'habillage de reprise) : une petite fraise après une grosse ne travaille que ce qui reste (coins, détails
  étroits), sans habillage ni double calcul. Les régions plus petites que la fraise (miettes laissées dans les
  coins) sont prises en plongée droite sans passe de paroi. Dilatations calculées par fenêtre autour des cellules
  candidates : un niveau de zone plate ne coûte plus un passage sur toute la grille. Mesuré (fraise 3 mm après la
  6 mm, mêmes pas, aucune entaille) : plateau 98 000 commandes / 31 s contre 339 000 / 34 s pour la 3 mm seule ;
  chauffage 90 000 / 14 s contre 306 000 / 22 s. La recherche de la région la plus proche, en Python pur, prenait
  22 des 41 s de la reprise du chauffage (57 000 régions) : vectorisée, mêmes parcours à la commande près ;
  l'ébauche simple du chauffage passe de 21 à 11 s.
- **Poche 2D par décalages, moteur CAM2027** (nouvelle stratégie `offsetpocket`). Faces d'un dessin ou fonds de
  poche d'un solide : décalages de l'intérieur vers l'extérieur, dernière passe exactement le long des parois,
  chaque fond creusé à sa propre hauteur dans la même opération, entrée en hélice (arcs G2) depuis le niveau
  précédent, plongée droite seulement si l'hélice ne tient pas (signalée), liaisons sans remontée quand le trajet
  reste dans la zone. Plateau à alvéoles (fraise 6 mm, mêmes pas) contre la poche de FreeCAD : 2,4 s / 758 cm³
  enlevés / reste moyen 1,05 mm contre 6,4 s / 739 cm³ / 1,40 mm, aucune entaille des deux côtés (33 000 commandes
  contre 21 500 : les hélices). La poche FreeCAD (`pocket2d`) reste disponible, listée après ; de même l'ébauche
  sur le modèle de brut précède l'ébauche adaptative dans « Ajouter une opération ». Le dégagement à plat d'un
  V-carving (« Profondeur à plat ») utilise la nouvelle poche.
- **Ébauche 2,5D sur le modèle de brut** (nouvelle stratégie `stockrough`, fraise plate). Le brut est la carte de
  hauteur du contrôle matière, mise à jour niveau par niveau ; la pièce entière (tous les corps) borne la
  descente de la fraise : fonds de poche à toutes les profondeurs en une seule opération (les hauteurs des zones
  plates deviennent des niveaux), un second corps n'est jamais entaillé. Régions connexes usinées une à une,
  balayage puis passe le long des parois, entrées en hélice (arcs G2, plongée droite seulement si l'hélice ne
  tient pas, comptée dans le rapport). Mesuré contre l'ébauche adaptative de FreeCAD (`rough3d`, mêmes pas, fraise
  6 mm, aucune entaille des deux côtés) : plateau à alvéoles 8,6 s / 117 000 commandes / 717 cm³ enlevés contre
  33,5 s / 294 000 / 620 cm³ ; chauffage multi-corps 20 s / 139 000 / 2 629 cm³ contre 44 s / 345 000 / 2 534 cm³ ;
  disque 0,5 s contre 25 s ; surface maillée ER16 : acceptée (l'adaptative la refuse). Limites : marches sur les
  pentes, pas de contrôle d'engagement, jusqu'à 0,4 mm de plus le long des parois (pièce vue aux centres des
  cellules, 0,5 mm).
- **Interface en anglais**. Le logiciel ne force plus le français au premier lancement : la langue suit celle de
  Windows (français sur un Windows français, anglais sinon), et **Affichage > Langue : English / Français** la change
  (appliquée au prochain démarrage). Les 100 messages d'erreur encore écrits en français dans le code (outils,
  projet, machine, axe A, filetage…) ont des gabarits anglais traduits par le catalogue, comme le reste ; notes du
  profil machine par défaut traduites. Logos de l'accueil par langue (« FAO · USINAGE CNC » / « CAM · CNC
  MACHINING »), écran de démarrage en anglais (il s'affiche avant que la langue soit connue). « & » retiré des
  textes anglais (« Stock and fixture ») : Qt le lisait comme un raccourci clavier (« Stock _fixture »).
- **Version alpha, retours des testeurs**. Le logiciel est marqué « alpha » (titre de la fenêtre, repère ALPHA dans
  la barre d'état, « À propos »). « Signaler un bug » et « Proposer une idée » (menu Aide et liens de la barre
  d'état) ouvrent le formulaire GitHub du dépôt dans le navigateur, versions de CAM2027, FreeCAD et Windows déjà
  remplies ; rien n'est envoyé par le logiciel. Formulaires `.github/ISSUE_TEMPLATE` (bug : étapes, partie du
  logiciel, fichiers, journal ; idée : besoin, proposition, ailleurs) à la place de ceux de FreeCAD, page
  d'accueil du dépôt `.github/README.md` (présentation, installation dans FreeCAD 1.1, retours). « À propos » ne dit
  plus « pas encore disponible : surfaçage 3D, 4e axe, collisions » (fait depuis). « Soutenir le projet » (menu Aide,
  « À propos », page du dépôt, bouton Sponsor de GitHub) mène à https://buymeacoffee.com/damouse8482.
- **V-carving : 25 min -> 20 s sur un dessin vectorisé, et plus de morsure dans les coins**. FreeCAD classe chaque
  sommet du diagramme de Voronoï (dedans / dehors) en reconstruisant son classificateur à chaque appel : 56 ms par
  sommet, 1 505 s pour le dragon vectorisé. Classement refait sur les segments mêmes du diagramme (numpy), G-code
  identique octet pour octet (133 090 lignes) en 16 s. FreeCAD interpole aussi la profondeur en ligne droite le long
  des arêtes qui touchent un coin du dessin, où la vraie distance au bord est plus petite au milieu : le V-bit
  mordait le bord jusqu'à 0,83 mm (contrôle matière : 0,91 mm sur 143 cellules). Ces arêtes sont recalculées tous
  les 0,2 mm : écart au bord 0,025 mm au plus (mesure), contrôle matière sans entaille, 20 s. Correctifs installés
  sur FreeCAD 1.1.4 seulement si son code est exactement celui attendu.
- **Vectorisation d'image : contours qui se croisaient**. La simplification des contours (écart 0,05 mm) faisait
  parfois se recouper un contour (bords proches d'un dessin détaillé) : la face du vecteur était invalide et le
  V-carving du dragon vectorisé finissait en « Échec » (2 669 commandes, parcours incomplet). Les contours recoupés
  sont maintenant resimplifiés plus finement (au pire gardés tels que tracés) : faces valides, V-carving calculé.
- **Relief depuis une image : profondeur par IA**. Troisième choix « Hauteur d'après » : un modèle Depth Anything V2
  Small (licence Apache 2.0, format ONNX) estime la profondeur de l'image (proche = haut), le volume d'une photo ou
  d'une illustration ; une part des niveaux de gris y creuse les traits d'un dessin. Rien n'est installé d'office :
  le bouton « Télécharger le modèle d'IA » demande l'accord, puis place onnxruntime 1.20.1 (pip, sans dépendances) et
  le modèle (99 Mo) dans `%LOCALAPPDATA%\CAM2027\depth` (ou `CAM2027_DEPTH_DIR`), hors du Python de FreeCAD. Calcul
  sur l'ordinateur, aucune image envoyée : 0,2 s pour l'image, 35 s pour le relief du dragon à 400 points.
- **Relief depuis une image : formes gonflées** (dessins au trait, logos, silhouettes). Un dessin n'est pas une carte
  de profondeur : en niveau de gris, ses traits donnaient des creux et bosses partout (dragon de l'utilisateur). Choix
  « Hauteur d'après » : niveau de gris (cartes de profondeur, comme avant) ou formes gonflées — les formes sombres (ou
  claires) deviennent des dômes arrondis sur une largeur donnée depuis leur bord réel, plats au-delà (comme « Créer
  une forme > arrondi » d'Aspire), avec une part des gris en option. Image analysée jusqu'à 1 600 px, puis ramenée à
  la grille ; dragon 1024 px à 400 points : 56 s, solide valide. Le relief s'affiche ombré sans arêtes (les bords des
  milliers de tuiles cachaient le relief sous un quadrillage).
- **Icônes des barres d'outils refaites** : une icône par commande (55, thèmes sombre et clair), au trait comme la
  direction « Atelier », en deux tons : la couleur du texte pour la pièce ou le support, la couleur d'accent pour ce
  que fait la commande (la fraise, la flèche, le résultat). Avant, plusieurs commandes partageaient « poche »,
  « perçage » ou « contour » (texte, rectangle, décalage… dans la barre Dessin). Les icônes de FreeCAD gardées dans le
  logiciel (ouvrir, enregistrer, annuler, rétablir, recalculer, cadrages, vues) prennent le même style. Barre CAM2027
  regroupée par étape (projet | brut, outils, machine | opérations | simulation | export) ; bouton « Style de
  représentation » retiré de la barre (reste dans Affichage). Les icônes suivent le fond réel des barres (le thème
  des panneaux CAM2027 peut être clair dans une fenêtre sombre) et changent avec le thème. Générées par
  `scripts/make-command-icons.py`.
- **[C1]** Motif (Usiner > Motif, habillage « motif ») : avec les réglages par défaut (pas de 50 mm), la copie
  d'un contour recoupait la pièce (entaille de 45 mm sur le chauffage Vz330, 4 mm sur le plateau). Le pas proposé
  vaut maintenant l'emprise de la coupe plus un diamètre de fraise (chauffage : 330,6 mm ; plateau : 232,1 mm), et
  le motif est refusé avec la raison quand deux copies se recouvrent (la fraise d'une copie à moins d'un diamètre
  de celle d'une autre : copies intercalées admises) ou quand une copie sort du brut plus que l'original
  (`patterns.check_copies`). Brut par défaut : refus « la copie 2 sort du brut » ; brut agrandi : aucune entaille
  ajoutée par le motif. Deux tests existants ajustés (copie qui recoupait un fond, copies hors du brut).
- **[C1]** Palpage de l'origine : le parcours changeait à la réouverture du projet (coin : 29 commandes, 28 après
  enregistrement). FreeCAD relit le parcours enregistré comme du G-code et y efface `G21` ; le libellé « Palper
  l'origine (coin) » donnait aussi un commentaire à parenthèses imbriquées, relu autrement. L'opération ne porte
  plus `G21` (le postprocesseur l'écrit en tête du programme) et s'appelle « Palper l'origine : coin ».
- **[C1]** Hélice sans sélection refusée (disque WobbleRing, plateau STL, fraise de 6 mm) : au lieu du message
  générique « aucun parcours sur la pièce entière », Ajouter une opération dit « trous plus petits que la fraise
  de 6 mm (plus grand : 4,5 mm) » ou, sur un maillage STL, qu'aucun trou rond vertical n'existe
  (`commands.helix_refusal`, trous vus par FreeCAD).
- **[C1]** Éditeur d'opération : la case « Dogbones » n'est plus proposée pour l'ébauche adaptative, où l'ajout
  est toujours refusé (os dans les parois) ; la case suit la règle du refus (`dressups.dogbone_possible`) et reste
  pour les contours et les poches (refusée en zigzag avec un message clair).
- **[C1]** Entrées / sorties : le fournisseur de vue de FreeCAD ouvrait sa page de tâches dès la création de
  l'habillage (dans la transaction de l'éditeur CAM2027) et ne gardait pas la page ouverte : après réouverture du
  projet, le double-clic dans l'arbre donnait une page qu'on ne pouvait pas annuler par programme (audit B3 :
  « no task page »). Fournisseur de vue CAM2027 (`leads.ViewProviderLeads`) : page de FreeCAD au double-clic
  seulement, avant comme après réouverture. Scénarios `c1-leads-task-page`, `c1-dogbone-editor`,
  `c1-helix-message`.
- **[C2]** **Interface vivante pendant les calculs** : pendant toute action longue (ajout d'opération, recalcul,
  contrôle matière, export, imbrication, rotatif, perçage, incrustation, import...), une horloge rend la main à
  l'interface toutes les 0,1 s, quel que soit le code Python qui calcule (FreeCAD ou CAM2027), avec la fenêtre de
  progression et « Arrêter le calcul » partout (le contrôle matière et l'export n'en avaient pas). Sonde d'horloge
  Qt sur le plateau `bitTray3030+v7` (pire pause) : contrôle matière 2,35 → 0,21 s, export 0,78 → 0,23 s,
  imbrication 1,34 → 0,20 s, rotatif 1,12 → 0,29 s, incrustation 1,24 → 0,17 s, perçage 0,79 → 0,22 s, ajout
  d'une poche 2,30 → 0,78-0,94 s (reste un seul appel d'OpenCascade, `getEnvelope`, voir LIMITS). Le maillage
  d'affichage du brut simulé (2 appels C++ d'un tenant, 2,9 s) est construit dans un processus (même maillage,
  vérifié point à point). Le panneau Projet n'est plus rafraîchi à chaque rendu
  de main (0,5 s par rafraîchissement à 21 000 commandes) mais une fois à la fin, horloge encore active : durées
  des commandes inchangées, contour 0,53 → 0,33 s. « Brut et montage » : 1,19 → 0,14 s. Restent, documentés
  (LIMITS) et reconnus par la sonde : l'enveloppe de la poche 3D (un appel OpenCascade, 0,7-1,1 s) et l'import d'un
  STL (0,6-1,3 s).
- **[C2]** **« Arrêter le calcul »** : 5,8 s après le clic sur le plateau (seule l'adaptative s'arrêtait, et le
  recalcul qui suivait l'arrêt refaisait tout hors de la fenêtre de progression) → 0,5 s ; contrôle matière 0,2 s.
  Les opérations arrêtées gardent un parcours incomplet et ne sont plus recalculées en cachette ; « Recalculer »
  les reprend.
- **[C2]** Contrôle matière : le **dépassement voulu des dogbones** (0,75 mm sur la plaque des tests, fraise de 6)
  était compté comme une entaille. Les os (aller-retour du coin à la pointe dans le parcours d'un habillage
  `DogboneII`) sont reconnus : leur zone est exclue des entailles et le rapport donne le dépassement à part
  (« Dépassement voulu des dogbones (pas compté comme entaille) : jusqu'à 0,75 mm, 72 os ») ; une vraie entaille
  le long des parois reste vue.
- **[C2]** Contrôle des **brides exact** : chaque tronçon de l'assemblage (cylindre au-dessus de la pointe) est
  comparé à chaque bride sur la portion du mouvement où il est à sa hauteur, par la plus courte distance du
  segment à la bride vue de dessus (avant : un point tous les 1 mm, coin d'une bride ou plongée en biais manqués :
  0,17 mm de pénétration manqués dans le test). La pénétration donnée est la plus grande du mouvement (avant : celle
  du premier point, 0,022 mm au lieu de 0,749 mm sur le plateau). Plateau avec 2 brides : mêmes événements, contrôle
  complet 1,89 → 1,15 s.
- **[C2]** Contrôle matière : **toutes les colonnes signalées sont vérifiées en 3D** (avant : les 4 000 plus
  profondes, les suivantes gardaient la hauteur de paroi comme entaille). Plateau avec une poche 0,5 mm trop large
  (10 194 colonnes) : entaille annoncée 25,2 mm → 0,500 mm (la vraie). Calcul vectorisé par paires (triangle,
  colonne) sur une grille, portées croissantes : mêmes valeurs que la boucle colonne par colonne (écart < 1e-9),
  vérification 1,4-1,6 → 0,3 s, contrôle complet 2,5 → 1,4 s.
- **[C2]** Statistiques des parcours (panneau Projet) : le cache plein (64 parcours) était vidé en entier, et le
  rafraîchissement suivant relisait tous les parcours hors de la fenêtre de progression (0,5 s pour 21 000
  commandes, vu en fin de longue session) ; seule la plus ancienne entrée part maintenant.
- **[C3]** Reprise des angles : la chute de la boule (OpenCamLib) indexait le modèle triangulé pour **chaque**
  passe (`setSTL` reconstruit l'arbre des triangles : 68 des 76 s sur le chauffage Vz330, 178 passes). Un seul
  calculateur pour toutes les passes, mêmes points. Avec le filtre en fils : chauffage 84–94 s → 8 s, plateau
  58 s → 13–21 s, plaque des tests 42 s → 4,6 s, disque 22 s → 3 s ; G-code identique octet pour octet,
  entaille 0, au plus 0,44 Go de plus que FreeCAD au repos.
- **[C3]** Reprise des angles plus rapide, parcours identique (G-code octet pour octet sur la plaque des tests,
  le disque WobbleX, le plateau et le chauffage, 2 répétitions, entaille 0) : le filtre de la boule de référence
  traite ensemble les deux lignes symétriques du noyau et se répartit sur 8 fils (`scipy.ndimage` rend le GIL).
  Plaque 42,1 → 4,8 s, disque 22,0 → 3,5 s, plateau 57,9 → 41,0 s ; filtre du chauffage 14 → 1,3 s.
- **[C3]** Relief depuis une image : la surface du dessus (la même B-spline par les points de la grille) est
  découpée en tuiles d'environ 8 × 8 points. OpenCascade triangulait la grande face d'un seul tenant en un temps
  et une mémoire bien plus que proportionnels : à l'écart de la finition 3D (tolérance du job / 4), 23 s et
  3,1 Go pour le relief 80 × 60 du test (`test_relief_from_image` culminait à 6,0 Go), plus de 6 Go pour un
  disque à bord franc. Maintenant 0,3 s et 0,25 Go ; le test passe à 3,5 Go (dont 3 Go réservés sans être utilisés par
  OpenBLAS au chargement de numpy, un tampon par cœur) en 19 s au lieu de 29. Hauteurs identiques à 10⁻¹⁴ mm près ; le volume
  calculé suit maintenant celui du maillage (l'intégration d'une seule grande face se trompait de 0,13 %).
  Tests `test_jour4_c3`.
- **[C4]** Imbrication : **sens du fil** par pièce (libre, le long de X : 0 / 180°, le long de Y : 90 / 270° ; le fil
  du panneau suit X) et **pièces gardées ensemble** (même nom de groupe : placées comme une seule pièce, une
  incrustation reste dans son cadre), en forme réelle comme en rectangles ; colonnes « Fil » et « Gardés
  ensemble » du dialogue Imbriquer, réglages gardés sur les dessins (`nesting.units`, `nesting.set_nest_options`).
- **[C4]** Dessin vectoriel **paramétrique** : Dessin > Rectangle (coins arrondis, rotation), Cercle, Polygone ; le
  texte (et ces formes) reste modifiable après coup (Dessin > Modifier le vecteur, ou double-clic) : le vecteur, sa
  face et les clones du job suivent, les opérations qui l'usinent reprennent toutes ses faces et sont recalculées
  (texte « AB » poché changé en « ABH » : le H est vidé, aussi après enregistrement et réouverture). Dessin >
  Modifier les nœuds : déplacer / supprimer les nœuds d'une forme à côtés droits. Un rectangle dessiné avant le
  panneau ne reçoit plus une seconde face figée (`sheet.make_faces`).
- **[C4]** Usinage rotatif : option **« Parois radiales »** pour la poche et le contour enroulés (fraise plate) :
  X, Y, Z et A ensemble, la fraise décalée en Y d'un rayon d'outil le long de la normale à la paroi après avoir
  tourné A jusqu'au contact ; son flanc reste dans le plan radial de la paroi. Poche R20 → R17 en une passe, fraise
  3 mm : paroi à 0,262 mm du plan radial en haut sans l'option, **0,004 mm** avec (`rotary.gcode_lines`, G93 à la
  vitesse réelle de la pointe). Cochée par défaut pour une nouvelle opération ; les projets existants gardent
  leur parcours.
- **[C4]** **Contrôle matière 4e axe** : sur un brut rond, « Contrôle matière et collisions » simule toutes les
  opérations (enroulées, parois radiales, indexées, 3 axes) sur une carte de rayon autour de l'axe A
  (`project/sim_rotary.py`) au lieu de refuser ; brut simulé et entailles affichés autour de l'axe. Poche à parois
  radiales : aucune entaille, volume enlevé à 0,4 % du volume de la poche ; poche descendue de 0,4 mm de trop :
  entaille de 0,40 mm signalée.
- **[C5]** **Essais machine** préparés et validés sans machine : `tests/machine_trials/build.py` (FreeCADCmd 1.1.4,
  ~7 min) génère 9 projets et 10 G-code GRBL dans une planche de bois tendre 200 × 150 × 18 (palpage du coin,
  poche, poche à deux profondeurs, perçage, ébauche et finition 3D d'un dôme, V-carving d'un texte, contour avec
  attaches et entrée en arc, recto-verso avec goujons), un outil par fichier, chacun avec sa fiche (cotes au pied
  à coulisse : valeur attendue et valeur simulée sur la matière à 0,05 mm, toutes dans la tolérance). Guide
  `docs/cam2027/ESSAIS-MACHINE.md` : ordre, montage, origine, vitesses de départ, `$C` et marche à vide,
  critères de réussite, que faire en cas d'écart.
- **[C5]** **Passage dans un interpréteur GRBL 1.1** : `tests/machine_trials/validate.py` envoie chaque fichier
  ligne par ligne (ok / error) au simulateur GRBL 1.1h de cncjs, lu sans modification avec une horloge simulée
  (`grbl_check.js`, < 1 s pour les 10 fichiers), plus les règles de GRBL que le simulateur n'applique pas
  (commentaires, codes et lettres, groupes modaux, mots répétés ou inutilisés, 80 caractères). Les 10 fichiers :
  0 `error:`, 0 `ALARM`, chaque position de fin de mouvement, la position finale et l'enveloppe identiques au
  parcours CAM2027 (avant postprocesseur) à 0,0005 mm. Test `test_jour4_c5` (ignoré sans Node).
- **[C5]** Défauts constatés pendant la préparation (non corrigés, hors zone C5, prouvés par des tests
  `expectedFailure`) : poche avec les réglages initiaux (motif zigzag de FreeCAD, sans passe de paroi) : festons
  de ~0,5 mm sur les parois, poche 40 × 30 à 39,55 mm (les essais utilisent « zigzag + contour ») ; ébauche 3D
  « pièce entière » d'un relief dans une cuvette fermée au ras du brut : aucun mouvement de coupe, sans message
  (le dôme des essais est dans une cuvette ouverte sur un chant, limitée à une zone).

- **[B1]** Finition 3D et Z constant sur une pièce à **plusieurs corps** : FreeCAD calculait chaque corps contre
  lui seul (modèle OpenCamLib d'un corps) ; sur le socle du chauffage Vz330 la boule descendait dans la cavité à
  travers le couvercle posé dessus (entaille de 41,1 mm en finition 3D, 40,0 mm en Z constant, centre de la boule
  dans le solide du couvercle). Chaque corps est maintenant calculé contre tous les corps du job, et les corps
  usinés entiers ne font qu'une zone (le couvercle n'est plus balayé deux fois) : finition 3D 145 378 → 94 333
  commandes, Z constant 252 165 → 129 291, entaille 0 (`operations.patch_surface_models`).
- **[B1]** Géométrie automatique des poches et de l'adaptative sur une pièce à plusieurs corps : un fond n'était
  écarté que si la matière de **son** corps le recouvrait ; le fond de la cavité d'un socle fermée par un couvercle
  (autre corps) était choisi et vidé à travers le couvercle. La matière de tous les corps du job compte maintenant
  (`operations.pocket_floor_faces(..., others)`).
- **[B1]** Finition 3D plus rapide, parcours identique (même G-code octet pour octet) : la simplification des lignes
  de FreeCAD (Douglas-Peucker, 13 millions d'appels Python sur le chauffage) calcule les longues plages avec
  numpy, et les fonctions de motif (lignes, zigzag, cercles, spirale) lisent la liste des arêtes une fois au lieu
  de la reconstruire à chaque arête. Plateau `bitTray3030+v7` : 23,0 / 25,5 s → 11,0 / 12,1 s ; chauffage :
  ≈ −3 % (OpenCamLib, déjà parallèle sur tous les cœurs, domine).
- **[B1]** Z constant : les niveaux (carte des points hauts et bas, contours, commandes : Python pur de FreeCAD, un
  niveau après l'autre) sont calculés dans des processus par le même code de FreeCAD (`project/parallel_waterline.py`,
  `CAM2027_PARALLEL_WATERLINE=0` pour le désactiver), même G-code. Chauffage : 15,3 / 14,9 s → 9,1 / 9,1 s ;
  plateau : 5,7 / 5,7 s → 5,0 / 4,6 s.
- **[B1]** Poche 2D et adaptative sur des fonds choisis automatiquement : la réunion des fonds de FreeCAD
  (`Path.Geom.combineHorizontalFaces`) fusionnait les extrusions une à une (coût quadratique) ; une seule
  découpe à outils multiples donne la même région (copie gardée par empreinte SHA-1, `patch_combine_faces`).
  Plateau, poche 2D : 13,0 / 14,4 s → 8,4 / 8,6 s, même G-code ; adaptative : 14,3 / 11,0 s → 8,4 / 4,6 s, même
  volume enlevé (607,0 cm³), commandes dans la dispersion habituelle de l'adaptative.
- **[B1]** Poche 2D sur de nombreux fonds : FreeCAD découpe les niveaux de chaque fond l'un après l'autre (un
  `_buildPathArea` par fond) ; ils sont maintenant découpés pour tous les fonds dans des processus juste avant,
  avec les mêmes réglages, et repris seulement si la zone est exactement celle préparée
  (`parallel_pocket.precompute_face_sections`, `CAM2027_PARALLEL_POCKET=0` pour le désactiver). Plateau :
  6,5 / 6,7 s → 2,5 / 2,5 s, même G-code.
- **[B1]** Finition 3D et Z constant : le modèle OpenCamLib de tous les corps et le balayage du Z constant ne
  restent plus en mémoire après le calcul.
- **[B1]** Attaches ajoutées sur un habillage pas encore recalculé (rampe ou dogbones ajoutés juste avant par
  script ; l'éditeur ajoute les attaches en premier) ou sur une opération sans parcours : FreeCAD lisait un
  parcours vide et l'erreur brute « list index out of range » remontait. L'habillage du dessous est recalculé
  d'abord ; sans aucun mouvement de coupe, un message clair (`dressups.add_dressup`).
- **[B1]** Poches et surfaçage sous FreeCAD 1.1 : le motif de vidage (`OffsetPattern`) y est renommé
  `ClearingPattern` ; il n'était plus ni proposé dans l'éditeur ni appliqué (paramètre ignoré). Les deux noms sont
  maintenant connus (`operations.STRATEGIES`, `paramspec`).
- **[B1]** Dogbones : FreeCAD règle le côté des os pour un contour (`Side` / `Direction`) ; sur une poche au motif
  Décalage en opposition, aucun os n'était posé : le côté suit maintenant le sens de coupe. En zigzag (motif par
  défaut de la poche 3D) et zigzag + décalage, et sur l'adaptative, FreeCAD plante des os aux demi-tours des passes
  et aux coudes des trochoïdes, dans les parois quel que soit le côté (2,75 à 5 mm sur la plaque des tests, 26 mm
  de haut et 3,5 mm de côté sur le plateau `bitTray3030+v7`) : refus avec un message qui dit quel motif choisir.
  Le dépassement voulu d'un os (0,88 mm dans un angle droit, fraise de 6 mm) est dit dans les limites.

- **[B2]** **Contrôle matière, fraises torique et conique sur une pente** : le dessous de la fraise était pris au
  point du segment le plus proche de la colonne, ce qui laissait jusqu'au dénivelé d'un morceau découpé (0,05 mm)
  de matière en trop : des entailles de 0,02 à 0,05 mm (au-delà de la tolérance) n'étaient jamais vues sur les
  rampes, hélices et pentes. Minimum exact sur la plage où le disque couvre la colonne (fonction convexe, section
  dorée) : la carte = la fraise posée tous les 2 µm à 0,005 mm près (avant : 0,050 mm). Fraises plate et boule
  inchangées (déjà exactes).
- **[B2]** **Contrôle matière, dessus de la pièce sur les faces courbes** : la pièce était triangulée à 0,05 mm de
  flèche, plus que la tolérance d'entaille (0,02 mm) : facettes 0,045 mm au-dessus du fond d'un bol (fausses
  entailles possibles) et 0,024 mm sous un dôme (entailles manquées). Triangulation à 0,01 mm
  (`sim.MODEL_DEFLECTION`) : écart au dessus exact de 0,011 mm au plus sur le bol et le dôme de test.
- **[B2]** **Contrôle matière, fraise sous un surplomb** : la vérification 3D des entailles déclarait « rien » quand
  le point coupé est hors de la pièce sous un surplomb, alors qu'une fraise verticale ne peut y être sans que son
  corps traverse le surplomb (entaille manquée). La pénétration est maintenant prise au milieu de la première
  traversée de la pièce au-dessus du point. C'est le cas de la finition 3D du chauffage (2 corps) : boule de 6 mm
  à Z 3,9 sous le corps du dessus (pièce pleine de 0 à 3,9 et de 40 à 45 en X 69 Y 18,75) ; l'entaille de 41 mm
  signalée vient des colonnes non vérifiées en 3D (182 258 candidates, 4 000 vérifiées) et est réelle.
- **[B2]** **Contrôle matière plus rapide sur les pièces STEP** : dessus de la pièce rastérisé par colonnes
  (intervalle exact du triangle dans chaque colonne, puis seulement les cellules dedans) au lieu de la boîte entière
  de chaque triangle. Chauffage (71 000 triangles à 0,01 mm, 5 hauteurs pour la tolérance latérale) : 4,7-5,7 s
  → 1,4-1,6 s, mêmes cellules, écart 5·10⁻¹⁰ mm ; contrôle de la finition 3D 13,9-16,6 s → 10,7-11,0 s, même
  entaille, même volume. Plateau STL (3 668 grands triangles) inchangé (0,33 / 0,36 s).
- **[B2]** **Collisions de la queue et du porte-outil le long des rampes** : la hauteur de la pointe était prise au
  point du segment le plus proche de chaque colonne, alors que le disque de la queue ou du porte-outil couvre la
  colonne aussi plus bas sur la rampe (sous-estimation jusqu'à rayon × pente, ≈ 0,7 mm pour un porte-outil Ø28
  sur une rampe à 3°) : collisions manquées. Hauteur prise au plus bas de la plage couverte (dessous d'un
  cylindre balayé, exact). Queue Ø6 à côté d'une rampe à 26,6° : dépassement 0,224 mm vu (avant : -0,375).
- **[B2]** **Contrôle matière plus rapide sur les ébauches à la fraise plate** : le remplissage par colonnes d'un
  niveau calculait des tableaux (segments × largeur du plus long segment du niveau) ; un seul long segment faisait
  calculer sa largeur aux 20 000 autres. Paires (segment, colonne) à plat, mêmes formules : carte identique bit à
  bit. Ébauche 3D du chauffage (344 573 commandes) : remplissage 8,5-8,7 s → 0,6-0,8 s, contrôle 16,6 s → 7,7-9,5 s.
- **[B2]** **Contrôle matière plus rapide à Z constant avec une fraise boule** : segments horizontaux d'une boule
  sans les tableaux de la formule de pente (même résultat avec dz = 0). Z constant du plateau (232 212 commandes) :
  13,4-13,9 s → 11,3-11,4 s, carte identique bit à bit.
- **[B2]** **Rapport du contrôle matière quand rien n'est simulé** (toutes les opérations sur l'axe A, palpage seul,
  outils inconnus) : il annonçait « aucune entaille trouvée sur le dessus de la pièce ». Il dit maintenant « aucune
  opération simulée : entailles non contrôlées ».
- **[B2]** **Reprise de matière après un perçage en cycles** : le brut restant simulait les opérations précédentes
  sans développer les cycles de perçage (G81, G83… ignorés), contrairement au contrôle matière : les trous percés
  restaient pleins dans le brut de la reprise. Cycles développés en mouvements équivalents (`holes.expand_cycles`).
- **[B2]** **Contrôle matière plus rapide à Z constant avec une fraise boule** (suite) : segments horizontaux d'une
  boule regroupés par hauteur et évalués sur leurs seules capsules (intervalle exact par colonne, comme la fraise
  plate) au lieu de fenêtres communes. Z constant du plateau : balayage 5,5-6,2 s → 4,1-4,7 s, contrôle
  11,5-13,7 s → 10,1-12,2 s, carte identique bit à bit (et cellule pour cellule sur 5 parcours aléatoires).
- **[B2]** **Pré-contrôle de la queue et du porte-outil plus rapide pour toutes les fraises** : le remplissage par
  colonnes des segments horizontaux n'était utilisé qu'avec une fraise plate, alors que la queue et le
  porte-outil sont des disques plats quel que soit le profil. Z constant du plateau (boule) : pré-contrôle
  2,3-2,9 s → 0,17-0,20 s, contrôle 11,0-12,6 s → 8,1-9,5 s, mêmes événements.
- **[B2]** **Pré-contrôle des rapides plus rapide** : un rapide dont la pointe reste au-dessus de la plus haute
  matière de sa fenêtre (moins la tolérance) est écarté sans calcul (le dessous de la fraise n'est jamais sous la
  pointe). Z constant du plateau : 2,9-3,1 s → 1,0 s, contrôle 11,8-12,0 s → 9,7-9,8 s (sous profileur) ; ébauche
  3D du chauffage : 4,4-6,5 s → 2,3-2,6 s. Cartes identiques bit à bit, mêmes événements.
- **[B2]** **Mémoire du dessus de pièce bornée** : la rastérisation par colonnes développait toutes les cellules d'un
  paquet de 20 000 triangles d'un coup (grands triangles plans sur une grille fine : 257 Mo pour une boîte sur
  2 M cellules) ; paquets d'au plus 1,5 M cellules comme avant : 154 Mo (199 Mo à `dcb2373`), même carte.
- **[B3]** Correctif : **double-clic sur une opération dans l'arbre** : la page de tâches FreeCAD s'ouvrait à moitié
  puis ne se fermait plus (Annuler et OK levaient `'NoneType' object has no attribute 'resetEditVisibility'`,
  transaction laissée ouverte) : le job créé par CAM2027 n'avait pas le fournisseur de vue de l'atelier CAM. Il
  l'a maintenant (`project.attach_job_view`, posé aussi à l'activation d'un projet enregistré avant). Une fois la
  page réparée, **Annuler supprimait l'opération** (fournisseur de vue resté « en cours de création ») : corrigé.
  Scénario `b3-tree-edit`.
- **[B3]** Correctif : pages de tâches des finitions CAM2027 (crête constante, plats, angles) : aucune page au
  double-clic (filtre de sélection inconnu de FreeCAD, `KeyError`), et après réouverture du projet dans une
  nouvelle session page introuvable (`TaskPanelOpPage` créée seulement à l'ajout d'une opération). Enregistrées au
  démarrage de l'atelier (`commands.register_task_pages`). Scénario `b3-reopen` (11 stratégies, enregistrement,
  réouverture, page de chaque opération, parcours identiques après recalcul).
- **[B3]** Correctif : **Annuler** sur la page de tâches FreeCAD d'une opération (double-clic dans l'arbre) figeait
  l'interface le temps de recalculer tout le parcours alors que rien n'avait changé (l'ouverture de la page marque
  l'opération « à recalculer ») : 47,2 s pour une reprise des angles, 5,3 s pour une crête constante ; maintenant
  immédiat (`commands.patch_task_panel_cancel`). OK recalcule toujours, comme dans FreeCAD.
- **[B3]** Correctif : **fuite des dialogues** : chaque dialogue fermé restait en mémoire (enfant de la fenêtre
  principale), 150 après 50 ajouts d'opérations ; détruits à la fermeture (`qt.dispose`, éditeur d'opération).
  Scénario `b3-long-session` (50 opérations ajoutées, renommées, dupliquées, supprimées, puis 20 Ctrl+Z).
- **[B3]** Correctif : **« Modifier »** du panneau Projet sur une opération générée par sa commande (angles vifs du
  V-carving, palpage, Photo V-Carve, moulure, cannelures, texture, prisme) levait une exception (`Base` absente) et
  rien ne s'ouvrait ; l'éditeur s'ouvre (onglet Géométrie sans choix) et nomme la stratégie en clair au lieu de
  l'identifiant interne (`vcarve_corners`, `probe`). Trouvé par l'audit `CAM2027_B3_AUDIT=1` des scénarios.
- **[B3]** Correctif : projet rouvert (dôme, reprise de matière) : le fournisseur de vue du job restait non attaché
  (erreurs `'ViewProvider' object has no attribute 'obj'`) et la page de tâches d'une opération ne s'ouvrait pas ;
  attaché à l'activation du projet. Scénarios `b3-reopen-dome`, `b3-reopen-dome-undo`.
- **[B3]** Correctif : **plantage** en cochant / décochant une opération dans le panneau Projet : la liste était
  reconstruite pendant le signal de l'élément coché, détruit sous Qt (violation d'accès puis corruption du tas,
  au hasard ; pile relevée par `faulthandler` pendant les scénarios). Traité après le signal. Scénario
  `b3-panel-undo` (l'élément coché existe encore au retour du signal).
- **[B3]** Correctif : **Ctrl+Z pendant que l'éditeur d'opération est ouvert** (juste après Ajouter) : l'éditeur
  restait ouvert sur l'opération retirée ; OK affichait « Échec de l'opération : Access violation », Annuler une
  erreur incompréhensible. L'éditeur se ferme quand son opération disparaît. Scénario `b3-undo-while-editing`.
- **[B3]** Correctif (FreeCAD 1.0) : **Ctrl+Z** après Brut et montage, Ajouter une opération ou Dupliquer :
  la fabrique de ToolBit de l'interface 1.0 ouvre et valide sa propre transaction (« Create ToolBit ») au milieu de
  celle de l'action : 2 ou 3 étapes au lieu d'une, et après Brut et montage annulé un objet `Stock` restait dans
  le document ; l'incrustation débordait sur le projet mâle (question d'annulation sur plusieurs documents).
  Fabrique de base pendant l'action (`bridge.plain_toolbit_factory`). Scénario `b3-stock-undo`, audit 1.0.2.
- **[B3]** Rapidité : rafraîchissement du **panneau Projet** à 50 opérations 72 -> 41 ms (médianes de 4 mesures,
  même machine, mêmes états affichés) : le registre des opérations n'est plus relu (JSON) pour chaque ligne et les
  icônes d'état sont gardées en mémoire au lieu d'être relues sur le disque. Le panneau est rafraîchi après chaque
  commande, Ctrl+Z et changement de document.
- **[B3]** Correctif : le **panneau Projet** restait sur l'ancien projet après un changement d'onglet, l'ouverture
  d'un fichier ou la fermeture du document. Scénario `b3-doc-switch`.

- **[B4]** Correctif : **temps d'usinage des opérations rotatives** (G93, temps inverse) faux. L'estimation lisait
  l'avance d'un mouvement G93 (inverse de sa durée) comme une vitesse en mm/s sur la seule longueur X Y Z : rotation
  pure comptée 0 s, autres mouvements faux (11,0 s estimées au lieu de 4,0 s sur le cas d'essai). Chaque mouvement
  G93 compte maintenant pour 1 / F (sans modèle d'accélération) ; test `test_jour3_b4.TestTiming`.
- **[B4]** Correctif : **zones interdites ignorées par les motifs et par « Limiter à une zone »**. Seuls les rapides
  des opérations étaient relevés ; les copies d'un motif (rapides de l'original déplacés) et les liaisons recalculées
  d'une découpe (à la hauteur de dégagement) traversaient une zone plus haute (cas d'essai : rapide à Z 16 dans une
  zone de 30 mm). Les deux habillages relèvent maintenant leurs rapides comme les opérations (rayon de l'outil de
  l'opération de base). La reprise de matière (`rest.py`, même moteur de découpe) n'est pas encore corrigée.
- **[B4]** **Palpage d'un coin intérieur** (poche, butée de montage) : Usiner > Palper l'origine, « coin intérieur »,
  palpeur descendu dans la poche à 10 mm des deux parois ; X puis Y palpés vers les parois (rayon de la bille
  compté), Z non touché, retour au point de départ. Test : programme exécuté par un GRBL simulé contre les parois
  d'une poche, origine exacte aux 4 coins en G10 L20 et en G92 (le coin extérieur, vérifié de la même façon, est
  exact aussi).
- **[B4]** **Finition 3D rotative en spirale** : choix « Motif » du dialogue Usinage rotatif (lignes le long de l'axe
  ou spirale). A tourne sans arrêt pendant que X avance d'un pas par tour (un tour à X constant à chaque bout) :
  une seule passe continue, sans les remontées de fin de ligne ; niveaux d'ébauche parcourus dans un sens puis dans
  l'autre (A ne revient pas en arrière). Refusée avec un message si la course de l'axe A du profil machine ne
  contient pas tous les tours. Test : carte radiale = pièce à ± 0,05 mm, aucune entaille, A croissant, vitesse
  réelle = avance à 2 %, export sans erreur.
- **[B4]** Correctif : **perçage intelligent limité au premier corps du job**. Le dialogue ne cherchait les trous
  que dans `Model.Group[0]` : sur une pièce en plusieurs corps (le chauffage Vz330 de l'utilisateur en a deux),
  les trous des autres corps étaient ignorés sans message. Les trous de tous les corps sont trouvés
  (`holes.find_job_holes`) et chaque opération prend les faces de chaque trou sur son propre corps ; le départ au-dessus
  du brut de l'alésage hélicoïdal vérifie la colonne du trou dans tous les corps.
- **[B4]** Correctif : **entaille de la finition à crête constante (`scallop`) au bord des parois verticales**
  (0,053 mm sur l'ER16 de l'utilisateur, non analysée cette nuit). Ce n'était pas une fausse alerte du contrôle :
  deux points voisins d'une passe (0,1 mm en XY) sont l'un sur l'arête de la paroi (boule posée sur le bord),
  l'autre 16 mm plus bas au pied de la paroi, et la droite qui les relie entre dans l'arête. Une coupe plus raide
  que 2/1 dont le milieu passe sous la hauteur OpenCamLib devient une marche (palier à la plus haute des deux
  hauteurs, puis verticale ; un seul lot OpenCamLib pour toutes). Test : marche de 10 mm, pénétration exacte de la
  boule 0,0125 mm avant, < 0,005 mm après.
- **[B4]** Correctif : **entaille de la finition 3D rotative au bord des parois plus profondes que le rayon de la
  boule** (gorge, poche, épaulement). Même défaut que `scallop` : deux points voisins d'une ligne (0,25 mm) sont l'un
  sur l'arête, l'autre au fond, et la droite qui les relie entre dans l'arête : **0,26 mm** mesurés sur une gorge de
  6 mm avec la boule de 6 (le test de la nuit ne regardait la carte radiale que loin des parois, sur une poche de
  2 mm). Deux points voisins plus écartés en hauteur que 2 fois leur distance sont maintenant reliés par une marche
  (palier à la plus haute des deux hauteurs, puis montée ou descente seule), en lignes comme en spirale.
- **[B4]** Correctif : **finition à crête constante (`scallop`) refusée sur les grandes pièces** (plateau 220 × 220 mm
  de l'utilisateur : « 4 840 801 points de surface, augmentez l'intervalle d'échantillonnage »). La grille ne porte
  que la distance le long de la surface (chaque point des passes est recalculé par OpenCamLib à l'intervalle
  demandé) : au-delà de 4 millions de points, elle grossit jusqu'à pas / 4 au lieu de refuser (correctif préparé
  par S4 cette nuit, non vérifié alors).
- **[B4]** Correctif : **finition des plats à travers un corps posé dessus** (pièce en plusieurs corps). Un plat n'était
  jugé accessible qu'au regard de son propre corps : le dessus d'un corps sous un autre était fini en entier,
  à travers l'autre corps (entaille de **5 mm** sur le chauffage Vz330 de l'utilisateur, 10 mm sur le cas d'essai).
  Les plats de chaque corps sont maintenant privés de l'empreinte, vue de dessus, des autres corps au-dessus d'eux
  (sections aux hauteurs des sommets), puis réduits du rayon de la fraise comme avant.
- **[B4]** Correctif : **perçage intelligent sous un autre corps**. Un trou d'un corps couvert par un autre corps posé
  dessus était proposé : le foret traversait le corps du dessus. Ces trous sont écartés, avec un message dans le
  dialogue (« N trou(s) sous un autre corps de la pièce laissé(s) de côté »).
- **[B4]** Optimisation : **ordre des passes de `scallop`** par un arbre des points de départ (même règle et mêmes
  égalités que la recherche exhaustive d'avant, comparées dans un test). ER16 : 17,0 s → 0,23 s pour l'ordre (calcul
  complet 42–50 s → 25–29 s, mêmes 536 205 commandes, même volume enlevé), disque : 1,7 s → 0,04 s ; ordre identique sur les deux. Sur le plateau (34 000 passes)
  l'ancien ordre ne finissait pas en 25 minutes.
- **[B4]** Garde-fou : **finition à crête constante refusée au-delà de 2,5 millions de points de parcours**, avec un
  message qui dit quoi changer (crête, intervalle, zone). Mesuré : chauffage Vz330 2,2 millions de commandes, calcul
  143 s, sous 6 Go ; plateau 220 × 220 mm à 0,02 mm de crête 4,3 millions, **8,6 Go à 86 s** (arrêté) — refusé
  maintenant après 38 s. Avec la grande grille et l'ordre des passes ci-dessus, le chauffage, qui ne donnait aucun
  résultat cette nuit (plus de 25 min), est calculé.
- **[B4]** Correctif : **le cylindre extérieur d'un tube (entretoise) reconnu comme un trou** par le perçage
  intelligent. Le test « centre vide » tombait dans l'alésage du tube : l'alésage hélicoïdal Ø10 usinait
  l'entretoise (entaille de 2,3 mm sur les quatre entretoises du chauffage Vz330 de l'utilisateur). La matière est
  maintenant cherchée aussi juste à l'intérieur du rayon (8 points à 0,95 R) : seul l'alésage du tube reste un trou.
- **[B4]** Correctif : **trou borgne à fond en pente percé jusqu'à son point le plus bas** (alésage d'entretoise du
  chauffage Vz330 qui débouche sur une surface inclinée : 1,05 mm d'entaille). Le fond utilisé est maintenant le
  point le plus haut du bord du bas (un peu de matière reste du côté bas plutôt qu'une entaille). Chauffage, perçage
  intelligent sur tous les corps : entaille 2,3 → 0 mm, rapides dans la matière 12 → 0 (avec les correctifs
  précédents).
- **[B4]** Optimisation (mémoire) : **reprise des angles (`pencil`) à 6,5 Go**. Le profil de la boule de référence
  (18 mm par défaut) était appliqué à la carte de hauteur en une fois (`grey_dilation` de scipy avec un noyau 2D :
  6,5 Go de pointe sur le disque WobbleRing comme sur le chauffage Vz330 ; arrêté à 6,5 Go sur 1.0.2) ; il l'est
  maintenant ligne par ligne du noyau (résultat identique, comparé dans un test), et la hauteur de pointe de la
  boule de reprise n'est plus calculée deux fois. Disque : 27,5 s → 17,4 s, pointe 6,5 Go → 0,23 Go ; chauffage :
  74,7 s → 65,6 s, 6,5 Go → 0,41 Go ; mêmes commandes (676 et 19 344).
- **[B4]** Optimisation : **imbrication par forme réelle sur un grand panneau** (1220 × 2440, 35 pièces en L et
  rectangles, espacement 5, pas de 15°) : 40,9 s → **6,1 s**, placements identiques. La meilleure position (dessus
  le plus bas, puis le plus à gauche) est lue directement (première colonne libre, première ligne libre) au lieu de
  trier toutes les positions libres à chaque rotation (40,9 → 6,1 s) ; transformées de Fourier sur tous les cœurs
  (`scipy.fft`, 10 % de plus mesurés seuls : 40,9 → 36,5 s).
- **[B4]** Correctif : **prisme sans passe sur FreeCAD 1.0.2** (« Prisme : rien à usiner » dans le scénario
  `s5-decor`, jamais lancé sur 1.0 cette nuit). L'import SVG de 1.0 donne des arêtes B-spline et le décalage vers
  l'extérieur du plat de pointe du V-bit échoue (« Wire is not closed ») ; l'échec était pris pour « plus rien à
  l'intérieur ». Le décalage est repris sur la copie polygonale de la face (0,01 mm) ; rien ne change quand il réussit.
- **[B4]** Correctif : **fiche de préparation PDF sur FreeCAD 1.0.2** — « Échec de l'opération : setPageSize called with
  wrong argument types » (PySide2), et une fois cet appel contourné, une page **blanche** : sous Qt 5 de FreeCAD 1.0,
  `QTextDocument` ne dessine rien dans `QPdfWriter` (vérifié : texte direct par `QPainter` 6,4 Ko, document 1,2 Ko
  vide). La commande refuse maintenant clairement sur 1.0 (la fiche Markdown est écrite à côté du G-code à l'export) ;
  1.1.4 inchangé (PDF de 23 Ko). Scénario `s5-setup-pdf` adapté (refus attendu sur 1.0).
- **[B5]** **Changement d'outil manuel** : le postprocesseur `grbl` met M6 en commentaire (GRBL 1.1 le refuse) et
  le programme enchaînait l'opération suivante avec l'outil précédent (fraise plus grosse = entaille). Chaque
  changement de numéro d'outil devient `M5` + `(Tool change: load Tn, set Z zero again, then resume)` + `M0` (reprise par Départ
  cycle ; CNCjs suspend aussi l'envoi) ; le premier outil est celui de la fiche. Deux outils différents sous le même
  numéro (bibliothèque de démarrage T1..T8 + import Fusion T1..T11) : export refusé, rien ne les distingue dans le
  G-code.
- **[B5]** **Contrôles GRBL 1.1 ajoutés à l'export** (refus) : arcs dont le rayon de fin s'écarte du rayon de début
  au-delà de 0,005 mm et 0,1 % (error:33), rayon R trop petit (error:34), arc sans centre ; avance non définie
  (error:22, y compris juste après G93 -> G94) ; coupe broche arrêtée (avant M3, après M5, S0) ; texte hors mots
  G-code en dehors des commentaires (error:1 / 2) ; ligne de plus de 80 caractères (error:11) ; M7 et M56 absents du
  GRBL standard (M7 accepté si le profil déclare l'arrosage brouillard). Avertissements : broche en marche à la fin,
  pas de M2 / M30. Aucun arc refusé dans les sorties actuelles (contour, hélice, filetage).
- **[B5]** **Commentaires imbriqués** : « Dupliquer » nomme la copie « Contour (copy) », le palpage « Probe the
  origin (corner) » ; le postprocesseur écrivait « (Begin operation: Contour (copy)) », que GRBL et CNCjs ferment à
  la première « ) » (la suite est lue comme du G-code : error:1). Parenthèses intérieures -> crochets.
- **[B5]** **4e axe indexé : collision avant rotation** : le positionnement A remontait à la hauteur de dégagement
  de l'opération lue avant son calcul (`G0 Z5.000` puis `G0 A90` : descente rapide dans le brut, dessus à Z 15).
  Hauteur = le plus grand du dégagement et du rayon balayé par le brut autour de l'axe A + marge du job (barreau
  carré 30 x 30 : Z 26,2) ; recalculée avant calcul, aperçu et export.
- **[B5]** **Enveloppe XYZ** : les mouvements relatifs (palpage G91), G10 / G92 / G28 / G30 / G53 ne comptent plus
  comme positions (un programme palpé était refusé à tort sur la course Z, « Z sous le brut » faux).
- **[B5]** **Fiche de préparation** : opérations désactivées (absentes du G-code) et leurs outils retirés, signalées
  à part ; opération supprimée de l'arbre FreeCAD ignorée ; ordre = ordre du programme ; nombre de pauses M0.
- **[B5]** **Import** : 3MF (lu par le module Mesh de FreeCAD 1.0 et 1.1) ; STL / OBJ vide = message clair au lieu de
  « No shells or compsolids found in shape » ; STEP sans nom de produit nommé d'après le fichier.
- **[B5]** **Bibliothèque d'outils** : import Fusion sans doublon (outil déjà présent ignoré et listé), numéro déjà
  pris renuméroté après le plus grand (rapport), archive tronquée ou corrompue et outil mal formé = message clair (rien
  d'importé à moitié), préréglage défini seulement par Vc ou fz importé dans ce mode, rapport « non validé » retiré ;
  bibliothèque utilisateur illisible mise de côté (`.unreadable-<date>`) au lieu de bloquer toutes les commandes.
- **[B5]** **Optimisation** : analyse du G-code en un seul passage par ligne : 413 000 lignes en 1,52 s contre 2,83 s
  (même analyse) ; avec les nouveaux contrôles, 2,04 s contre 2,40 s au départ du jour 3.
- **[S1]** **Limiter à une zone** (découpe de parcours sans recalcul, Fusion « Toolpath trimming ») : onglet
  « Reprise et zone » de l'éditeur, rectangle ou contour fermé sélectionné, garder dedans ou dehors
  (`project/trim.py`, habillage CAM2027). Les mouvements de coupe sont échantillonnés et coupés au bord (dichotomie),
  les arcs entièrement gardés restent des arcs, les rapides d'origine sont gardés entre deux morceaux continus ;
  ailleurs remontée à la hauteur de dégagement, rapide, descente à la hauteur de sécurité, plongée en avance
  verticale. `Path.Dressup.Boundary` de FreeCAD (booléens avec un solide, différent entre 1.0 et 1.1) n'est pas
  utilisé. Contour de la plaque coupé par un rectangle : aucune coupe au-delà du bord (coupé pile au bord),
  aucun rapide en XY sous la hauteur de sécurité, complément exact en « garder dehors », opération non recalculée.
- **[S1]** **Reprise des angles** (stratégie `pencil`, Fusion « Pencil », fraise boule) : angles intérieurs où une
  boule de référence (diamètre de la finition précédente, 3 fois l'outil par défaut) ne descend pas et où la
  boule de reprise descend plus bas (`project/pencil.py` : carte de hauteur fine de la pièce, profils de boule par
  `scipy.ndimage`, passes = courbes de niveau de la distance au bord de la zone par `contourpy`, hauteurs exactes
  par OpenCamLib sur la pièce triangulée). Pas mesuré le long de la surface (réduit du cosinus de la pente) : une
  boule ne touche un congé qu'en un point, et un pas constant en XY laissait 307 mm³ sur la partie raide des
  congés. Poche à congés R2 finie à la boule Ø8 puis reprise boule Ø2 : matière dans les congés 626 -> 20 mm³
  (-97 %), aucune entaille, 3,5 s ; plateau de test (angles vifs, boule Ø6) : 72 passes, aucune entaille.
- **[S1]** **Finition des zones plates** (stratégie `flat3d`, Fusion « Flat », type Offset, plusieurs
  profondeurs) : faces planes horizontales accessibles par le dessus (dessus de la pièce, fonds de poche dégagés)
  trouvées seules, regroupées par hauteur, une série de passes décalées par hauteur à la hauteur exacte du plat,
  fraise contenue dans la zone, surépaisseurs 0 par défaut (`project/flatfinish.py`, opération Python dérivée de
  `Path.Op.Base`). Les décalages d'OpenCascade étant faux sur les fonds percés à bords B-spline (fond hexagonal
  du disque WobbleRing : 54,9 mm² « réduit » depuis 26,5), contours discrétisés, chaque contour décalé seul et
  résultat refusé s'il sort de la face. Disque WobbleRing, fraise Ø1 : dessus, rainures et logements finis à
  0,00 mm sur la carte de hauteur (grille 0,1 mm, 70 208 / 7 104 / 9 559 colonnes), aucune entaille, calcul
  2,8 s ; Ø2 : logements (anneau de 1,1 mm) signalés trop étroits. Dôme sans plat : rien à faire, refus clair.
- **[S1]** **Reprise de matière depuis les opérations précédentes** (Fusion « Rest machining », source « From
  previous operation(s) », « Ignore stock less than » 0,1 mm par défaut) sur ébauche 3D, adaptative, poche et
  poche 2D : onglet « Reprise et zone » de l'éditeur d'opération. Le brut de départ est la carte de hauteur
  simulée des opérations actives placées avant (`project/rest.py`, `sim.simulate_paths`) ; l'opération est
  calculée normalement, puis un habillage CAM2027 ne garde que les coupes où la fraise rencontre plus de
  « Ignorer moins de » de matière, liaisons recalculées (`project/trim.py`). Disque WobbleRing, ébauche 3D
  Ø6 puis reprise Ø3 : 828 mm³ repris = 7,3 % des 11 327 mm³ de l'ébauche (reprise complète : 828 mm³ aussi),
  1 314 mm de coupe gardés sur 17 431, aucune entaille, aucun rapide dans la matière, 0,5 s de calcul de la
  reprise (rapport affiché dans l'onglet). Plaque à rainure étroite : 220 points de coupe gardés sur 3 380,
  même volume enlevé que la reprise complète.
- **[S2]** **Palper l'origine** (Fusion *Probe WCS*) : Usiner > Palper l'origine ajoute en tête du programme une
  opération de palpage GRBL : surface Z, coin (avant/arrière, gauche/droite : Z, puis X et Y par l'extérieur) ou
  centre de trou (un contact par axe et le diamètre nominal : GRBL n'a pas de variables pour faire la moyenne de
  deux contacts). Déplacements relatifs (G91) tant que l'axe n'est pas connu, `G38.2` avec avance et course,
  origine fixée par `G10 L20 P1..P6` (repère G54..G59 enregistré) ou `G92`, en tenant compte du rayon de la
  bille et de l'épaisseur de la plaque de touche, broche arrêtée (M5). Réglages du palpeur dans le profil
  machine (`probe` : présence, diamètre de bille, plaque, avance, course, numéro d'outil), saisis dans le
  dialogue ; le palpeur apparaît comme un outil dans la fiche. `export.verify` refuse un palpage sur un profil
  sans palpeur, broche en marche, sans avance, ou un `G10` sans L2/L20 et P1..P6, et signale une course plus
  longue que celle du palpeur ; le contrôle matière ne simule pas le palpage. G-code vérifié ligne à ligne en
  test, après le postprocesseur GRBL.
- **[S2]** **Perçage intelligent** (Fusion *Hole Recognition*) : Usiner > Perçage intelligent reconnaît les
  trous verticaux ouverts par le dessus (faces cylindriques regroupées par axe et rayon, tour complet, centre
  vide : diamètre, haut, fond, débouchant ou borgne, chanfrein d'entrée = cône coaxial) et les regroupe par
  taille. Séquence proposée, une opération par étape et par taille, dans l'ordre pointage → perçage → chanfrein →
  filetage : pointage à l'outil en V à 90° (diamètre 0,9 × trou), foret au diamètre à 0,02 mm (G83 au-delà de
  3 D, pas = D ; débouchant : pointe entière sous le fond + 0,5 mm ; borgne : pointe au fond) ou, sans foret,
  alésage hélicoïdal à la plus grosse fraise qui passe, chanfrein par plongée d'un outil en V du même angle
  jusqu'au diamètre du chanfrein, filetage à la fraise à fileter si un filet est choisi pour la taille. Les
  trous sans outil sont signalés. Un alésage hélicoïdal sous le dessus du brut commence au-dessus du brut
  quand la colonne du trou ne contient que du brut (l'hélice de FreeCAD descend sinon en rapide dans le brut
  restant : 10 rapides dans la matière sur le disque WobbleRing, 36 sur le chauffage, 0 maintenant). Un lamage
  posé sur un trou plus petit a un fond (pas « débouchant », vu sur le chauffage). Le contrôle matière simule maintenant les cycles de perçage (G73/G81/G82/G83,
  G98/G99) : ils n'enlevaient rien avant. Plaque de test à 3 diamètres (3 débouchant, 5 borgne, 8 débouchant
  chanfreiné) : 7 opérations, trous au bon diamètre et à la bonne profondeur dans la carte de hauteur, chanfrein
  à 45° à 0,05 mm, aucune entaille.
- **[S2]** **Motifs de parcours** (Aspire *Array Copy Toolpath*, Fusion *Pattern*) : Usiner > Motif copie le
  parcours calculé d'une ou plusieurs opérations en grille (colonnes, lignes, distance entre colonnes / lignes,
  ordre en serpentin) ou en cercle (nombre de copies, centre, angle total ; 360° = tour complet sans doublon).
  Habillage CAM2027 `<op>_DressupPattern` (`project/patterns.py`, même principe que `Path.Dressup.Array` de
  FreeCAD 1.1 : chaque copie transformée par `PathUtils.applyPlacementToPath`, arcs compris), disponible aussi
  sur 1.0 (FreeCAD 1.0 n'a pas cet habillage), toujours au-dessus des autres habillages, remontée à la hauteur de
  dégagement entre deux copies. Plusieurs opérations : « Moins de changements d'outil » (coché par défaut, comme
  Aspire) regroupe les opérations par outil. Plaque de test, poche 20 × 14 répétée 3 × 2 : les 6 poches au fond
  dans la carte de hauteur, rien entre elles, volume = 6 × celui de la poche, aucune entaille, un seul
  changement d'outil dans le G-code ; trois opérations 6 / 3 / 6 mm : ordre 6, 6, 3 (1 changement au lieu de 2).
- **[S2]** **Entrées et sorties en arc** (Fusion : rayon horizontal, angle de balayage, arc vertical) : nouvelle
  case « Entrée et sortie » dans l'onglet « Entrée, sortie et attaches » des contours et rainures (et de la
  passe de profil d'une poche = contour intérieur sur le fond). Type d'entrée / de sortie (arc horizontal, arc
  vertical, droite tangente ou perpendiculaire), rayon, angle de balayage. Habillage `LeadInOut` de FreeCAD,
  encapsulé dans `project/leads.py` (propriétés 1.1 `StyleIn/RadiusIn/AngleIn`, traduites en `StyleOn/Length`
  sur 1.0 ; arc vertical et angle ≠ 90° demandent 1.1). Les entrées restent au-dessus des attaches et de la
  rampe. Contrôle des collisions : chaque mouvement ajouté est vérifié contre la carte de hauteur du dessus de
  la pièce sur la zone des entrées (aucune colonne plus haute que la pointe à moins d'un rayon d'outil ; 1,1 s
  sur le chauffage Vz330, 1 523 commandes) ; sur 1.1, le point de départ est déplacé le long
  du parcours avec recouvrement (`OffsetIn/OffsetOut`) tant qu'un arc toucherait la pièce, sinon refus avec la
  position. La poche en zigzag n'en a pas (arcs dans les parois : entaille de 4,2 mm mesurée). Plaque de test,
  contour R3 : premier mouvement de coupe = arc de R3 tangent au contour à chaque passe, aucune entaille.
- **[S3]** **Comparer et modifier plusieurs opérations** (Usiner > Comparer et modifier des opérations, bouton du
  panneau Projet) : tableau dont les colonnes sont les opérations cochées et les lignes leurs paramètres communs
  (libellés de l'éditeur), lignes différentes en gras, filtre « Différences seulement » ; une valeur saisie dans la
  dernière colonne est écrite sur toutes (registre compris, comme depuis l'éditeur), puis les parcours sont
  recalculés ; une étape d'annulation. Test et scénario : hauteur de dégagement passée à 33 mm sur un contour, une
  adaptative et une poche d'un coup.

- **[S3]** **Imbrication par forme réelle** (défaut de Préparer > Imbriquer) : silhouette de chaque dessin (contours
  extérieurs, trous bouchés) décalée de la moitié de l'espacement (`Part.makeOffset2D`), rotations par pas de 15°
  (ou 90°), grille prudente (toute cellule touchée par la silhouette est occupée) et positions libres trouvées par
  corrélation FFT (numpy) ; la pièce va là où son dessus est le plus bas. Plusieurs panneaux (posés à droite du
  premier, le job prend le premier). Les rectangles englobants restent au choix (« rapide »). Test : 20 pièces en L
  sur 300 × 300 : 20 posées (utilisation 44,4 %) contre 16 en rectangles (35,6 %), soit +25 %, en 5 s, aucune
  silhouette à moins de 5 mm d'une autre.

- **[S3]** **Zones interdites** (« keep-out zones » d'Aspire 12) : Préparer > Zones interdites dessine des boîtes
  (vue de dessus + Z du dessus) ; option « les rapides évitent aussi les brides ». À la fin du calcul de chaque
  opération, un rapide qui passerait au-dessus d'une zone plus bas que son dessus + marge (2 mm par défaut, outil
  compris vu de dessus) monte, traverse et redescend ; le premier déplacement d'une opération (départ inconnu)
  passe au-dessus de toutes les zones. Les coupes ne sont jamais modifiées : une coupe qui entre dans une zone est
  une erreur bloquante à l'export (opération, n° de commande, position). Les zones comptent comme des brides au
  contrôle de collision. Test : bride entre deux poches, rapides au travers avant, aucun après, coupes identiques,
  contrôle des brides « OK ».

- **[S3]** **Usinage recto-verso** (comme le « Double Sided » d'Aspire) : Préparer > Usinage recto-verso crée la
  face B, pièce retournée de 180° autour de X ou de Y par le centre du brut (même brut, même repère G54), dans un
  second job du document ; boutons « Face A / Face B » dans le panneau Projet (ajout, recalcul, aperçu et export
  portent sur la face affichée). Repérage « même coin » ou **goujons** : deux trous percés depuis la face A sur
  l'axe de retournement, à travers le brut et dans le martyr (opération placée en tête de la face A, positions
  par défaut dans la marge, refus hors de l'axe, hors du brut ou dans la pièce). Contrôle matière **enchaîné** : la
  carte de hauteur de la face A retournée sert de brut à la face B. Export : un fichier et une fiche par face
  (`-A.nc`, `-B.nc`), fiche complétée par le retournement, les goujons et l'ordre. Test : plaque à une poche
  ronde de chaque côté, aucune entaille, dessus et dessous finals = pièce à 0,05 mm hors du pied des parois.

- **[S5]** **Prisme** (Aspire « Prism ») : Usiner > Prisme biseaute au V-bit un vecteur fermé depuis son contour
  (profondeur au contour, pente du flanc vers l'intérieur : crête là où les biseaux se rejoignent, dessus plat
  sinon). La pointe suit les décalages intérieurs (angles vifs) à `z = −p + s / tan(α/2)`, plat de pointe
  compris : le flanc du V-bit est exactement le biseau. Rectangle 40 × 20, V-bit 90°, 3 mm : biseau à
  0,05 mm sur la carte simulée, aucune entaille ; profondeur au-delà de la longueur coupante refusée.
- **[S5]** **Texture** (Aspire « Texture Toolpath ») : Usiner > Texture remplit un vecteur fermé de coups de
  gouge courts en rangées décalées (boule ou V-bit), longueur et profondeur tirées au hasard autour des valeurs
  (numéro de motif = graine : même texture à chaque calcul), chaque coup plongeant en arc ; près du bord, un
  coup est coupé là où la fraise ne resterait plus entière dans la zone. Disque R18 au V-bit 60° : rien coupé
  hors du disque (carte simulée à 0,1 mm), jamais plus profond que la profondeur maximale tirée.
- **[S5]** **Moulure et cannelures** (Aspire « Moulding » et « Fluting ») : Usiner > Moulure balaie à la fraise
  boule une section (quart-de-rond, gorge, chanfrein, doucine ; largeur, profondeur, côté) le long d'un vecteur
  du dessin, en passes parallèles au rail au pas latéral demandé, paliers d'ébauche en option ; la hauteur de
  chaque passe est calculée en 2D comme une boule posée sur la section (jamais dessous), la boule débordant
  d'un rayon côté bord pour finir le flanc raide. Usiner > Cannelures suit des vecteurs avec rampes de
  profondeur au début et à la fin (boule ou V-bit). Opérations `Path.Op.Custom` simulées par le contrôle
  matière : quart-de-rond R10 à la boule de 6 mm, section à 0,014 mm sur la carte de hauteur (hors congé de
  pied de R3), aucune entaille.
- **[S5]** **Temps d'usinage avec l'accélération et fiche de préparation en PDF** : nouveau champ
  « Accélération (mm/s²) » du profil machine ; le temps estimé (fiche, section « Estimated machining time »,
  par opération et total) suit un profil de vitesse trapézoïdal par segment avec la limite de vitesse en
  virage du planificateur de GRBL (*junction deviation* 0,01 mm) et un passage avant / arrière. Accélération
  inconnue : 500 mm/s² supposés ; rapides à l'avance maximale XY, sinon 3000 mm/min supposés ; les
  suppositions sont écrites sur la fiche. Exporter > Fiche de préparation (PDF) écrit la fiche en PDF A4
  (`QTextDocument` + `QPdfWriter` de Qt, sans dépendance). Planificateur vectorisé (passes avant / arrière
  en minimums cumulés, identiques à la boucle) : 0,74 s pour 200 000 commandes ; export du plateau
  `bitTray3030+v7.stl` (finition 3D, 69 000 commandes) : 1,96 → 2,14 s (+9 %), estimation 58 min 19 s.
- **[S5]** **Vectorisation d'image et Photo V-Carve** (comme Aspire « Trace Bitmap » et « Photo V-Carving ») :
  Dessin > Vectoriser une image seuille l'image en niveaux de gris (seuil, inversion, tolérance du contour,
  taches ignorées) par *marching squares* au sous-pixel, chaîne les contours fermés (trous gardés) et les
  simplifie (Douglas-Peucker) : un vecteur du dessin, usinable en poche, contour ou V-carving. `potrace`
  n'existe pas dans FreeCAD : contours polygonaux. Usiner > Photo V-Carve grave une photo au V-bit en lignes
  horizontales aller-retour, profondeur = profondeur maximale × sombre (gamma réglable), écart entre lignes
  par défaut = largeur du V-bit à la profondeur maximale ; les zones plus claires que 0,05 mm de profondeur
  sont sautées. Opération `Path.Op.Custom` (avances converties en mm/s comme la gravure enroulée), simulée
  par le contrôle matière.
- **[S5]** **Dessin vectoriel dans l'atelier** (menu et barre d'outils Dessin, dialogues CAM2027, comme les
  outils de dessin d'Aspire) : texte (police TrueType, hauteur, espacement) en ligne droite, sur un arc ou le
  long d'un vecteur ; décalage d'un vecteur fermé (angles ronds ou vifs, formes qui se recouvrent soudées) ;
  union, soustraction, intersection de deux vecteurs ; miroir ; copies circulaires. Géométrie Part de FreeCAD
  (`makeWireString`, moteur de `Draft.ShapeString` ; `makeOffset2D`, moteur de `Draft.make_offset` ;
  booléens Part sur des prismes de 1 mm, ceux des faces planes découpant sans réunir). Les contours de police
  sont des polygones à 0,01 mm (les B-splines des glyphes faisaient échouer le décalage OCC). Un vecteur
  dessiné après le panneau reçoit sa face et ses clones dans le modèle du job. La poche 2D, le V-carving et
  les autres stratégies à faces prennent maintenant **toutes** les faces d'un vecteur (un texte importé ou
  dessiné n'était usiné que sur sa première lettre).
- **[S5]** **Modèles de parcours** (Aspire « Toolpath Templates ») : Usiner > Enregistrer un modèle de parcours
  écrit les opérations du projet 2D (stratégie, outil par nom, préréglage par nom, réglages, calque et nom du
  vecteur ciblé) dans un fichier `.cam2027template` ; Usiner > Appliquer un modèle de parcours les recrée sur
  un autre dessin : vecteurs du même calque (calque Inkscape ou groupe SVG, calque DXF), sinon du même nom,
  puis calcul. Une opération sans cible ou sans outil est rapportée et non créée. Les calques SVG sont lus à
  l'import (propriété `CAM2027Layer` des vecteurs).
- **[S4]** **Projeter sur la pièce** (Usiner > Projeter sur la pièce, `project/projection.py`, comme Fusion
  « Project ») : une gravure, un contour ou un V-carving calculés à plat sont reportés sur la surface 3D,
  chaque point de coupe à `S(x, y) - (Zref - z)` (surface lue par OpenCamLib sous l'axe de l'outil, `Zref` =
  profondeur de départ de l'opération : la profondeur demandée, variable en V-carving, est gardée sous la
  surface) ; pas réduit là où la surface s'écarte de la corde de plus de 0,005 mm ; rapides au-dessus du
  point le plus haut de la pièce. Habillage qui remplace l'opération dans le job, retiré par le même
  dialogue. Texte « S4 » gravé à 0,5 mm au V-bit 90° sur le dôme : chaque point à 0,5 mm sous la surface
  (± 0,01), profondeur mesurée sur la carte de hauteur 0,499 à 0,522 mm le long de tout le texte, rien
  d'enlevé hors de la portée du V-bit.
- **[S4]** **Usinage rotatif continu** (Usiner > Usinage rotatif, `project/rotary.py`) : contour et poche
  enroulés d'un dessin déroulé, la compensation du rayon d'outil faite au rayon de chaque niveau (dessin
  ramené au plan réel `Y × r / R`, décalé, puis redéroulé), et finition 3D rotative comme Fusion « Rotary
  parallel » : une ligne le long de l'axe par angle, pièce tournée à cet angle et hauteur de la pointe par
  OpenCamLib (fraise pointée vers l'axe), niveaux d'ébauche radiaux optionnels. X, Z et A simultanés en G93
  (avance réelle au rayon de coupe), aperçu 3D du trajet réel. Cylindre R20 avec une poche (fond R18) et une
  bosse sphérique, brut R21, boule 6 puis plate 3 : carte radiale déroulée simulée = pièce à ± 0,05 mm (fond
  de poche, cylindre, bosse), aucune entaille, vitesse réelle = avance à 2 %, export vérifié sans erreur ;
  finition 3D 6,7 s, poche 0,2 s.
- **[S4]** **Finition 3D à crête constante, pentu / peu incliné** (stratégie `scallop`, comme Fusion
  « Scallop » et « Steep and Shallow ») : « Hauteur de crête maximale » -> pas 3D déduit du rayon de la boule
  (`2 sqrt(h (2R - h))`, plus la partie plate d'une torique) ; hauteurs de la pointe par OpenCamLib
  (`BatchDropCutter`, comme `surface3d`) sur une grille, passes = courbes de niveau de la distance
  géodésique depuis la limite le long de la surface du centre de l'outil (décalages successifs, pas 3D
  constant), passes ajoutées sur les lignes de crête restées à plus d'un demi-pas, chaque point final
  recalculé par OpenCamLib (aucune hauteur interpolée), liaisons courtes le long de la surface. Mode pentu /
  peu incliné : Z constant au-dessus de l'angle limite (défaut 45°, pas vertical `s sin(angle)`), crête
  constante en dessous, dans la même opération. Dôme, boule 6 mm, crête 0,02 mm : crête mesurée (carte de
  hauteur à 0,05 mm, normale à la sphère) 0,017-0,018 mm sur le dôme, 0,020 mm sur le plat, aucune entaille,
  7,2 s (finition 3D de FreeCAD aux réglages par défaut : 6,4 s). Utilise `scipy` et `contourpy`, fournis
  avec FreeCAD 1.0 et 1.1.
- **Poches à plusieurs profondeurs, chacune jusqu'à son fond** (comme Fusion) : FreeCAD usine des fonds
  sélectionnés ensemble jusqu'au plus haut d'entre eux ; sur le disque WobbleRing, les logements d'écrou
  (141,57) restaient à la hauteur des rainures (142,58). Poche, poche 2D et adaptative : une opération par
  hauteur de fond (« Poche 2D 1 (Z 141.57 mm) »...). Le fond le plus bas comme profondeur finale faisait
  descendre FreeCAD partout (entailles de 1 mm sur le disque, 40 mm sur le chauffage, trouvées par la
  matrice). La poche 2D trouve maintenant les fonds seule, comme la poche. Un fond percé d'un trou
  débouchant est usiné par son contour extérieur (`UseOutline`, le trou reste ouvert : l'anneau de 1,1 mm
  autour du trou n'accepte pas une fraise de 3 mm), jamais quand un îlot de matière y dépasse. Une profondeur
  où la fraise ne passe pas est signalée (« Laissé de côté... »). Un îlot est cherché dans toute la colonne
  au-dessus du trou (un îlot en anneau, vide en son centre, donnait une entaille de 1,6 mm sur le chauffage).
  Disque, fraise de 3 mm : poche 0,21 -> 0,68 cm³, poche 2D refusée -> 0,69 cm³, adaptative 0,15 -> 0,69 cm³ ;
  disque, chauffage, plaque, plateau : aucune entaille.
- **Reste après l'ébauche 3D** (3,2 mm signalé sur le disque) : pas un défaut. Bande de 0,5 mm de
  surépaisseur latérale le long des parois des logements (le contrôle la compte à la hauteur de la paroi),
  rainures de 3,1 mm plus étroites que fraise + surépaisseur, coins des hexagones. Surépaisseurs à 0 : cellules
  à plus de 1 mm 1 262 -> 385 (rainures). Essayé et non gardé : un niveau de plus à la hauteur de chaque face
  plane (« zones plates » de Fusion) : reste moyen 0,658 -> 0,657 mm, calcul 17 s -> 266 s, entaille de 1,7 mm
  (coupe juste au-dessus d'un plat, projection fausse).
- **Ébauche 3D sur une pièce aux nombreuses petites faces** (disque WobbleRing de l'utilisateur, STEP de
  181 faces) : « aucun parcours sur la pièce entière ». Quatre défauts de FreeCAD/OpenCascade, l'un après
  l'autre : projection des faces sur XY en échec (« Wire is not closed », même face par face), contour d'une
  lamelle d'aire nulle introuvable (« EdgeWalker has no edges »), discrétisation d'un fil ouvert qui plante
  (« Access violation »), et une poche aux fils mal orientés dont le « trou » était le bossage voisin :
  l'adaptative vidait le bossage (entaille de 1,5 mm trouvée par le contrôle matière). Corrigé : ombre de
  secours d'une face (polygone de son bord si elle est plane, sinon sa triangulation à 0,01 mm), contour de
  secours, discrétisation arête par arête, poches nettoyées (une face dont l'aire n'est pas « contour moins
  trous » ne garde que son plus petit contour : au pire de la matière reste, jamais d'entaille). Pièce
  entière : 15 000 commandes, 9,0 cm³, aucune entaille, 11 s.
- **Poche trop étroite pour la fraise** : la poche, la poche 2D et l'adaptative sur la pièce entière
  disaient « sélectionnez les faces » ; elles disent maintenant que la fraise est trop grande et la plus
  grande qui passe (5,7 mm sur les logements d'écrou du disque, fraise de 6 mm proposée).
- **Annuler / Rétablir (Ctrl+Z, Ctrl+Y)** : « Annuler » restait grisé, CAM2027 n'ouvrait aucune transaction
  FreeCAD. Chaque action est maintenant une étape d'annulation : import, brut et montage, ajout d'une
  opération, modification dans l'éditeur, activer/désactiver, déplacer, dupliquer, supprimer, fond plat,
  incrustation, gravure enroulée, imbrication, profil machine. Piège de FreeCAD trouvé au passage : la forme
  d'un ToolBit est copiée d'un document temporaire aussitôt fermé ; dans l'interface, les objets créés ensuite
  dans la même transaction n'étaient plus enregistrés (l'opération et son ToolController restaient après
  « Annuler »). La fermeture de ce document attend la fin de la transaction. Un ajout annulé dans l'éditeur
  ne laisse pas d'étape ; « OK » sans modification non plus. Après Annuler, les opérations rétablies restent
  « calculées » (parcours rétablis avec elles) et la liste suit.
- **Surfaçage avec une fraise à surfacer, y compris sur un STL** : le surfaçage refusait la pièce issue d'un
  maillage (« surface 3D », fichier ER16 de l'utilisateur) et proposait une fraise droite. Il usine maintenant
  le dessus du brut jusqu'au haut de la pièce (limite = brut) quand il n'y a pas de face plane du dessus, et la
  pièce entière sélectionnée vaut sans sélection. Types d'outils par stratégie revus d'après l'usage Fusion :
  surfaçage -> fraise à surfacer d'abord (puis fraise droite, torique) ; perçage -> foret (fraise droite
  admise) ; finition 3D -> boule, torique, boule conique, droite ; ébauche 3D -> droite, torique, boule ;
  chanfrein -> fraise à chanfreiner, V-bit, gravure. Au changement de stratégie, l'outil le plus adapté est
  repris (sauf outil choisi par l'utilisateur et compatible).
- **Choix de l'outil comme Fusion** : plus d'« assemblage d'outil » dans l'interface. Dans une opération (ajout,
  éditeur, fond plat, incrustation, gravure enroulée) : « Outil [Sélectionner…] [Éditer…] » et la liste des
  outils déjà utilisés dans le document. « Sélectionner… » ouvre la bibliothèque : tableau (#n - Ø, nom, type,
  rayon de bout, diamètre, longueur de dent), recherche, type, « seulement les outils adaptés à la stratégie »,
  aperçu dynamique et « Nouvel outil… » (type, diamètre, corps, dents, longueurs, rayon, angle, avec aperçu).
  « Éditer… » ouvre l'outil dans la bibliothèque, dont l'onglet « Assemblage » devient « Porte-outil »
  (porte-outil, longueur sous le porte-outil, numéro). En interne chaque outil garde un jeu porte-outil +
  sortie créé automatiquement (contrôle des collisions, numéro d'outil).
- **Une fraise créée dans la bibliothèque est proposée tout de suite** : elle n'apparaissait pas dans
  « Ajouter une opération » (fraise à surfacer de l'utilisateur), pour deux raisons. Une fraise neuve n'avait
  ni préréglage de coupe ni assemblage : elle en reçoit un par défaut (12 000 tr/min, 600 mm/min, à ajuster ;
  numéro libre, premier porte-outil). Et un projet travaille sur une copie de la bibliothèque figée à sa
  création : les outils ajoutés depuis y sont maintenant **ajoutés** à l'ouverture du dialogue (les outils
  déjà présents et les opérations existantes ne changent pas ; un outil identique sous un autre identifiant
  n'est pas dupliqué).
- **Aperçu d'outil dynamique, comme Fusion** : la silhouette (fraise à surfacer large sur un corps fin, V-bit,
  boule...) se redessine à chaque saisie dans la fiche, à l'échelle, sans enregistrer ; cote du diamètre du
  corps (Ds) ; valeur incohérente signalée sous l'aperçu ; titre traduit. Fraise à surfacer : dépouille de 0°
  acceptée (elle était refusée, « demi-angle de cône requis »).
- **Toutes les poches vidées par l'ébauche 3D et l'adaptative** : l'hélice d'entrée de FreeCAD (environ 3/4 de
  la fraise) ne tenait pas dans une poche étroite et la région était sautée (36 alvéoles de 14 x 11,2 mm
  laissées pleines sur le plateau, comparé à Fusion qui entre en hélice dans chacune). Hélice comme Fusion :
  0,95 x le diamètre, puis deux fois plus petite région par région tant qu'elle ne tient pas (jusqu'à 10 % du
  diamètre). Plateau : 0 alvéole oubliée, 618 cm³ enlevés au lieu de 512, 13,6 s, 294 000 commandes (477 000
  avec une hélice fixe de 2 mm). Référence des stratégies de Fusion : notes de session
  `fusion-cam-reference.md` (Autodesk ne publie presque aucune valeur par défaut).
- **Liste des opérations lisible et réordonnable** : quatre colonnes (Opération, État, Outil, Temps) qui
  tiennent dans le dock, stratégie / commandes / Z en infobulle, opération inactive grisée, plus de barre
  bleue devant chaque cellule de la ligne choisie (elles semblaient se chevaucher). Ordre d'usinage par
  **glisser-déposer** des lignes ou **Alt+Haut / Alt+Bas**, en plus de Monter / Descendre.
- **Simulateur** : « Active task dialog found » quand un panneau de tâches était déjà ouvert (simulateur
  précédent, édition d'une opération FreeCAD). Le simulateur précédent est fermé ; un autre panneau n'est
  fermé qu'après confirmation.
- **Poche 3D sur tous les cœurs, interface qui répond** : sur le plateau à 135 alvéoles, la poche passait
  26 s dans les booléens d'OpenCascade, interface figée. La découpe de l'enveloppe des fonds par la pièce et
  les intersections avec les fonds (volume par volume) ainsi que la découpe en niveaux (`Path.Area`, niveau
  par niveau) sont faites dans des processus Python de FreeCAD (`parallel_pocket`) : 26 s -> 6 s, même
  volume à enlever, même parcours que le calcul en série, aucune entaille. Le cercle du plan de travail est
  refait dans chaque processus : relu en BREP, il changeait légèrement les niveaux.
- **Ébauche 3D sur tous les cœurs, interface qui répond** (demande de l'utilisateur : « le logiciel ne
  répond plus » pendant une ébauche 3D). Les régions de chaque niveau (ombre, silhouette, poches : booléens
  OpenCascade) sont préparées dans des processus Python de FreeCAD (`parallel_levels`, formes en BREP) et
  les adaptatives indépendantes des régions y sont calculées aussi (`parallel_adaptive`, le TODO de
  FreeCAD). Plateau 47 s -> 11,8 s, chauffage 52 s -> 19,7 s, mêmes résultats au contrôle matière.
  L'interface est rafraîchie toutes les 0,2 s pendant la préparation, l'attente des processus et la
  finition 3D : plus de « Ne répond pas », « Arrêter le calcul » arrête les processus. Une ombre « maison »
  plus rapide a été essayée puis retirée (entaille de 3,4 mm sur le chauffage, introuvable dans la
  projection de FreeCAD).
- **Fluidité et affichage** : statistiques de parcours mises en cache (le panneau Projet relisait deux fois
  chaque parcours de 350 000 commandes à chaque rafraîchissement) ; brut simulé affiché simplifié au-delà
  de 100 000 triangles (0,01 mm, 10 fois moins) ; gros STL affiché par son maillage, la surface 3D et son
  clone restent masqués (import du casse-noix dans l'interface : 43 s -> 21 s) ; accents des menus gardés quand
  FreeCAD reconstruit la barre (« PrÃ©parer ») ; étapes du panneau Projet sur deux lignes fixes avec « … »
  (elles se chevauchaient dans un dock étroit) ; onglet « Assemblage » de la bibliothèque d'outils (le
  libellé long était tronqué) ; nom de stratégie traduit dans les refus. 86 tests ; matrice de 75 cas
  (5 pièces, 15 stratégies) sans plantage, dépassement ni entaille ; scénarios utilisateur 3 fois de suite
  sans problème.
- **Finition 3D échantillonnée à 0,05 mm par défaut** (0,1 mm laissait 0,07 mm d'entaille sur le casse-noix).
  Mesuré : casse-noix 39,8 -> 43,3 s, sans entaille ; plateau 11,7 -> 18,6 s ; chauffage 35,6 -> 59,7 s ;
  plaque 1,1 -> 1,7 s ; aucune entaille sur ces pièces.
- **Entailles vérifiées en 3D** : la carte de hauteur transformait un contact latéral de 0,05 mm contre une
  paroi raide en entaille de toute la hauteur de la paroi (5,09 puis 1,85 mm signalés sur le casse-noix de
  l'utilisateur, export bloqué). Les colonnes signalées sont maintenant vérifiées sur la pièce triangulée
  (distance du point coupé à la surface, dedans / dehors par parité) et les colonnes du bord de la
  silhouette ne sont plus comptées. Casse-noix : 0,069 mm réels (0,070 mesurés indépendamment, boule-
  maillage) ; plaque à 0,5 mm d'échantillonnage : 0,25 mm réels, toujours bloquant. 85 tests.
- **Contrôle matière et calcul des parcours accélérés** (demande de l'utilisateur : « le simulateur et la
  génération de parcours sont bien trop lents »). Contrôle matière : balayage par paquets vectorisés
  (segments consécutifs sur leur fenêtre commune, limitée en cellules et en gaspillage), formule exacte de
  la fraise plate et de la boule sur les pentes (plus de découpe en morceaux de 0,5 mm), pré-contrôles
  vectorisés de la queue, du porte-outil et des rapides sur l'état d'avant le paquet (repli séquentiel
  exact quand ils signalent quelque chose), dessus de la pièce rastérisé par groupes de triangles et sur
  une copie sans triangulation (une finition 3D en laissait une dix fois plus dense). Mesuré sur les
  pièces de l'utilisateur : finition 3D du plateau 96 s -> 7,9 s, du chauffage 66 s -> 6,4 s, adaptative du
  plateau 21 s -> 12 s, ébauche 3D 24 s -> 19 s et 12-16 s -> 8,5 s (voir TESTS.md). Ébauche 3D (mode « modèle ») : les régions déjà connues ne sont plus comparées par une
  découpe booléenne quand leur boîte ou leur aire l'exclut (73 000 découpes -> 1 100 sur le plateau,
  calcul 78 s -> 47 s). Même résultat (tests d'équivalence paquet / séquentiel, remplissage / fenêtres ; 84 tests).
- **Plantage à la création du brut, 3e cause** : un STL resté maillage (ouvert, ou plus de 200 000 triangles,
  trop gros pour la conversion en solide) passait au job ; le clone FreeCAD d'un maillage n'a pas de forme,
  le brut bouclait jusqu'au débordement de pile. Désormais un tel maillage devient une **surface 3D**
  (faces non cousues : 14 s pour 215 552 triangles, contre 10 min cousu) qui accepte le brut et les finitions
  3D (surface 46 s, Z constant 26 s sur ce fichier, `BoundBox = Stock` imposé : l'enveloppe de FreeCAD sur
  215 000 faces prenait 18 Go) ; les autres stratégies la refusent avec un message. Un maillage ne peut plus
  être la pièce d'un job (refus explicite, FreeCAD 1.0 : conversion impossible, signalé), et le brut de
  FreeCAD ne boucle plus sur une boîte invalide (garde de réentrance). 81 tests.
- **Ébauche 3D et toutes les stratégies vérifiées sur les pièces de l'utilisateur** (matrice stratégies ×
  pièces, chaque case dans son propre CAM2027.exe, `tests/run_strategy_matrix.py`). Ébauche 3D de la pièce
  entière : mode « modèle » de FreeCAD 1.1 (plus de 15 min figé auparavant), calcul arrêtable
  (« Arrêter le calcul »), projection de tranche réparée quand FreeCAD lève « Wire is not closed »,
  liaisons remontées d'une passe (G0 dans la matière) ; sur 1.0.2, refus clair au-delà de 200 faces.
  Finition 3D échantillonnée à 0,1 mm (entaille de 1,45 mm à 0,5). Filetage sans sélection : filet choisi
  d'après les avant-trous, autres trous écartés et listés. Poche / adaptative sans sélection : fonds sous
  un surplomb écartés. Contrôle matière : tolérance de 0,05 mm au droit des parois verticales, trous
  filetés creusés au diamètre majeur, dégagements verticaux et frôlements de moins de 0,01 mm non comptés
  comme rapides dans la matière, filetage dans un trou non percé signalé comme tel. 79 tests.
- **Plantage à la création du brut corrigé** : un fichier importé deux fois donnait, une fois les corps
  fusionnés, une forme vide (0 solide, boîte invalide) ; le brut de FreeCAD (`Stock.execute` /
  `onChanged`) bouclait alors jusqu'au débordement de pile (vidages Windows : violation d'accès dans
  VCRUNTIME140, pile de 1 Mo pleine). Corps en double ignorés, fusion refusée si elle ne donne pas un
  solide plausible, forme vide refusée avant le brut, avertissement à la réimportation d'un fichier.
  Journal de plantage Python permanent (`%APPDATA%\\CAM2027\\v1-1\\crash-python.log`). 74 tests.
- **Fiabilisation de l'interface** (bugs trouvés en test par l'utilisateur) : STL fermé converti en
  solide affiné à l'import (fonds de poche plans retrouvés) ; pièce détectée pour STL et SVG (étape 1,
  Brut et montage) ; import sans projet = projet créé ; assemblage de plusieurs corps fusionné en une
  pièce (sinon chaque contour traversait les autres corps) ; « Ajouter une opération » : seuls les
  outils compatibles avec la stratégie (V-carving -> V-bit…), nom tiré de la stratégie, fonds de poche /
  dessus trouvés sans sélection, toute la pièce (plus seulement le premier objet), aucune opération vide
  créée ; panneau Tâches vide masqué ; contrôle matière / collisions mémorisé dans le document (l'export
  ne le voyait pas) et entailles bloquantes à l'export ; messages du cœur et contrôles d'export traduits
  (`Msg` / `UserError`) ; dialogues : Brut et montage n'affiche que les champs du type choisi (et propose
  bien le panneau pour un dessin seul), profil machine sur deux colonnes (tient en 800 px) avec la vitesse
  de A et les erreurs de saisie nommées, fond plat avec sa profondeur, « T1 - T1 » corrigé, matières
  traduites, outil de gravure proposé pour l'enroulement ; incrustation : marge du mâle selon la fraise
  plate, femelle laissée active ; éditeur fermé avec son document ; attente visible (import, calcul).
  Banc de scénarios `tests/gui_scenarios.py` (19 scénarios, fichiers de l'utilisateur) et
  `tests/test_ui_logic.py` (72 tests).
- **Logo validé** (étape 4.6) : proposition horizontale du dossier d'assets, symbole recadré et
  texte remplacé par « CAM2027 · FAO · USINAGE CNC » ; `scripts/make-branding.py` produit symbole,
  logos clair / sombre, petit logo, écran de démarrage et icône ; `.ico` 16 à 256 px depuis le PNG.
- **Flux 2D avancé** (étape 4.5) : V-carving à **fond plat** (fraise plate à la profondeur limite,
  contour et angles vifs au V-bit) ; **incrustation en V** mâle / femelle (mâle miroir dans un
  nouveau projet, jeux de colle affichés) ; **imbrication** des pièces 2D sur un panneau (rectangles
  englobants, rotation, copies, panneau de cette taille). Vérifiés sur la matière simulée (66 tests).
- **Contrôle de collision** (étape 4.4) : le contrôle matière vérifie aussi la longueur de coupe
  (frottement de la queue), le porte-outil (tronçons de la bibliothèque) et les brides, rapides
  compris, avec l'opération, le n° de commande et la position ; marqueurs rouges ; à l'export,
  collisions bloquantes si les parcours n'ont pas changé, sinon « non vérifiable » ; jamais « OK »
  pour un contrôle non exécuté (sans bride, sans porte-outil, axe A). 62 tests.
- **Simulation d'enlèvement de matière** (étape 4.3) : « Simuler » lance le simulateur CAM de
  FreeCAD réglé (job choisi, opérations sur A exclues et signalées, lecture lancée) ; nouveau
  « Contrôle matière » : carte de hauteur 3 axes comparée à la pièce (volume enlevé, entailles en
  rouge, matière restante, rapides dans la matière), brut simulé affiché. `test_sim.py` (59 tests).
- **4e axe continu : gravure enroulée** (étape 4.2) : un dessin déroulé est gravé autour du brut
  rond, X / Z / A simultanés en temps inverse G93 (F calculé à la longueur réelle), retour G94 ;
  aperçu 3D du trajet réel ; positionnements 3+1 recréés après l'enroulement. Contrôles d'export :
  A en coupe seulement en G93, F sur chaque mouvement G93, pas d'arc en G93, pas de fin en G93,
  vitesse angulaire contre le profil. Test `test_wrapped_4th_axis` (52 tests).
- **Relief depuis une image** (étape 4.1) : PNG / JPG / BMP en niveaux de gris → solide relief
  (largeur, hauteur, épaisseur sous le relief, inversion, lissage, résolution ; longueur selon les
  proportions de l'image), dialogue Préparer > Relief depuis une image (aussi depuis Importer) ;
  usinable par l'ébauche et la finition 3D. Test `test_relief_from_image` (51 tests).
- **Interface propre au logiciel (étape 2)** : dans `CAM2027.exe`, menus réduits au métier
  (Fichier, Édition, Affichage, Préparer, Usiner, Simuler, Exporter, Aide) ; menus Outils, Macro,
  Fenêtres, commandes de modélisation et liens FreeCAD retirés ; barres Presse-papiers, Macro,
  Structure, Aide, Vues individuelles retirées ; barre CAM2027 groupée par étape. Manipulateur
  d'ateliers FreeCAD, aucun fichier FreeCAD modifié. Menus d'étape aussi en atelier.
- **Page d'accueil CAM2027** (nouveau projet, ouvrir, démo guidée, projets récents) sur la zone
  centrale sans document ; **mode avancé** (éditeur de propriétés caché par défaut) ; commande
  **Disposition par défaut** ; position du panneau Projet mémorisée. Vérifié par le test graphique.
- **Logiciel autonome CAM2027 (étape 1)** : `scripts/build-distribution.ps1` fabrique
  `%USERPROFILE%\CAM2027` depuis FreeCAD 1.1.4 portable sans les modules inutiles (20 modules et
  leurs binaires supprimés), `branding.xml` (nom, titre, version, icône, écran de démarrage, dossier
  de réglages `%APPDATA%\CAM2027`, réglages par défaut), `CAM2027.exe` / `CAM2027Cmd.exe`, icône
  `.ico` générée, raccourcis vers le logiciel ; seul l'atelier CAM2027 reste visible. 50 tests et
  test graphique verts dans la distribution. Voir `docs/cam2027/DISTRIBUTION.md`.
- **4e axe indexé (3+1)** : profil machine A (sens positif, centre Y/Z, plage), brut rond d'axe X,
  champ « Index A » à l'ajout d'une opération et dans l'éditeur, copie exacte de la pièce tournée
  par angle, positionnements `G0 A` recréés automatiquement, contrôles d'export (A pendant une
  coupe, plage, GRBL 1.1, ordre). L'aperçu G-code recalcule désormais avant de postprocesser.
  Test `test_indexed_4th_axis` (50 tests) ; captures `project_panel_4axes.png`, `view3d_4axes.png`.
- **Finition 3D** : stratégies `surface3d` (`Path.Op.Surface`, zigzag / parallèle / décalage…) et
  `waterline` (`Path.Op.Waterline`, Z constant multi-passes), OpenCamLib, sur 1.1.4 et 1.0.2.
  Test `test_3d_finishing` (dôme : la pointe ne pénètre jamais la surface, sommet suivi, au moins
  4 niveaux en Z constant ; 49 tests). Capture `view3d_dome.png`.
- **Ébauche 3D** `rough3d` : adaptative du brut vers la pièce autour des faces en relief
  (`operations.raised_faces` si toute la pièce est sélectionnée), surépaisseur 0,5 mm par défaut ;
  testée sur le dôme (au moins 5 niveaux, jamais plus près que rayon + surépaisseur).
- **Direction artistique « Atelier »** (dossier fourni, copié dans `docs/design/`) : jetons
  sombre/clair dans `Resources/theme/tokens.json`, couche de thème `gui/theme.py` (QSS limitée aux
  widgets CAM2027, rôles sémantiques), 32 icônes sombres/claires pour les commandes, étapes,
  stratégies et actions, action principale contextuelle en bleu cobalt, commande « Thème :
  système / sombre / clair », plus aucune couleur codée en dur dans l'interface. Test
  `test_theme` (44 tests). Voir `docs/cam2027/DESIGN.md`.
- États de calcul normalisés (À calculer / Calculé / À recalculer / Avertissement / Échec /
  Inactive) lus sur l'état réel des objets FreeCAD (`operations.compute_state`), colonne « État »
  avec icône + texte + couleur ; « Recalculer les parcours (n en attente) » devient l'action
  principale dès qu'un calcul est périmé. Test `test_compute_states` (45 tests).
- Bibliothèque d'outils : colonnes T et Lc (mm), unités dans les en-têtes, icône par type
  d'outil, tri numérique par colonne (défaut : numéro T).
- Export : onglet « Récapitulatif avant export » (machine, postprocesseur, unités, repères, axes,
  état de chaque opération, bilan des contrôles, validation machine « non faite »), bouton
  principal « Exporter le G-code ». Test `test_export_summary` (46 tests).
- Données machine à renseigner affichées avec des libellés traduits (`machine.FIELD_LABELS`, partagés
  avec le dialogue Profil machine) ; À propos : mention « fork indépendant basé sur FreeCAD ».
  Test `test_machine_field_labels` (47 tests).
- Couleurs de parcours de la charte (coupe cobalt, rapide ambre, plongée, sélection) dans le
  profil du lanceur, appliquées après le pack sombre ; test `test_scene_colors` (48 tests).
- Disposition vérifiée à 1280 × 800 (capture `main_window_1280x800.png`) : actions de la
  bibliothèque regroupées (Nouveau / Dupliquer / Supprimer + menus « Plus... » et
  « Bibliothèque... »), étapes du flux sur deux lignes, proportions du séparateur conservées.
- Démonstration guidée : étapes « éditeur d'opération » et « flux 2D », outils assurés avant la
  création des projets (corrige un échec possible avec une bibliothèque sans fraise 6 mm),
  mode automatique `CAM2027_DEMO_AUTO=1`.
- Éditeur d'opération au clavier : focus sur le nom à l'ouverture, Ctrl+Entrée = OK, Échap /
  Annuler demande confirmation s'il reste des modifications non appliquées (vérifié par
  gui_smoke sur 1.1.4 et 1.0.2).
- Éditeur d'opération : onglets défilants et hauteur limitée à 85 % de l'écran (vérifié à 100 %,
  150 % et 200 % de mise à l'échelle Qt).
- Profil « FAO seule » appliqué au profil du lanceur (`gui/prefs.py`) : thème sombre FreeCAD,
  icônes 32 px, atelier CAM2027 au démarrage, autres ateliers masqués (opt-out `CamOnly`).
- Une icône SVG par commande (`Resources/icons/cam2027-*.svg`).
- Spécification déclarative des paramètres d'opération (`project/paramspec.py` : libellé,
  onglet, aide, traduits) ; lecture/écriture typée sur l'objet FreeCAD (`param_kind`,
  `read_params`, `set_params`).
- Éditeur d'opération à onglets, non modal (`gui/opeditor.py`) : création (après le
  dialogue « Ajouter une opération ») et modification (double-clic dans le panneau projet),
  valeurs du préréglage affichées, géométrie reprise de la sélection 3D.
- Projet : `update_operation`, `set_operation_base`, `set_operation_active`,
  `move_operation`, `duplicate_operation`, `remove_operation` (tests `test_operation_edits`,
  `test_param_specs` ; 32 tests).
- Panneau projet remplacé par un **panneau de flux de travail** : étapes Pièce → Brut et
  montage → Opérations → Contrôle et export avec statut et bouton, liste des opérations
  (case Actif, stratégie, outil, commandes, Z, temps ; Modifier / Monter / Descendre /
  Dupliquer / Supprimer), recalcul et simulation.
- Commande « Simuler » : lance le simulateur FreeCAD (`CAM_SimulatorGL`, sinon
  `CAM_Simulator`) sur le job du projet.
- Attaches (Holding Tags) et rampe d'entrée comme options d'une opération
  (`project/dressups.py`, onglet « Entrée, sortie et attaches » de l'éditeur) ; l'habillage
  remplace l'opération dans le job. Test `test_dressups` (33 tests sur 1.1.4 et 1.0.2).
- Perçage, hélice, filetage sans géométrie sélectionnée : tous les trous détectés par FreeCAD
  (plus grands que l'outil). Tests `test_drilling_all_holes`, `test_helix_and_engrave` (35 tests).
- Changement d'assemblage / de préréglage sur une opération existante (onglet Outil de
  l'éditeur, `Project.change_operation_tool`) : même coupant = contrôleur mis à jour, autre
  coupant = ToolBit + ToolController remplacés. Test `test_change_operation_tool` (36 tests).
- Dogbones (`Path.Dressup.DogboneII`) comme troisième habillage (contour, poche, adaptatif) ;
  test `test_dogbones` (37 tests).
- Bibliothèque : bouton « Ajouter les outils de démarrage manquants » (`merge_starter_tools`,
  fusion par nom, numéros d'outil libres ; test `test_merge_starter_tools`, 38 tests).
- Dialogue d'export : contrôles colorés (erreur rouge, avertissement orange, non vérifiable
  ambre, OK vert).
- Raccourcis clavier Ctrl+Maj+lettre pour les commandes principales.
- Tests V-carve (fond de poche, profondeur bornée) et rainure (points personnalisés) :
  `test_vcarve_and_slot` (39 tests).
- Rainure : points personnalisés, références et rayon de prolongement dans l'éditeur (champ
  vecteur X/Y/Z) ; panneau de flux de travail : temps d'usinage total.
- **Flux 2D « à la Aspire »** : dessin SVG/DXF posé sur un panneau généré (dessus à Z 0,
  épaisseur et marge réglables, semi-transparent), une face par contour fermé ; nouvelle
  stratégie « Poche 2D » (`Path.Op.PocketShape`) ; option « Panneau sous le dessin 2D » du
  dialogue Brut et montage. Test `test_sheet_from_drawing` (découpe, poche 2D, V-carving,
  gravure, export ; 40 tests).

## 0.1.3 — 2026-10-20

- Stratégies `threadmill` (`Path.Op.ThreadMilling`, nom de filet résolu depuis les tables
  FreeCAD, pas vérifié contre la plage de l'outil) et `chamfer` (`Path.Op.Deburr`) ; limites
  honnêtes de `millface`. Fraise à fileter 4 mm dans la bibliothèque de démarrage (col du
  ToolBit forcé < D). Dialogue « Ajouter une opération » : largeur de chanfrein, nom de
  filet, `ClearEdges` pour le surfaçage. Tests `test_facing`, `test_thread_milling`,
  `test_chamfer`, `test_strategy_translations` (30 tests sur 1.1.4 et 1.0.2).

## 0.1.2 — 2026-10-20

- Import Fusion validé sur un export réel (Fusion 2.16, version 37) : angle inclus = 2 × `TA`,
  longueur de jauge `assemblyGaugeLength`, sortie = `LB`, `tapered-type`, sens par `HAND`,
  `use-stepdown`/`use-stepover`, matière de préréglage, arrosage `tool-coolant` ; clés `CSP`,
  `DCX`, `shoulder-diameter`, `upper-radius` reconnues. Fixture + test
  `test_fusion_import_real_export` (26 tests).
- Bibliothèque utilisateur du lanceur pré-remplie : 11 outils Fusion (T1–T11) + outils de
  démarrage renumérotés T21–T27 ; rapport dans `fusion-import-report.txt`.

## 0.1.1 — 2026-10-20

- FreeCAD 1.1.4 portable installé à part (`%LOCALAPPDATA%\CAM2027\FreeCAD-1.1.4`, SHA256
  vérifié) ; suite de tests et vérification graphique passées sur 1.1.4 (API outils
  « assets », PySide6) et sur 1.0.2.
- Compatibilité Qt6 : `exec_dialog`, `QtGui.QFontDatabase` ; STEP/IGES via le module
  `Import` (Part.insert déprécié en 1.1). Lanceurs : priorité `FREECAD_BIN` > 1.1.4 > 1.0.2.

## 0.1.0 — 2026-10-20 (jalon A + première tranche du jalon B)

- Fork `storm8488/FreeCAD-CAM-2027` créé ; branche `cam2027` depuis le tag amont `1.1.4`
  (commit `4fd3bf32`). Audit de l'environnement et de FreeCAD 1.0.2 / 1.1.4 / 26.3rc2.
- Atelier `src/Mod/CAM2027` (Python, FreeCAD ≥ 1.0) :
  - bibliothèque d'outils : 20 types (champs de l'onglet « Coupant » de Fusion), porte-outils
    par segments, assemblages (sortie, longueur de jauge, numéro, correcteurs, changement
    manuel), préréglages multiples avec relations n/Vc et Vf/fz, recherche, filtres,
    favoris, duplication, édition groupée, import/export, instantané versionné par projet,
    import Fusion (.json/.tools) avec rapport de conversion ;
  - chaîne projet : import STEP/STL/OBJ/SVG/DXF, job, brut (marges/boîte/cylindre),
    repère G54–G59, brides visuelles, 9 stratégies FreeCAD, ToolController par opération
    avec valeurs copiées, export G-code (37 posts FreeCAD), analyse et contrôles
    (unités, codes GRBL, axes, courses, avance, broche), fiche de préparation ;
  - interface : atelier « CAM2027 », 9 commandes, panneau bibliothèque (coupant /
    données de coupe / porte-outil & assemblage, aperçu 2D coté), panneau projet,
    dialogues brut, opération, export (aperçu + contrôles + fiche), machine, à propos ;
    catalogue français complet.
- Lanceur `scripts/cam2027.cmd` (profil séparé, journal), raccourci et désinstallation
  par utilisateur, tests console `scripts/cam2027-tests.cmd`, vérification graphique
  `tests/gui_smoke.py`.
