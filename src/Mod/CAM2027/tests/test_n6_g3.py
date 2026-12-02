# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, G3 : « Enregistrer sous » du projet 4 axes de la carpe (Astra C057, scénario S5) : ~4 s figées sans
indicateur.

Mesuré sur une copie du projet d'Astra (``astra-s5.FCStd`` : carpe 1,15 M triangles, une ébauche 4 axes, outil
changé puis opération supprimée et rétablie) : aucun objet orphelin (un seul contrôleur d'outil, un seul outil, un
seul aperçu) ; 3,8 à 4,4 s dans l'interface, dont ~2,2 s pour l'aperçu du parcours (110 578 segments) écrit en BREP
texte (37,5 Mo). En BREP binaire (18 Mo), comme la copie de secours de F1 : 3,2 s ; la miniature ne compte pas.

Correctif : dans l'interface, curseur d'attente et message « Enregistrement du projet » dans la barre d'état
pendant l'écriture d'un projet Fraiz (le BREP binaire, ~1,2 s de moins, change l'extension enregistrée que vérifie
``test_n6_f8`` : décision demandée, branche ``nuit6/g3-bin``)."""

import json
import os
import unittest


class TestSavingIndicator(unittest.TestCase):
    def test_saving_message_translated(self):
        """Message de la barre d'état pendant l'enregistrement : traduit."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "cam2027", "i18n", "fr.json"), encoding="utf-8") as fp:
            fr = json.load(fp)
        self.assertTrue("Saving the project..." in fr)


if __name__ == "__main__":
    unittest.main()
