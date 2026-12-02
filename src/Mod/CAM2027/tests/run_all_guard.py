# SPDX-License-Identifier: LGPL-2.1-or-later
"""Garde-fous de ``run_all.py`` : un module de test qui ne se charge pas devient une erreur de la suite (FreeCADCmd
peut finir avec le code 0 sans rien afficher sur une exception), et le verdict est une ligne « RESULT: OK/FAIL »."""

import traceback
import unittest


def _broken_case(name, tb):
    class ModuleLoadFailure(unittest.TestCase):
        def runTest(self):
            raise RuntimeError("module de test %s non chargé :\n%s" % (name, tb))

    ModuleLoadFailure.__name__ = "ModuleLoadFailure_%s" % name
    return ModuleLoadFailure()


def load_suite(names, package="tests"):
    """Suite des modules ``names`` ; un module qui lève à l'import y figure comme une erreur.
    Retourne ``(suite, [(nom, trace)])``."""
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    broken = []
    for name in names:
        try:
            module = __import__(("%s.%s" % (package, name)) if package else name, fromlist=["*"])
            suite.addTests(loader.loadTestsFromModule(module))
        except BaseException:  # noqa: B902 - SystemExit compris : jamais de module avalé en silence
            tb = traceback.format_exc()
            broken.append((name, tb))
            suite.addTest(_broken_case(name, tb))
    return suite, broken


def verdict(result):
    """Ligne finale à lire pour le verdict (jamais le seul code de retour)."""
    if result.testsRun and result.wasSuccessful():
        return "RESULT: OK (%d tests)" % result.testsRun
    if not result.testsRun:
        return "RESULT: FAIL (0 tests)"
    return "RESULT: FAIL (%d tests, %d failures, %d errors)" % (result.testsRun, len(result.failures),
                                                                len(result.errors))
