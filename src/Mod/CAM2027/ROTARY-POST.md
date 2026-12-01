# Export rotatif Grbl_ESP32

Le profil doit déclarer `rotary.present=True`, A autour de X, son centre, son sens
et ses limites. Sans quatrième axe déclaré, la présence de mots A bloque l'export.
Les angles sont en degrés absolus, sans réduction modulo 360 pendant une coupe.
Le post `grbl` conserve la précision choisie dans ses arguments.

## Avance

Le réglage existant du profil `feed_mode_rotary` choisit le mode exporté :

- `None` ou `G93` conserve les parcours en temps inverse utilisés jusqu'ici.
- `G94` convertit les segments linéaires G93 après le post et son arrondi.
  Les positions, la vitesse de surface demandée et la limite angulaire sont conservées.

Le générateur calcule d'abord une durée à partir du déplacement réel de la pointe
sur la pièce, au rayon de coupe, et de l'avance de coupe ou de plongée.
Il limite aussi la vitesse de A au maximum du profil. Pour Grbl_ESP32 en G94 :

```
Lcontroleur = sqrt(dX² + dY² + dZ² + dA²)     # mm et degrés
F93 = 1 / durée_en_minutes
F94 = Lcontroleur * F93
```

F94 est arrondi vers le bas à quatre décimales. Sa valeur n'est donc pas directement
une vitesse de surface en mm/min. L'analyse reconstruit les vitesses linéaires et
angulaires, et la fiche indique le mode mixte. Les mouvements relatifs, les arcs
en G93, les unités pouces et les positions initiales inconnues ne sont pas convertis.
Un point répété après arrondi garde sa ligne (et ses mots modaux, G1...) avec
l'avance déjà en vigueur. Grbl oublie F en quittant G93 : comme G93 devient G94,
un mouvement d'avance sans nouveau mot F après la section est refusé à l'export,
au lieu de reprendre en silence la dernière avance mixte.

Exemple : au rayon de coupe de 15 mm, une rotation pure de 2° parcourt 0,523599 mm.
Pour 300 mm/min, la durée vaut 0,00174533 min ; F94 vaut environ 1145,9156.
Écrire simplement F300 ralentirait la coupe à environ 78,54 mm/min.

Sources du firmware consultées le 1 décembre 2026 :
[GCode.cpp](https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/GCode.cpp)
accepte G93 et G94 ;
[Planner.cpp](https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/Planner.cpp)
forme la norme du vecteur des axes et multiplie l'avance inverse par cette norme.
Il s'agit du code amont, pas d'une lecture du firmware installé sur la machine.

## Approche et modèle

Les opérations rotatives et les indexations se dégagent en Z avant la translation
ou la rotation initiale, au-dessus du brut et du mandrin déclaré. Les générateurs
4 axes gardent leur contrôle complet des zones interdites. Le contrôle matière
vérifie aussi l'approche jusqu'à la fin de la première descente (rampe comprise,
jusqu'à son point le plus bas) : fraise et corps contre le mandrin, queue et
porte-outil contre la matière restante, cellule par cellule (X, angle) à l'angle de
la plongée. Il ne valide pas toute la trajectoire du porte-outil. Les autres
contrôles restent indiqués non vérifiés.

L'empreinte des opérations 3D rotatives comprend désormais le modèle : surfaces,
courbes, topologie et placement, ou triangles d'origine pour une surface STL.
Une modification locale de relief, même sans changement de boîte englobante,
rend l'opération périmée et bloque son export jusqu'au recalcul. Les détails BREP
de contrôle interne et les résidus numériques inférieurs à 1e-9 mm sont neutralisés
pour ne pas invalider une opération simplement rouverte. Le calcul est mémorisé par
objet en gardant la forme en vie : une nouvelle forme créée à l'adresse libérée
(même hashCode OCC) ne peut pas reprendre l'ancienne empreinte.

## Vérification

`scripts\cam2027-tests.cmd test_n6_post4` analyse les exports sur cylindre et sur
la figurine de référence, en G93 et G94, pour l'ébauche/finition 4 axes, la finition
3D rotative, le contour, la poche et la gravure enroulés, et la gravure indexée.
Le STL est lu sans modification ; seule sa représentation en mémoire est orientée
et mise à l'échelle. Sur une autre machine, fournir `CAM2027_N6_FIGURINE` ; sans
ce fichier le cas figurine est explicitement ignoré. Les tests ne se connectent
à aucun contrôleur et ne constituent pas une validation d'usinage réel.
