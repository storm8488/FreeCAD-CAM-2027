# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux C3 (nuit 5, audit des opérations 3D et de la simulation) : corps voisins vus par la reprise des angles et la
finition à crête constante, avance des projections, empreinte de la reprise de matière, balayages plus rapides à
carte identique, chute de la boule groupée."""

import math
import unittest

import FreeCAD
import Part

from cam2027.project.project import Project
from cam2027.project import sim
from cam2027.tools.library import starter_library
from cam2027.tools.model import ToolDefinition, ToolAssembly, CuttingPreset
from cam2027.gui.commands import default_params
from cam2027.project.machine import MachineProfile

V = FreeCAD.Vector


def _tool(lib, name, ttype, dia, corner=None):
    holder = next(iter(lib.holders.values()))
    g = dict(diameter=dia, shank_diameter=max(3.0, dia), overall_length=50, flute_length=max(15.0, 3 * dia))
    if corner:
        g["corner_radius"] = corner
    tool = lib.add_tool(ToolDefinition(name, ttype, g, flute_count=2))
    tool.add_preset(CuttingPreset("Test", usage="finishing", material="wood", spindle_rpm=18000, feed_mm_min=1200,
                                  plunge_feed_mm_min=400, axial_engagement_mm=3.0, radial_engagement_mm=dia * 0.4))
    n = 1 + max(a.output.tool_number for a in lib.assemblies.values())
    asm = lib.add_assembly(ToolAssembly("T%d %s" % (n, name), tool.id, holder.id, stickout=35.0,
                                        output={"tool_number": n, "manual_tool_change": True}))
    return tool, asm.id


def _two_bodies(name, shape_a, shape_b, dia):
    FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
    lib = starter_library()
    tool, asm = _tool(lib, "C3 ball %g" % dia, "ballend", dia)
    proj = Project.create(name, lib, MachineProfile("t", controller="grbl", post_processor="grbl",
                                                    post_processor_args="--no-show-editor --precision=3"))
    a = proj.doc.addObject("Part::Feature", "BodyA")
    a.Shape = shape_a
    b = proj.doc.addObject("Part::Feature", "BodyB")
    b.Shape = shape_b
    proj.doc.recompute()
    proj.create_job([a, b], stock={"kind": "box_margins", "xy": 3.0, "z_top": 1.0, "z_bottom": 0.0})
    return proj, tool, asm, a


def _cut_points(op):
    return [(c.Parameters.get("X"), c.Parameters.get("Y"), c.Parameters.get("Z")) for c in op.Path.Commands
            if c.Name == "G1" and None not in (c.Parameters.get("X"), c.Parameters.get("Y"), c.Parameters.get("Z"))]


def _fillets():
    box = Part.makeBox(60, 40, 20)
    s = box.cut(Part.makeBox(40, 24, 10, V(10, 8, 10)))
    edges = [e for e in s.Edges if 10 - 1e-6 <= e.BoundBox.XMin and e.BoundBox.XMax <= 50 + 1e-6
             and 8 - 1e-6 <= e.BoundBox.YMin and e.BoundBox.YMax <= 32 + 1e-6 and e.BoundBox.ZMax < 20 - 1e-6]
    return s.makeFillet(2.0, edges)


class TestNeighbourBodies(unittest.TestCase):
    """[10] [11] Une face d'un corps choisie : les autres corps du job restent des obstacles."""

    def _run(self, kind, shape_a, shape_b, dia, params):
        proj, tool, asm, a = _two_bodies("C3" + kind, shape_a, shape_b, dia)
        try:
            p = default_params(kind, tool, tool.presets[0].resolve(tool))
            p.update(params)
            op, _r = proj.add_operation(kind, "Op", asm, tool.presets[0].id, base=[(a, ["Face1"])], params=p)
            proj.compute()
            return _cut_points(op)
        finally:
            proj.close()

    def test_pencil_does_not_cut_through_the_other_body(self):
        block = Part.makeBox(8, 8, 6, V(12, 10, 10))  # posé au fond de la poche à congés du corps A
        pts = self._run("pencil", _fillets(), block, 2.0, {"ReferenceDiameter": 8.0})
        self.assertTrue(pts)
        # pointe de la boule Ø2 à l'intérieur du bloc (X 12-20, Y 10-18, Z < 16) : la boule traverse le corps B
        inside = [q for q in pts if 12.5 < q[0] < 19.5 and 10.5 < q[1] < 17.5 and q[2] < 15.9]
        self.assertEqual(inside, [])

    def test_scallop_follows_the_other_body(self):
        plate = Part.makeBox(60, 40, 5)
        cap = Part.makeSphere(15, V(30, 20, -3)).common(Part.makeBox(60, 40, 30, V(0, 0, 5)))
        pts = self._run("scallop", plate, cap, 6.0, {"ScallopHeight": 0.1})
        near = [q[2] for q in pts if math.hypot(q[0] - 30.0, q[1] - 20.0) < 2.0]
        self.assertTrue(near)
        self.assertGreater(min(near), 11.5)  # sommet de la calotte B à Z 12 ; à plat à Z 5 : à travers la calotte


class _FlatSurface(object):
    top = 0.0

    def __call__(self, xs, ys):
        import numpy

        return numpy.zeros(len(xs))


class TestProjectionFeeds(unittest.TestCase):
    """[12] Chaque coupe projetée garde l'avance de sa commande à plat (plongée / coupe)."""

    def _feeds(self, cmds):
        from cam2027.project import projection

        out = projection.projected_commands(cmds, _FlatSurface(), 0.0, sample=1.0)
        return [(round(c.Parameters["X"], 3), round(c.Parameters["Y"], 3), round(c.Parameters["Z"], 3),
                 c.Parameters.get("F")) for c in out if c.Name == "G1"]

    def test_plunge_and_cut_feeds_kept(self):
        import Path

        cmds = [Path.Command("G0", {"X": 0.0, "Y": 0.0, "Z": 2.0}),
                Path.Command("G1", {"X": 0.0, "Y": 0.0, "Z": -1.0, "F": 400.0}),
                Path.Command("G1", {"X": 4.0, "Y": 0.0, "F": 1200.0}),
                Path.Command("G1", {"Y": 4.0}),  # avance modale
                Path.Command("G0", {"Z": 2.0}),
                Path.Command("G0", {"X": 0.0, "Y": 4.0}),
                Path.Command("G1", {"Z": -1.0, "F": 400.0})]
        g1 = self._feeds(cmds)
        plunges = [q for q in g1 if q[0] == 0.0 and q[1] in (0.0, 4.0)]
        sides = [q for q in g1 if q not in plunges]
        self.assertTrue(plunges and sides)
        self.assertEqual({q[3] for q in plunges}, {400.0})
        self.assertEqual({q[3] for q in sides}, {1200.0})


class TestSurfaceHeightsReuse(unittest.TestCase):
    """[15] Un seul arbre de triangles par ``SurfaceHeights`` (plusieurs appels) : mêmes hauteurs qu'à neuf."""

    def test_same_heights_and_one_tree(self):
        import numpy
        from cam2027.project import projection

        dome = Part.makeSphere(10, V(0, 0, 0)).common(Part.makeBox(30, 30, 20, V(-15, -15, 0)))
        rng = numpy.random.RandomState(3)
        calls = [rng.uniform(-12, 12, (n, 2)) for n in (50, 7, 30, 1, 64)]
        reused = projection.SurfaceHeights([dome], deflection=0.05)
        first = None
        saved = projection.REUSE_POINTS
        try:
            for limit in (10 ** 6, 40):  # sans remise à neuf, puis avec
                projection.REUSE_POINTS = limit
                reused = projection.SurfaceHeights([dome], deflection=0.05)
                for pts in calls:
                    got = reused(pts[:, 0], pts[:, 1])
                    ref = projection.SurfaceHeights([dome], deflection=0.05)(pts[:, 0], pts[:, 1])
                    self.assertEqual(len(got), len(pts))
                    numpy.testing.assert_array_equal(numpy.isnan(got), numpy.isnan(ref))
                    ok = ~numpy.isnan(ref)
                    numpy.testing.assert_allclose(got[ok], ref[ok], atol=1e-9)
                    if limit == 10 ** 6:
                        first = reused._bdc if first is None else first
                        self.assertIs(reused._bdc, first)  # arbre construit une fois
        finally:
            projection.REUSE_POINTS = saved


class _Bounds(object):
    def stock_bounds(self):
        return {"xmin": 0.0, "xmax": 10.0}


class TestRestFingerprint(unittest.TestCase):
    """[17] L'empreinte de la reprise ne relit pas le G-code d'une opération précédente inchangée."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("C3Rest")
        self.op = self.doc.addObject("Path::Feature", "Prev")
        self.op.Path = _square_path(1.0)

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def test_digest_kept_until_path_changes(self):
        from cam2027.project import rest, operations as opsmod

        fp = rest._fingerprint(_Bounds(), [self.op], 0.25, 3.0)
        entry = opsmod.path_cache(self.op)
        self.assertIn("digest", entry)  # relu une fois, gardé
        entry["digest"] = b"cached"
        self.assertNotEqual(rest._fingerprint(_Bounds(), [self.op], 0.25, 3.0), fp)  # valeur gardée utilisée
        self.op.Path = _square_path(2.0)
        fp2 = rest._fingerprint(_Bounds(), [self.op], 0.25, 3.0)
        self.assertNotEqual(fp2, fp)
        self.op.Path = _square_path(1.0)
        self.assertEqual(rest._fingerprint(_Bounds(), [self.op], 0.25, 3.0), fp)  # même parcours, même empreinte


def _square_path(size):
    import Path

    return Path.Path([Path.Command("G0", {"X": 0.0, "Y": 0.0, "Z": 5.0}), Path.Command("G1", {"Z": -1.0, "F": 5.0}),
                      Path.Command("G1", {"X": size, "F": 10.0}), Path.Command("G1", {"Y": size})])


if __name__ == "__main__":
    unittest.main()
