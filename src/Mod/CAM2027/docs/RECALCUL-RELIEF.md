# Recalcul automatique après modification du relief

Dans l'espace **Usiner**, la case **Recalcul automatique des parcours rotatifs**
(**Automatically recalculate rotary toolpaths** en anglais) est activée par défaut.
Le choix est conservé dans les préférences FreeCAD :
`BaseApp/Preferences/CAM2027/AutoRecomputeRotary`.

Une modification de forme ou de placement, ou un recalcul du document, programme
une vérification après 250 ms sans nouvelle notification. Les opérations
`rotary4_rough`, `rotary4_finish` et `rotary3d` dont l'empreinte a changé sont
recalculées dans l'ordre du job, y compris les opérations désactivées. Les
opérations déjà à jour ne sont pas recalculées. Réactiver la case vérifie aussi
les projets ouverts dont le modèle a changé pendant sa désactivation.

Le recalcul attend la fin de l'édition : transaction FreeCAD ou Fraiz, dialogue
modal et calcul déjà en cours. Il reprend le mécanisme de calcul existant, avec
fenêtre de progression et bouton d'arrêt. Les calculs rotatifs lourds utilisent
les processus `parallel_rotary` ; les petits calculs conservent le chemin série.
Les objets du document sont toujours lus et modifiés dans le fil principal.

L'export et son aperçu terminent le recalcul en attente avant de construire le
G-code. Si la case est désactivée, les parcours périmés restent signalés et
l'export les refuse jusqu'au recalcul manuel. En cas d'échec, l'ancien parcours
de l'opération est vidé, la raison reste affichée et l'export reste refusé.
Le même calcul en échec ne redémarre pas à chaque notification ; un nouveau
changement du modèle ou un recalcul manuel permet une nouvelle tentative.
L'arrêt d'un lot ne relance pas automatiquement ses opérations restantes.
Après **Annuler** ou **Rétablir**, les clones du modèle suivent aussi la géométrie
restaurée avant le recalcul des parcours ; ils ne conservent pas le relief de
l'étape annulée.

L'observateur est installé par l'atelier Fraiz. Les scripts sans interface
conservent leur fonctionnement explicite avec `Project.compute()` ; aucun
processus ou observateur supplémentaire n'est installé par le simple import
du module projet.

Validation : `scripts\cam2027-tests.cmd test_n6_e7 test_shell_rules test_rotary_dialog`.
Le scénario `tests/gui_n6_e7.py` se lance dans une **instance FreeCAD séparée avec
un profil isolé**, vérifie la case réelle, modifie le relief, attend le recalcul,
exporte et enregistre ses preuves dans `tests/screenshots/`, puis ferme cette
instance de test. Il n'effectue aucune connexion à une machine.
