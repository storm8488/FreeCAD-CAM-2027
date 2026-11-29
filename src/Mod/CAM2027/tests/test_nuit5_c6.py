# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux C6 (nuit 5) : corrections de l'audit (bibliothèque avec BOM, édition groupée)."""

import json
import os
import shutil
import tempfile
import unittest

BOM = b"\xef\xbb\xbf"


class BomTest(unittest.TestCase):
    """Constat 35 : un fichier JSON réenregistré par le Bloc-notes commence par un BOM UTF-8."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _write(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as fp:
            fp.write(BOM + json.dumps(data).encode("utf-8"))
        return path

    def test_library_with_bom_is_read(self):
        from cam2027.tools.library import load_or_recover, starter_library
        lib0 = starter_library()
        path = self._write("lib.json", lib0.to_dict())
        lib, warning = load_or_recover(path)
        self.assertIsNone(warning)
        self.assertEqual(json.dumps(lib.to_dict(), sort_keys=True), json.dumps(lib0.to_dict(), sort_keys=True))
        self.assertEqual([n for n in os.listdir(self.dir) if "unreadable" in n], [])

    def test_template_with_bom_is_read(self):
        from cam2027.project import templates
        path = self._write("t" + templates.EXTENSION,
                           {"format": templates.FORMAT, "version": templates.VERSION, "name": "x",
                            "operations": [], "skipped": []})
        self.assertEqual(templates.load(path)["name"], "x")

    def test_fusion_json_with_bom_is_read(self):
        from cam2027.tools.fusion_import import _read_json
        path = self._write("f.json", {"data": []})
        self.assertEqual(_read_json(path), {"data": []})


if __name__ == "__main__":
    unittest.main()
