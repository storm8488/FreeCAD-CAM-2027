# Fraiz 0.2.0 — finition rotative à hauteur de crête (E4)

Les nouvelles opérations **Finition 4 axes** et **Finition 3D rotative** proposent
une **hauteur de crête de 0,01 mm**. Le pas est affiché en lecture seule. Cocher
**Pas manuel** permet de saisir le pas comme auparavant ; la dernière valeur
manuelle est conservée lorsque l'on revient au calcul automatique.

Avant le premier calcul, l'interface donne une estimation sur le rayon du brut.
Le générateur recalcule le pas sur le rayon maximal de la pièce triangulée,
sans inclure le mandrin ni la contre-pointe. Le pas effectivement employé et ce
rayon sont conservés dans `info.computed_stepover` et `info.scallop_radius` ;
rouvrir le dialogue utilise ce rayon. La crête est exprimée en **mm**, jamais en
pourcentage du diamètre.

## Géométrie du calcul

La fraise pointe radialement vers l'axe A. Soient `R` le rayon local du cylindre,
`h` la crête demandée, `q = R + h`, `a` le demi-angle entre passes et `f(d)` la
hauteur du dessous de la fraise à distance `d` de son axe. Au sommet de la crête :

```text
d = q sin(a)
q cos(a) - R = f(d)
pas sur le cylindre = 2 R a
```

Une dichotomie bornée résout cette équation sur le profil exact, en respectant
la largeur finie de la fraise. Les cas analytiques sont notamment :

- Fraise plate : `a = acos(R / (R+h))`, limité par l'empreinte de coupe.
- Boule de rayon `r` :
  `cos(a) = ((R+r)^2 + (R+h)^2 - r^2) / (2 (R+r) (R+h))`.
- Torique : plat central de rayon `D/2-c`, puis cercle de rayon de coin `c`.
- V : plat de pointe éventuel, puis pente `1/tan(demi-angle inclus)`.
- Conique boule/torique : raccord tangent au cône à distance
  `plat + c cos(demi-angle)` et hauteur `c (1-sin(demi-angle))`.

La boule de bout d'une conique utilise son **rayon de bout**, pas son diamètre
de queue. Le cas R0,5 / 5,4° / queue 6,35 de la bibliothèque utilisateur est
couvert par un test. Les coniques plates, toriques et boules de type `taper`
utilisent respectivement `CylConeCutter`, `BullConeCutter` et `BallConeCutter`.
Les profils sont comparés aux hauteurs réellement calculées par OpenCamLib.

Le balayage garde une grille angulaire uniforme. L'angle choisi au rayon
maximal est conservateur pour les cylindres locaux plus petits : pour cet angle,
`q cos(a)-R` augmente lorsque `R` diminue et `f(q sin(a))` diminue. Le nombre de
passes est arrondi vers le haut. Les creux ne reçoivent donc pas un angle trop
large du seul fait de leur rayon plus petit.

En hélice, le pas est axial (X par tour). La section axiale d'un cylindre est
plane : on résout `f(pas/2) = h`, avec la même limite d'empreinte. Pour une boule,
cela donne `pas = 2 sqrt(2rh-h²)`. Les limites de course A utilisent ce pas
calculé, et non la valeur manuelle mémorisée.

## Compatibilité et limites

- Un ancien enregistrement sans `stepover_mode` garde son pas manuel.
- Un appel à `add_operation` ou `update_operation` fournissant seulement
  `stepover` reste manuel. Pour demander le calcul, fournir
  `stepover_mode="scallop"` et éventuellement `scallop_height`.
- Changer la cible invalide naturellement la clé du cache des parcours.
- Le calcul donne la crête géométrique entre passes sur un **cylindre local**.
  Il ne promet pas une rugosité réelle de 0,01 mm sur un relief quelconque :
  pentes axiales, concavités, facettes du modèle, intervalle d'échantillonnage,
  reprises inclinées, déflexion et état de l'outil restent des facteurs distincts.
- L'ébauche conserve ses paramètres et son générateur.
- La simulation matière existante représente encore le type générique `taper`
  par une fraise plate avec avertissement. Les nouveaux parcours et le calcul
  de crête utilisent le profil OpenCamLib exact ; l'amélioration de cette
  simulation relève du lot outils et doit être coordonnée avec lui.
- Aucun essai ni contact avec la CNC réelle n'a lieu dans E4.
