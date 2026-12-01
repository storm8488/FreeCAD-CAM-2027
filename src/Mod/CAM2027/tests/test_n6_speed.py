# SPDX-License-Identifier: LGPL-2.1-or-later
"""Optimisations 4 axes de la nuit 6 (lot C) : mêmes résultats, moins de calcul (banc ``bench_n6_4axes.py``)."""

import builtins
import unittest


class TestOclModuleCached(unittest.TestCase):
    def test_no_import_after_the_first_call(self):
        """OpenCamLib trouvé une fois : les appels suivants ne repassent pas par l'import (FreeCAD 1.1.4 n'a pas de
        module ``ocl`` : chaque appel refouillait tout ``sys.path`` avant ``opencamlib``, ~20 ms, à chaque angle)."""
        from cam2027.project import scallop

        first = scallop.ocl_module()
        seen = []
        real = builtins.__import__

        def spy(name, *a, **kw):
            seen.append(name)
            return real(name, *a, **kw)

        builtins.__import__ = spy
        try:
            again = [scallop.ocl_module() for _k in range(5)]
        finally:
            builtins.__import__ = real
        self.assertTrue(all(m is first for m in again))
        self.assertEqual([n for n in seen if n in ("ocl", "opencamlib")], [])


if __name__ == "__main__":
    unittest.main()
