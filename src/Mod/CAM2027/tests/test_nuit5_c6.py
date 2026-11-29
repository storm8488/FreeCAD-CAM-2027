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


class BulkParseTest(unittest.TestCase):
    """Constat 43 : un nombre suivi de lettres, ou un entier à décimales, est refusé au lieu d'être tronqué."""

    def test_rejected(self):
        from cam2027.project.bulkedit import parse
        for kind, text in (("int", "2.7"), ("float", "0.5abc"), ("float", "3 mm"), ("percent", "50abc"),
                           ("int", "3x"), ("int", "1e309"), ("float", "1e309"), ("float", "-1e309")):
            with self.assertRaises(ValueError, msg="%s %r" % (kind, text)):
                parse(kind, text)

    def test_accepted(self):
        from cam2027.project.bulkedit import parse
        self.assertEqual(parse("int", "3"), 3)
        self.assertEqual(parse("int", "3.0"), 3)
        self.assertIsInstance(parse("int", "3.0"), int)
        self.assertEqual(parse("float", "0,5"), 0.5)
        self.assertEqual(parse("float", "-1e-2"), -0.01)
        self.assertEqual(parse("percent", "40 %"), 40)
        self.assertEqual(parse("length", "3 mm"), 3.0)


class BulkApplyTest(unittest.TestCase):
    """Constat 39 : une valeur refusée par une des opérations n'en modifie aucune."""

    def test_refused_value_writes_nothing(self):
        import FreeCAD
        from cam2027.project import bulkedit
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library
        from tests.test_nuit_s3 import machine, make_two_pocket_part, planar_face_at

        tmp = tempfile.mkdtemp(prefix="cam2027-c6-")
        self.addCleanup(shutil.rmtree, tmp, True)
        step = os.path.join(tmp, "two_pockets.step")
        make_two_pocket_part(step)
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        lib = starter_library()
        proj = Project.create("C6 bulk", lib, machine())
        self.addCleanup(proj.close)
        part = proj.import_model(step, label="Plate").objects[0]
        proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        clone = proj.job.Model.Group[0]
        endmill = lib.search("6 mm flat end mill")[0]
        asm = lib.assemblies_for_tool(endmill.id)[0]
        pid = endmill.presets[0].id
        floor = planar_face_at(clone, 6.0, 600.0)
        ops = [proj.add_operation("pocket", "Pocket", asm.id, pid, base=[(clone, [floor])])[0],
               proj.add_operation("adaptive", "Adaptive", asm.id, pid, base=[(clone, [floor])])[0]]
        before = [(float(o.ClearanceHeight.getValueAs("mm")), float(o.StepOver)) for o in ops]
        reg_before = json.dumps(proj.registry, sort_keys=True, default=str)
        with self.assertRaises(ValueError):
            bulkedit.apply(proj, ops, {"StepOver": 0, "ClearanceHeight": 40.0})
        self.assertEqual([(float(o.ClearanceHeight.getValueAs("mm")), float(o.StepOver)) for o in ops], before)
        self.assertEqual(json.dumps(proj.registry, sort_keys=True, default=str), reg_before)
        # opérations passées en itérateur : vérifiées puis écrites (Astra)
        bulkedit.apply(proj, iter(ops), {"ClearanceHeight": 41.0})
        self.assertEqual([float(o.ClearanceHeight.getValueAs("mm")) for o in ops], [41.0, 41.0])
        # recouvrement réel (3D) d'abord, entier (poche) ensuite : la ligne prend le genre le plus strict (Astra)
        surf = proj.add_operation("surface3d", "Surface", asm.id, pid, base=[(clone, [])])[0]
        kinds = {}
        from cam2027.project import operations as opsmod
        for op in (surf, ops[0]):
            kinds[op.Label] = opsmod.param_kind(op, "StepOver")[0]
        row = next((r for r in bulkedit.compare(proj, [surf, ops[0]]) if r["name"] == "StepOver"), None)
        self.assertEqual(sorted(kinds.values()), ["float", "percent"])  # cas visé présent
        self.assertIsNotNone(row)
        self.assertEqual(row["kind"], "percent", kinds)
        bulkedit.apply(proj, [surf, ops[0]], {"StepOver": bulkedit.parse(row["kind"], "12")})
        self.assertEqual(int(ops[0].StepOver), 12)


def _reference_stats(path):
    """Lecture commande par commande d'avant C6 (référence du résultat)."""
    from cam2027.project.operations import _CUTTING_CODES

    cmds = path.Commands
    feeds, axes, bbox, cutting = set(), set(), {}, 0
    for c in cmds:
        if c.Name in _CUTTING_CODES:
            cutting += 1
        params = c.Parameters
        if "F" in params:
            feeds.add(round(float(params["F"]) * 60.0, 3))
        for k, v in params.items():
            if k in ("X", "Y", "Z", "A", "B", "C"):
                axes.add(k)
                lo, hi = bbox.get(k, (v, v))
                bbox[k] = (min(lo, v), max(hi, v))
    return {"commands": len(cmds), "cutting": cutting, "feeds": sorted(feeds), "axes": sorted(axes),
            "gcodes": sorted(set(c.Name for c in cmds)), "bbox": bbox, "length_mm": float(path.Length)}


class PathStatsTest(unittest.TestCase):
    """Constat 49 : statistiques du parcours lues plus vite, même résultat (ordre des axes compris)."""

    def test_same_as_reference(self):
        import random

        import Path
        from cam2027.project import operations

        rnd = random.Random(4)
        for n in (0, 1, 500):
            cmds = [Path.Command("(comment)"), Path.Command("G0", {"Z": 5.0})] if n else []
            for i in range(n):
                name = rnd.choice(("G0", "G1", "G2", "G3", "G81", "M3", "G1"))
                params = {k: rnd.uniform(-50, 50) for k in rnd.sample(("X", "Y", "Z", "A", "I", "J", "F"), 3)}
                cmds.append(Path.Command(name, params))
            path = Path.Path(cmds)
            operations._PATH_STATS.clear()
            got = operations.path_stats(path)
            want = _reference_stats(path)
            self.assertEqual(got, want)
            self.assertEqual(list(got["bbox"]), list(want["bbox"]))


if __name__ == "__main__":
    unittest.main()
