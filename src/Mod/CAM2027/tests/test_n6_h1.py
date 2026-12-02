# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, H1 : menu Fichier et retour de l'enregistrement (Astra C087-C093).

Essai d'interface réel (``tests/gui_n6_h1.py``, copie du projet 4 axes de la carpe ``astra-m1.FCStd``) :
Fichier > Enregistrer sous... ouvre son dialogue en 0,2-0,3 s (``QAction.trigger``, clic QTest, clics par messages
Windows postés, menu resté ouvert 20 à 50 s, fenêtre active ou non ; dialogue natif : 0,24-0,37 s) ; Fichier > Fermer
pose la question « Document non enregistré ». Les échecs d'Astra (C087-C089, C092, C093) viennent du pilote, voir
le bilan H1.

C091 est réel : après Entrée dans le dialogue, l'onglet perd son astérisque (3,2 s) mais le titre et l'indicateur
« non enregistré » ne changent qu'au retour de la commande (4,1 s), et aucun message ne confirme l'enregistrement.
Correctif : à la fin de l'écriture d'un projet Fraiz sous son propre nom (pas une copie de secours), message
« Projet enregistré : <fichier> » dans la barre d'état, document, titre et indicateur marqués enregistrés tout de
suite (``recovery._notify_saved``)."""

import json
import os
import shutil
import tempfile
import unittest

import FreeCAD


class TestSavedFeedback(unittest.TestCase):
    def setUp(self):
        from cam2027.project import recovery
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        self.recovery = recovery
        self.tmp = tempfile.mkdtemp(prefix="h1-")
        self.proj = Project.create("H1Save", starter_library())
        self.calls = []
        self.real = getattr(recovery, "_notify_saved", None)
        recovery._notify_saved = lambda doc, filename: self.calls.append((doc.Name, os.path.basename(filename)))
        recovery.install_fast_save()

    def tearDown(self):
        if self.real is not None:
            self.recovery._notify_saved = self.real
        self.proj.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_save_as_notified(self):
        """Enregistrer sous / Enregistrer : retour donné une fois, avec le fichier écrit."""
        self.proj.save(os.path.join(self.tmp, "a.FCStd"))
        self.assertEqual(self.calls, [(self.proj.doc.Name, "a.FCStd")])
        self.proj.save()
        self.assertEqual(self.calls[-1], (self.proj.doc.Name, "a.FCStd"))
        self.assertEqual(len(self.calls), 2)

    def test_copy_not_notified(self):
        """Copie (copie de secours avant un calcul, Enregistrer une copie) : le projet n'est pas enregistré, aucun
        retour « enregistré »."""
        self.proj.save(os.path.join(self.tmp, "b.FCStd"))
        del self.calls[:]
        self.proj.doc.saveCopy(os.path.join(self.tmp, "b-copie.FCStd"))
        self.assertEqual(self.calls, [])

    def test_other_documents_not_notified(self):
        """Document qui n'est pas un projet Fraiz : rien."""
        doc = FreeCAD.newDocument("H1Other")
        try:
            doc.saveAs(os.path.join(self.tmp, "c.FCStd"))
        finally:
            FreeCAD.closeDocument(doc.Name)
        self.assertEqual(self.calls, [])

    def test_message_translated(self):
        """Message de confirmation : une seule ligne, traduit."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "cam2027", "i18n", "fr.json"), encoding="utf-8") as fp:
            fr = json.load(fp)
        self.assertEqual(fr.get("Project saved: {file}"), "Projet enregistré : {file}")
        from cam2027 import i18n

        previous = i18n.language()
        i18n.set_language("fr")
        try:
            self.assertEqual(self.recovery.saved_message("C:/x/astra-m1.FCStd"), "Projet enregistré : astra-m1.FCStd")
        finally:
            i18n.set_language(previous)


if __name__ == "__main__":
    unittest.main()
