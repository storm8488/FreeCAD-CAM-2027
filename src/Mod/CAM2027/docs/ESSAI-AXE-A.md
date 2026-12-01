# Essai réel de l'axe A (LUNYEE 4040 Nova, Grbl_ESP32 1.1f, mandrin K12-100)

Document de préparation. **Rien ici n'a été envoyé à la machine** : toutes les commandes
sont à taper par l'utilisateur, lui présent, dans sa console CNCjs. Fraiz n'a pas de contact
avec la CNC. Ce document ne valide aucun usinage réel.

Règles de sécurité fixes : machine au repos avant tout ; **broche débranchée** pendant tous
les essais de ce document ; aucun mouvement sans autorisation explicite de l'utilisateur ;
remettre `$20=1` après tout essai de soft limits ; sauvegarder les réglages (`$$`, `$#`) avant
de changer quoi que ce soit.

## 0. Ce que le firmware amont garantit (et ce qu'il ne garantit pas)

Lu dans le code source amont (branche `main`, bannière 1.3a / build 20211103). **Ce n'est pas
le firmware installé** : la machine annonce « 1.1f », éventuellement une version personnalisée
du fabricant. Chaque point ci-dessous est à confirmer sur la machine (§1).

| Sujet | Ce que dit la source | Conséquence pour Fraiz |
|---|---|---|
| Nombre d'axes | `N_AXIS` est une constante **de compilation** (3 par défaut, 3 à 6 permis, `Config.h`). Les cartes à 4 axes redéfinissent `#define N_AXIS 4` (ex. `Machines/4axis_external_driver.h`, `spi_daisy_4axis_xyza.h`). | Un firmware compilé à 3 axes refuse les mots A (`error:20`, `GcodeUnsupportedCommand`). |
| Réglages A | Les réglages `$100` à `$133` sont créés pour **6 axes** quelle que soit `N_AXIS` (`SettingsDefinitions.cpp`, boucle sur `MAX_N_AXIS`). | Voir `$103`, `$113`, `$123`, `$133` dans `$$` **ne prouve pas** que A existe. La preuve est la ligne d'état `?` (§1). |
| Numérotation | `$100+n` pas/unité, `$110+n` vitesse max, `$120+n` accélération, `$130+n` course, n = 0 (X), 1 (Y), 2 (Z), **3 (A)**. Valeurs par défaut de A : 100 pas, 1000, 200, 300. | `$103`, `$113`, `$123`, `$133`. Pour A, l'« unité » est le **degré** (le firmware ne connaît que des unités, il les traite comme des mm). |
| Avance multi-axes | `Planner.cpp` : le vecteur de déplacement contient **tous** les axes configurés, A compris, en unités mélangées (mm et degrés). Sa norme est `block->millimeters`. Aucun cas particulier pour un axe rotatif. | Une avance F en G94 s'applique à cette norme, pas à la vitesse de la pointe. C'est exactement la correction « F94 = L × F93 » de `ROTARY-POST.md`. |
| G93 | `GCode.cpp` : G93 accepté ; F absent d'un mouvement en G93 → `error:22` (`GcodeUndefinedFeedRate`). `Planner.cpp` : `programmed_rate *= millimeters` en temps inverse, donc durée du bloc = 1 / F minutes, **quelles que soient les unités**. | Le temps inverse est cohérent avec un axe en degrés : le post le garde par défaut. |
| G93 → G94 | `GCode.cpp` : en passant de G93 à G94, la dernière valeur de F n'est **pas** reprise (commentaire du code : « switching to G94 from G93, so don't push last state feed rate »). | Le post refuse un mouvement sans nouveau F après la section (`export.py:429-431`, `export.py:461-462`) : conforme. |
| Vitesse max par axe | `Planner.cpp` / `NutsBolts.cpp` : `limit_rate_by_axis_maximum` et `limit_acceleration_by_axis_maximum` divisent la limite de chaque axe par sa composante dans le vecteur unitaire (mm/min, mm/s² pour X/Y/Z ; **deg/min et deg/s²** pour A). | Le `max_feed_deg_min` du profil Fraiz doit être **inférieur ou égal à `$113`**. Sinon le firmware ralentit seul, sans erreur, et le temps réel dépasse celui estimé. |
| Soft limits | `Limits.cpp` : `limitsCheckTravel` compare la cible machine à `[home_mpos − course ; home_mpos]` si le bit de l'axe n'est **pas** dans `$23`, sinon `[home_mpos ; home_mpos + course]`. Commentaire : « Set $<axis>/MaxTravel=0 to selectively remove an axis from soft limit checks ». Seuil `max_travel > 0` requis pour être vérifié. | **Risque réel avec `$20=1`** : avec les valeurs par défaut de A (`$133=300`, bit A absent de `$23`), la fenêtre de A est **−300..0** en coordonnées machine. Un A positif, ou plus de 300° d'enroulement, donne une alarme. Les parcours Fraiz sont continus (pas de modulo 360, `ROTARY-POST.md`) et vont à des A positifs et grands. Voir §1.6. |
| Palpage | `GCode.cpp` case 38 : G38.x exige une broche `PROBE_PIN` définie, sinon `error:20` et le message « No probe pin defined ». | Le palpage (§2) suppose que le fabricant a câblé l'entrée de palpeur. À confirmer en §1.5. |
| Remise à zéro de A | G92 et G10 bouclent sur `n_axis` : A est géré comme X, Y, Z. G53 n'accepte que G0/G1. | `G10 L20 P1 A0` et `G92 A0` sont utilisables. |

## 1. Contrôles du firmware (à taper soi-même, un par un)

Avant tout : relever et enregistrer dans un fichier daté la sortie complète de `$$`, `$#`
et `$I` (copie de la console CNCjs). C'est la sauvegarde de retour arrière.

1. **Version et options** : taper `$I`. Noter `[VER:...]` et `[OPT:...]`. Comparer avec « 1.1f ».
   Si la version n'est pas celle de la source lue ici, les points de la section 0 sont des
   hypothèses, pas des faits.
2. **L'axe A existe-t-il dans le firmware ?** Taper `?`. La réponse doit contenir
   `MPos:x,y,z,a` avec **quatre** valeurs (`WPos` ou `MPos` selon `$10`).
   - Quatre valeurs : le firmware est compilé à 4 axes.
   - Trois valeurs : **arrêt**. Il faut un firmware 4 axes (le post émettrait des mots A
     refusés). Ne pas reflasher sans accord et sans sauvegarde de la configuration.
3. **Réglages de A** : relever `$103` (pas par degré), `$113` (vitesse max, deg/min), `$123`
   (accélération, deg/s²), `$133` (course, deg). Vérifier :
   - `$103` : pas moteur × micropas × rapport de réduction ÷ 360. À calculer deux fois puis
     à vérifier mécaniquement en 3.
   - `$113` ≥ `max_feed_deg_min` du profil Fraiz (« Vitesse max de l'axe A »).
   - `$123` : valeur prudente (voir le lot E3, plafond de vitesse de A).
4. **Sens positif** : `$J=G91 G21 A10 F200` (jog relatif de 10°). Regarder la pièce
   en se plaçant du côté +X et en visant vers X négatif, puis comparer au
   champ « sens positif de A » du profil Fraiz (`right_hand` = règle de la main droite
   autour de +X, A = angle). Si le sens est inversé, **corriger le profil Fraiz** (ou
   `$3` / inversion de direction de l'axe), jamais les deux.
5. **Entrée palpeur** : mettre le palpeur en circuit, **toucher à la main** fraise et plaque,
   taper `?` : la réponse doit contenir `Pn:P` pendant le contact et plus après. Sans `Pn:P`
   le palpage de la section 2 est impossible.
6. **Soft limits et A** (à faire seulement si `$20=1`) : relever `$20`, `$22`, `$23`, `$133`
   et la position machine de A. Deux issues :
   - soit `$133` couvre toute la plage utilisée par l'opération (le panneau d'export de Fraiz
     indique « A range used » ; le profil a `min_deg`/`max_deg`) **et** le sens de la fenêtre
     (bit A de `$23`) correspond au signe des angles du programme ;
   - soit `$133=0` pour retirer A des soft limits, comme le prévoit le code source. A n'a alors
     plus de garde logicielle : c'est un choix de l'utilisateur, pas un réglage à changer
     sans lui. Remettre `$20=1` ensuite.
7. **Tour complet** : voir 3.1.

Résultat attendu : une feuille de relevé à remplir (version, 4 valeurs de `?`, `$103`, `$113`,
`$123`, `$133`, `$20`, `$22`, `$23`, `Pn:P` oui/non, sens de A). Tout écart bloque la suite.

## 2. Palpage du centre de l'axe A (Z du centre et Y zéro)

Objectif : amener les coordonnées de travail à **Y0 et Z0 sur l'axe de rotation**, ce que la
fiche Fraiz appelle « Y0 and Z0 on the A axis » (centre `(0, 0)` du profil). Si le profil déclare
un autre centre `(cy, cz)`, ajouter ce décalage aux valeurs de `G10` ci-dessous.

Matériel : plaque de palpage XYZ (épaisseur `T` connue), broche **débranchée**, un **cylindre
de référence** rectifié (tige calibrée ou goupille) serré dans le mandrin K12-100, de diamètre
`D` mesuré au pied à coulisse en trois endroits (rayon `R = D/2`), et une fraise ou un cylindre
rectifié de queue (rayon `r` mesuré) qui servira d'outil de palpage. Utiliser le **même outil**
que le programme, sinon refaire la référence de longueur (2.4).

Hypothèse à confirmer : le montage électrique de la plaque. Selon le câblage, le circuit se
ferme par la plaque seule (contact outil sur la plaque) ou par la pince reliée à la pièce. Le
test `?` → `Pn:P` du §1.5 dit lequel marche ; ne palper la goupille directement que si ce test a
réussi **outil sur goupille**.

Procédure (une étape à la fois, avance de palpage faible, main sur l'arrêt d'urgence) :

1. **Z, à A = 0** (marquer A0 : voir 2.5). Amener l'outil au-dessus du sommet du cylindre,
   à ±1 mm de l'axe en Y (l'erreur de hauteur due à un décalage `e` est `e²/(2R)` : 0,04 mm
   pour `e` = 1 mm et `R` = 12,5 mm). Palper : `G38.2 Z-20 F50`. Lire `$#`
   (`[PRB:x,y,z,a:1]`), noter `Zhaut0`.
2. **Z, à A = 180** : `G0 Z` de dégagement, `G0 A180`, palper de même, noter `Zhaut180`.
   - Centre vertical (position machine) : `Zaxe = (Zhaut0 + Zhaut180)/2 − R`.
   - Faux-rond de la pièce ou désaxement vertical : `|Zhaut0 − Zhaut180|/2`. S'il dépasse
     0,05 mm, **ne pas continuer** : refaire le serrage ou mesurer le faux-rond.
3. **Y, à A = 0** : monter à `Zaxe` (hauteur du centre) avec `G0` en dégageant en Z d'abord.
   Approcher le flanc gauche du cylindre en Y, palper : `G38.2 Y+20 F50` (selon le côté),
   noter `Yg`. Puis dégager, passer de l'autre côté, palper `G38.2 Y-20 F50`, noter `Yd`.
   - Centre : `Y0 = (Yg + Yd)/2`.
   - Contrôle : `|Yd − Yg| = D + 2r` à ±0,03 mm. Sinon un diamètre est faux, ne pas continuer.
4. **Écrire les coordonnées de travail G54** (c'est ce que le programme Fraiz utilise) :
   ```
   G0 Z<dégagement>
   G0 Y<Y0 trouvé>
   G38.2 Z-20 F50          (re-toucher le sommet à A=0)
   G10 L20 P1 Y0 Z<R>      (la pointe est à R au-dessus de l'axe : Z_travail = R)
   ```
   Le Z de travail de la pointe en contact avec le sommet vaut `+R` : l'axe est à Z = 0.
   Vérifier avec `$#` que G54 est cohérent ; ne jamais écrire X sans l'avoir choisi (X0 est
   défini par la pièce, voir la fiche d'export).
5. **A0** : repérer sur le brut la génératrice qui doit être au sommet à A0 (trait au
   marqueur), l'amener sous l'outil, puis `G10 L20 P1 A0` (ou `G92 A0`). La fiche Fraiz dit :
   « A0 : la pièce telle que modélisée ; un dessin déroulé a son Y0 au sommet (vers +Z) ».
6. **Longueur d'outil** si l'outil change : palper le dessus de la plaque posée à un endroit
   fixe (`G38.2 Z-30 F50`), noter la position machine Z de contact pour l'outil de référence
   puis pour chaque autre outil ; la différence se reporte sur Z de travail (`G10 L20 P1 Z...`).
   Fraiz n'écrit pas de correction de longueur (`G43.1`, `G49` seulement permis par le post).

## 3. Essais mécaniques de l'axe seul (rien n'est coupé)

3.1. **Tour complet** : marquer le mandrin et le fixe, `G90 G0 A0`, puis `G1 A360 F3600`
(vitesse inférieure à `$113`). Le repère doit revenir au même endroit à moins de 1°. Sinon
`$103` est faux : ne pas aller plus loin.

3.2. **Sens et plage** : `G1 A90 F3600`, `G1 A-90`, vérifier le sens du §1.4 ; aller aux bornes
`min_deg` / `max_deg` du profil Fraiz sans alarme ni perte de pas (revenir à A0 et vérifier le
repère).

3.3. **Dégagement mécanique** : à Z de dégagement, faire tourner le brut de 360° avec la
contre-pointe, le mandrin et l'outil en place, vérifier à l'œil qu'aucune pièce ne frotte (le
contrôle de Fraiz est un calcul sur un modèle, pas une mesure).

## 4. Essai à blanc du G-code (**uniquement avec l'utilisateur présent**)

Conditions impératives, toutes à cocher avant d'envoyer la première ligne :

- l'utilisateur est devant la machine, la main sur l'arrêt d'urgence ;
- **broche débranchée** (câble ou alimentation) ; aucun brut dans le mandrin (ou un brut de
  rebut) ;
- surcharge d'avance (feed override) à **10 %** au départ, rapides à 25 % ;
- sauvegardes `$$` et `$#` faites (§1) ;
- le programme est celui produit par Fraiz en G93 (mode par défaut) ; ne tester G94 qu'ensuite.

Décalage de sécurité : relever G54 avec `$#`, puis **remonter l'origine Z de 30 mm** pour que
le programme passe 30 mm plus haut que la matière (si la pointe est au sommet à `Z = R`,
taper `G10 L20 P1 Z<R − 30>` avant de lancer). Pour restaurer, retaper `G10 L2 P1` avec les valeurs
relevées, ou refaire §2.

Déroulé, chaque étape validée par l'utilisateur à voix haute avant la suivante :

1. **Rotation seule** : programme court qui ne fait que `G0 A...` (ou les premières lignes
   avant la coupe). Vérifier que A tourne dans le bon sens et s'arrête.
2. **Approche** : lancer le programme jusqu'à la première descente ; l'arrêter (`!` puis
   `~` pour reprendre) avant l'entrée de coupe. Mesurer à l'œil la distance fraise-mandrin
   et fraise-contre-pointe. Le contrôle de Fraiz ne vérifie que l'approche jusqu'à la fin de
   la première descente (voir `ROTARY-POST.md`).
3. **Premiers segments G93** : laisser tourner quelques lignes à 10 %. Surveiller : pas
   d'`error:22`, pas d'alarme de soft limit, A suit X/Z de façon continue, aucun à-coup.
4. **Montée progressive** : 25 %, 50 %, puis 100 % de l'avance, seulement si rien d'anormal.
   Noter le temps réel (CNCjs) contre l'estimation du rapport d'export.
5. **Fin** : retour du programme en G94 ; vérifier l'absence d'erreur 22 sur le mouvement
   suivant ; restaurer G54 (voir plus haut). Rebrancher la broche **uniquement** pour le
   premier essai de coupe, qui est une autre session avec accord séparé.

Arrêt immédiat dès : bruit anormal, perte de pas visible, alarme, A qui ne suit plus, collision
approchée. `!` (suspension), puis `Ctrl-X` si besoin ; ne pas relancer sans avoir compris.

## 5. Liste de contrôle

- [ ] `$I`, `$$`, `$#` enregistrés (fichier daté)
- [ ] `?` donne quatre axes (A existe)
- [ ] `$103` calculé deux fois, tour complet à 360° vérifié (3.1)
- [ ] `$113` ≥ `max_feed_deg_min` du profil ; `$123` prudent
- [ ] Sens positif de A conforme au profil (§1.4)
- [ ] `Pn:P` observé à la main (§1.5)
- [ ] Soft limits : `$133`, `$23` et signe des angles réglés ou A sorti des soft limits (§1.6), `$20=1` remis
- [ ] Cylindre de référence mesuré (D en trois points), faux-rond < 0,05 mm
- [ ] Z du centre et Y0 palpés, contrôle `Yd − Yg = D + 2r` réussi
- [ ] G54 et A0 écrits, vérifiés par `$#`
- [ ] Rotation 360° sans frottement (3.3)
- [ ] Essai à blanc : broche débranchée, Z remonté de 30 mm, override 10 %, utilisateur présent
- [ ] Origine G54 d'origine restaurée après l'essai

## 6. Ce que le post émet, comparé au firmware

| Point | Fraiz émet | Firmware amont | Verdict |
|---|---|---|---|
| Mots A | `A` en degrés absolus, sans modulo en coupe (`ROTARY-POST.md`) | A traité comme axe linéaire, tout en unités | Compatible |
| G93 | G93 avec F à chaque `G1` (`rotary.py:358-376`), retour `G94` explicite | F obligatoire à chaque mouvement en G93, `error:22` sinon | Compatible |
| Retour en G94 | refuse un mouvement sans F après la section (`export.py:429-431`, `461-462`) | F non repris au passage G93 → G94 | Compatible |
| G94 mixte | `F94 = floor(L × F93, 4 décimales)`, L = norme (X, Y, Z, A) (`export.py:420-479`) | `Planner.cpp` : norme sur tous les axes | Compatible |
| Arcs en G93 | non produits, refusés par le contrôle | pas de règle propre, F requis | Compatible |
| M6 | mis en commentaire (`export.py:247`) | M6 accepté seulement avec la macro de changement d'outil | Compatible (sécuritaire) |
| Soft limits de A | `min_deg`/`max_deg` du profil (`export.py:960-966`) | fenêtre `[home − $133 ; home]` par défaut | **À régler côté machine** (§1.6), pas dans le post |
| Contrôleur « grbl » | avertit que « GRBL 1.1 standard n'a pas d'axe A » et demande « grblHAL ou fork 4 axes » (`export.py:972-973`, `1100-1101`) | Grbl_ESP32 gère A si compilé à 4 axes | Message imprécis, voir bilan (aucune incompatibilité d'émission) |

Aucune incompatibilité d'émission du post avec le firmware amont n'a été trouvée. Deux écarts
d'aide à l'utilisateur sont signalés dans le bilan (message de firmware, lecture de `$$` sans
`$103/$113/$123/$133`).

## Sources (consultées le 1er décembre 2026)

Code amont, branche `main` du dépôt bdring/Grbl_Esp32 (bannière 1.3a, build 20211103), **pas le
firmware installé** :

- `Grbl_Esp32/src/Config.h` : `MAX_N_AXIS = 6`, `N_AXIS` par défaut 3, `LINE_BUFFER_SIZE`. https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/Config.h
- `Grbl_Esp32/src/GCode.cpp` : G93/G94, F absent, mots d'axe A/B/C selon `number_axis`, G38.x, G10/G92. https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/GCode.cpp
- `Grbl_Esp32/src/Planner.cpp` : norme sur tous les axes, `programmed_rate *= millimeters` en temps inverse. https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/Planner.cpp
- `Grbl_Esp32/src/NutsBolts.cpp` : `convert_delta_vector_to_unit_vector`, limites de vitesse et d'accélération par axe. https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/NutsBolts.cpp
- `Grbl_Esp32/src/SettingsDefinitions.cpp` : `$100/$110/$120/$130 + axe`, `Limits/Soft`, `Homing/DirInvert`. https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/SettingsDefinitions.cpp
- `Grbl_Esp32/src/Defaults.h` : valeurs par défaut de A (`$103`..`$133`). https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/Defaults.h
- `Grbl_Esp32/src/Limits.cpp` : `limitsCheckTravel`, `limitsMinPosition/MaxPosition`. https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/Limits.cpp
- `Grbl_Esp32/src/Report.cpp` : état `?` listant `n_axis` positions. https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/Report.cpp
- `Grbl_Esp32/src/Machines/4axis_external_driver.h` : exemple de configuration à 4 axes. https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/Machines/4axis_external_driver.h

Les pages du wiki GitHub n'existaient pas ou n'étaient pas lisibles (page « Using the Rotary
Axis » inexistante) : rien n'en est repris. Le code propre à la carte LUNYEE n'est pas public et n'a
pas été lu.

Fichiers Fraiz concernés : `src/Mod/CAM2027/cam2027/project/export.py`,
`src/Mod/CAM2027/cam2027/project/rotary.py`, `src/Mod/CAM2027/ROTARY-POST.md`.
