# SPDX-License-Identifier: LGPL-2.1-or-later
"""Lance tous les tests CAM2027 dans FreeCADCmd.

    FreeCADCmd.exe -M <chemin>/src/Mod/CAM2027 <chemin>/src/Mod/CAM2027/tests/run_all.py

Code de retour : 0 si tous les tests passent (FreeCADCmd le propage via sys.exit).
Les résultats sont aussi écrits dans ``tests/last-run.txt``.
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
if MOD not in sys.path:
    sys.path.insert(0, MOD)

# résultat d'un lancement précédent effacé tout de suite : un lancement qui casse avant la fin ne laisse jamais un
# ancien « OK » à lire (le verdict est la ligne « RESULT: » de ce fichier, jamais le code de retour seul)
with open(os.path.join(HERE, "last-run.txt"), "w", encoding="utf-8") as _fp:
    _fp.write("RESULT: FAIL (run_all.py not finished)\n")

from tests import no_throttle  # noqa: E402

# la suite reste déterministe : sans choix explicite, le calcul GPU est coupé (la préférence « Utiliser la carte
# graphique » est automatique par défaut, donc activée sur une machine dont la carte est utilisable : durées et
# parcours des tests de vitesse / de parcours CPU en dépendraient). Les tests GPU posent eux-mêmes CAM2027_GPU.
os.environ.setdefault("CAM2027_GPU", "0")

no_throttle.disable()  # Windows 11 bride un FreeCADCmd sans fenêtre : durées des tests faussées sinon

import FreeCAD  # noqa: E402

FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

# résultats indépendants de la langue de la machine : textes sources (anglais), sauf CAM2027_LANG imposé
from cam2027 import i18n  # noqa: E402

if not os.environ.get("CAM2027_LANG"):
    i18n.set_language("en")

names = [n[:-3] for n in sorted(os.listdir(HERE)) if n.startswith("test_") and n.endswith(".py")]
only = [a for a in sys.argv[1:] if a.startswith("test_")]
if only:
    names = [n for n in names if n in only]

from tests import run_all_guard  # noqa: E402

suite, _broken = run_all_guard.load_suite(names)  # module qui ne se charge pas = erreur de la suite

stream = open(os.path.join(HERE, "last-run.txt"), "w", encoding="utf-8")


class Tee(object):
    def write(self, data):
        sys.stdout.write(data)
        stream.write(data)

    def flush(self):
        sys.stdout.flush()
        stream.flush()


result = unittest.TextTestRunner(stream=Tee(), verbosity=2).run(suite)
summary = ("CAM2027 TESTS: run=%d failures=%d errors=%d skipped=%d"
           % (result.testsRun, len(result.failures), len(result.errors), len(result.skipped)))
stream.write(summary + "\n" + run_all_guard.verdict(result) + "\n")
stream.close()
print(summary)
print(run_all_guard.verdict(result))
sys.exit(0 if result.wasSuccessful() else 1)
