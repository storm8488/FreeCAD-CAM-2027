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

### Limitation près de l'axe et lissage (E3)

Pour un profil GRBL avec A déclaré, le post reprend les **coordonnées déjà
arrondies** et ne change que les mots F des coupes rotatives G93. Cela protège
aussi les très petits rayons, où une avance de surface modérée demanderait une
rotation excessive. La conversion optionnelle G94 intervient ensuite et conserve
les durées ainsi allongées. Les coordonnées XYZA, les tours complets, les sens,
les commentaires et le nombre de mouvements restent inchangés.

La page Machine lit et enregistre :

| Relevé GRBL | Champ du profil | Unité pour A angulaire |
| --- | --- | --- |
| `$113` | `rotary.max_feed_deg_min` | degrés/minute |
| `$123` | `rotary.acceleration_deg_s2` | degrés/seconde² |

L'import porte sur un relevé `$$` collé ou un fichier, sans connexion machine.
Le profil doit correspondre à un A configuré en degrés dans le firmware.
Le plafond et le lissage ne s'appliquent que si le profil donne **les deux**
valeurs (`$113` vitesse maximale de A et `$123` accélération de A). S'il en manque
une, le G-code reste celui d'avant (aucune hypothèse par défaut) ; les cases
inconnues restent vides et les avertissements existants restent présents. Une valeur fournie nulle, négative ou non finie bloque le traitement.

Pour chaque segment, `d = abs(A_fin - A_début)` en degrés et
`v_max = min(limite_A / 60, d * F93 / 60)` en degrés/seconde.
Deux passes, avant puis arrière, bornent les vitesses de jonction par
`v_sortie² <= v_entrée² + 2 * accélération_A * d` et son équivalent au freinage.
La jonction est nulle au départ, à la fin, aux inversions de sens, aux pauses,
aux rapides et lorsqu'une coupe garde A immobile. Un doublon sans déplacement
conserve sa ligne et ne crée pas de rupture.

La durée est `2*d/(v_entrée+v_sortie)`. Si les deux vitesses sont nulles, une
rampe triangulaire impose `max(2*sqrt(d/accélération_A), 2*d/v_max)`.
Le post écrit `F93 = 60/durée_secondes`, arrondi **vers le bas à sept décimales**.
Une valeur qui devient nulle est refusée : le parseur GRBL ne conserve que huit
chiffres, zéro initial compris, et lirait par exemple `F0.00000002` comme `F0`.
Il n'accélère jamais un segment au-delà de son avance demandée. La vitesse
angulaire moyenne entre deux segments successifs respecte :

```
abs(v_i - v_précédent) <= accélération_A * (durée_i + durée_précédente) / 2
```

La comparaison porte sur la vitesse angulaire, pas directement sur les valeurs F :
en G93, F est l'inverse d'une durée et dépend de la longueur du segment.
Le traitement est linéaire en nombre de blocs, sans nouvelle dépendance.
Les coupes G93 relatives, en pouces, en arc, avec changement de repère ou sans
position initiale/avance connue sont refusées. Les programmes trois axes G94 ne
sont pas modifiés ; les rapides A restent réglés par le contrôleur.

Ce lissage des avances nominales ne remplace pas le planificateur du firmware
(accélérations instantanées, jonctions XYZ, pas moteur et override). Il peut
allonger le temps d'usinage, surtout sur des segments isolés ou alternés ;
l'estimation préalable des parcours n'inclut pas ce ralentissement du post.
Il ne constitue pas un essai matériel.

Sources du firmware consultées le 1 décembre 2026 :
[GCode.cpp](https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/GCode.cpp)
accepte G93 et G94 ;
[Planner.cpp](https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/Planner.cpp)
forme la norme du vecteur des axes et multiplie l'avance inverse par cette norme.
Il s'agit du code amont, pas d'une lecture du firmware installé sur la machine.
Le mappage A = indice 3, réglages `110+axe` et `120+axe`, figure dans
[SettingsDefinitions.cpp](https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/SettingsDefinitions.cpp).
Le parseur numérique et la conversion de l'accélération des secondes² en minutes²
figurent dans [NutsBolts.cpp](https://github.com/bdring/Grbl_Esp32/blob/main/Grbl_Esp32/src/NutsBolts.cpp).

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

`scripts\cam2027-tests.cmd test_n6_e3 test_nuit5_f4` vérifie les limites après
lecture indépendante du G-code G93/G94, les petits rayons, l'arrondi du post,
les accélérations/freinages/inversions, les tours complets, la conservation des
positions et des commentaires, les réglages absents/invalides, la persistance du
profil et l'import `$113`/`$123`.
