# SPDX-License-Identifier: LGPL-2.1-or-later
"""Garde-fou du lanceur ``run_all.py`` : FreeCADCmd peut finir avec le code 0 sans rien afficher quand un script lève
une exception. Un module de test qui ne se charge pas doit compter comme un ÉCHEC (et non disparaître de la suite),
et le verdict est la ligne finale « RESULT: OK/FAIL » avec le nombre de tests lancés."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class TestRunAllGuard(unittest.TestCase):
    def test_broken_module_is_a_failure(self):
        from tests import run_all_guard

        tmp = tempfile.mkdtemp()
        with open(os.path.join(tmp, "test_dummy_broken_guard.py"), "w", encoding="utf-8") as fp:
            fp.write("raise RuntimeError('module de test volontairement cassé')\n")
        sys.path.insert(0, tmp)
        try:
            suite, broken = run_all_guard.load_suite(["test_dummy_broken_guard"], package=None)
        finally:
            sys.path.remove(tmp)
            sys.modules.pop("test_dummy_broken_guard", None)
        self.assertEqual([name for name, _tb in broken], ["test_dummy_broken_guard"])
        result = unittest.TestResult()
        suite.run(result)
        self.assertEqual(len(result.errors), 1)  # le module cassé est une erreur de la suite, pas un silence
        self.assertIn("volontairement", result.errors[0][1])

    def test_verdict_line(self):
        from tests import run_all_guard

        ok = unittest.TestResult()
        ok.testsRun = 12
        self.assertEqual(run_all_guard.verdict(ok), "RESULT: OK (12 tests)")
        bad = unittest.TestResult()
        bad.testsRun = 12
        bad.errors.append((None, "x"))
        self.assertEqual(run_all_guard.verdict(bad), "RESULT: FAIL (12 tests, 0 failures, 1 errors)")
        empty = unittest.TestResult()
        self.assertEqual(run_all_guard.verdict(empty), "RESULT: FAIL (0 tests)")  # rien lancé = échec


if __name__ == "__main__":
    unittest.main()
