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

    def test_feeds_kept_through_subdivision(self):
        import numpy
        import Path
        from cam2027.project import projection

        class Parabola(object):
            top = 20.0

            def __call__(self, xs, ys):
                return numpy.asarray(xs, dtype=float) ** 2

        cmds = [Path.Command("G0", {"X": 0.0, "Y": 0.0, "Z": 2.0}),
                Path.Command("G1", {"X": 0.0, "Y": 0.0, "Z": -1.0, "F": 100.0}),
                Path.Command("G1", {"X": 4.0, "F": 900.0})]
        out = projection.projected_commands(cmds, Parabola(), 0.0, sample=2.0, tolerance=0.01)
        lateral = [c.Parameters.get("F") for c in out if c.Name == "G1" and c.Parameters["X"] > 1e-9]
        self.assertGreater(len(lateral), 2)  # subdivisions sur la parabole
        self.assertEqual(set(lateral), {900.0})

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


def _reference_sweep(zmap, P0, P1, tool):
    """Carte par fenêtres communes (``_bottom``, segment par segment de 16), sans aucun chemin rapide."""
    import numpy

    P0, P1 = sim.split_segments(P0, P1, tool)
    for s0 in range(0, len(P0), 16):
        res = zmap._bottom(P0[s0:s0 + 16], P1[s0:s0 + 16], tool)
        if res is None:
            continue
        i0, i1, j0, j1, Z, _v = res
        numpy.minimum(zmap.top[i0:i1, j0:j1], Z.min(axis=0), out=zmap.top[i0:i1, j0:j1])


def _helix_segments():
    """Rampes d'hélice et leurs demi-tours plats du fond (``stockrough._helix``), plus des coupes quelconques."""
    import numpy
    from cam2027.project import stockrough

    segs = []
    for (cx, cy), z_from, z_to in (((8.0, 8.0), 6.0, 2.0), ((15.0, 12.0), 4.0, 1.5)):
        pts, _arcs = stockrough._helix((cx, cy), 2.5, z_from, z_to, 3.0)
        segs += list(zip(pts[:-1], pts[1:]))
    rng = numpy.random.RandomState(7)
    for _k in range(40):
        a = rng.uniform(2, 20, 2)
        b = a + rng.uniform(-4, 4, 2)
        z0, z1 = rng.uniform(1, 6, 2)
        segs.append(((a[0], a[1], z0), (b[0], b[1], z0 if _k % 2 else z1)))  # horizontales et pentes
    segs.append(((5.0, 5.0, 6.0), (5.0, 5.0, 1.0)))  # plongée
    segs.append(((3.0, 15.0, 5.0), (9.0, 15.0, 2.0)))  # pente non couverte
    segs.append(((9.0, 15.0, 3.0), (3.0, 15.0, 3.0)))  # horizontale aux mêmes XY, plus haute que son point bas
    P0 = numpy.array([q[0] for q in segs], dtype=float)
    P1 = numpy.array([q[1] for q in segs], dtype=float)
    return P0, P1


class TestSweepSameMap(unittest.TestCase):
    """[13] [14] [16] Rampes couvertes écartées, torique / conique à plat par capsules : même carte qu'avant."""

    PROFILES = [sim.ToolProfile("flat", 3.0), sim.ToolProfile("ball", 3.0),
                sim.ToolProfile("bull", 4.0, corner_radius=1.0),
                sim.ToolProfile("cone", 4.0, tip_diameter=0.4, included_angle_deg=90.0)]

    def test_same_map_all_profiles(self):
        import numpy

        P0, P1 = _helix_segments()
        for tool in self.PROFILES:
            new = sim.ZMap(0.0, 0.0, 24.0, 22.0, 8.0, 0.25)
            new.sweep_arrays(P0.copy(), P1.copy(), tool)
            ref = sim.ZMap(0.0, 0.0, 24.0, 22.0, 8.0, 0.25)
            _reference_sweep(ref, P0.copy(), P1.copy(), tool)
            numpy.testing.assert_allclose(new.top, ref.top, atol=1e-9, err_msg=tool.kind)

    def test_ramps_dropped_others_kept(self):
        import numpy

        P0, P1 = _helix_segments()
        Q0, Q1 = sim.drop_dominated(P0, P1)
        ramps = (P0[:, 2] != P1[:, 2]) & ((P0[:, 0] != P1[:, 0]) | (P0[:, 1] != P1[:, 1]))
        self.assertLess(len(Q0), len(P0) - 30)  # les rampes des deux hélices
        kept = {tuple(numpy.round(numpy.hstack([a, b]), 6)) for a, b in zip(Q0, Q1)}
        self.assertIn((3.0, 15.0, 5.0, 9.0, 15.0, 2.0), kept)  # horizontale plus haute : la pente reste
        self.assertIn((5.0, 5.0, 6.0, 5.0, 5.0, 1.0), kept)  # plongée
        self.assertEqual(len(Q0), len(P0) - int(ramps.sum()) + sum(
            1 for a, b, r in zip(P0, P1, ramps) if r and tuple(numpy.round(numpy.hstack([a, b]), 6)) in kept))


def _drop_ball_reference(shapes, lines, diameter, zmin):
    """Chute d'avant [48] : ``PathDropCutter`` passe par passe."""
    from cam2027.project import pencil

    ocl = pencil._ocl()
    stl = ocl.STLSurf()
    for shape in shapes:
        verts, tris = shape.copy(True, False).tessellate(0.01)
        for a, b, c in tris:
            va, vb, vc = verts[a], verts[b], verts[c]
            stl.addTriangle(ocl.Triangle(ocl.Point(va.x, va.y, va.z), ocl.Point(vb.x, vb.y, vb.z),
                                         ocl.Point(vc.x, vc.y, vc.z)))
    pdc = ocl.PathDropCutter()
    pdc.setSTL(stl)
    cutter = ocl.BallCutter(diameter, 50.0)  # gardée : OpenCamLib ne retient que son adresse
    pdc.setCutter(cutter)
    pdc.setZ(zmin)
    pdc.setSampling(pencil.SAMPLING)
    out = []
    for line in lines:
        path = ocl.Path()
        for a, b in zip(line[:-1], line[1:]):
            path.append(ocl.Line(ocl.Point(float(a[0]), float(a[1]), 0.0), ocl.Point(float(b[0]), float(b[1]), 0.0)))
        pdc.setPath(path)
        pdc.run()
        out.append([(p.x, p.y, p.z) for p in pdc.getCLPoints()])
    return out


class TestPencilDrop(unittest.TestCase):
    """[48] Chute de la boule en un seul calcul multi-fil : mêmes points, mêmes hauteurs."""

    def test_same_points_as_path_drop_cutter(self):
        import numpy
        from cam2027.project import pencil

        part = _fillets()
        rng = numpy.random.RandomState(5)
        lines = []
        for n in (2, 3, 9, 25):
            pts = numpy.cumsum(rng.uniform(-1.7, 1.7, (n, 2)), axis=0) + (30.0, 20.0)
            lines.append(pencil._resample(pts, 0.5))
        lines.append(numpy.array([[12.0, 9.0], [12.0, 9.0], [13.05, 9.0]]))  # morceau nul
        raw = _drop_ball_reference([part], lines, 2.0, -1.0)
        got = pencil.drop_ball([part], lines, 2.0, -1.0)
        ref = [pencil._simplify(p) for p in raw if len(p) >= 2]
        self.assertEqual(len(got), len(ref))
        for g, r in zip(got, ref):
            self.assertEqual(len(g), len(r))
            numpy.testing.assert_allclose(numpy.array(g), numpy.array(r), atol=1e-9)
        samples = sum(len(pencil._path_samples(l)) for l in lines)
        self.assertEqual(samples, sum(len(p) for p in raw))

    def test_simplify_and_resample_unchanged(self):
        import numpy
        from cam2027.project import pencil

        def simplify_ref(pts, tol=0.002):
            keep = [pts[0]]
            for i in range(1, len(pts) - 1):
                a, b, c = keep[-1], pts[i], pts[i + 1]
                ab = [b[k] - a[k] for k in range(3)]
                ac = [c[k] - a[k] for k in range(3)]
                lac = math.sqrt(sum(v * v for v in ac))
                if lac < 1e-9:
                    continue
                cross = [ab[1] * ac[2] - ab[2] * ac[1], ab[2] * ac[0] - ab[0] * ac[2], ab[0] * ac[1] - ab[1] * ac[0]]
                if math.sqrt(sum(v * v for v in cross)) / lac > tol:
                    keep.append(b)
            keep.append(pts[-1])
            return keep

        def resample_ref(line, spacing):
            out = [line[0]]
            for a, b in zip(line[:-1], line[1:]):
                n = max(1, int(math.ceil(float(numpy.hypot(*(b - a))) / spacing)))
                for k in range(1, n + 1):
                    out.append(a + (b - a) * (k / float(n)))
            return numpy.array(out)

        rng = numpy.random.RandomState(11)
        for n in (3, 10, 400):
            t = numpy.linspace(0, 6, n)
            pts = [tuple(v) for v in numpy.c_[t, numpy.sin(t) * (rng.rand(n) > 0.3), 0.001 * rng.rand(n)].tolist()]
            self.assertEqual(pencil._simplify(pts), simplify_ref(pts))
            line = numpy.cumsum(rng.uniform(-2, 2, (n, 2)), axis=0)
            line[1] = line[0]  # morceau nul
            numpy.testing.assert_array_equal(pencil._resample(line, 0.5), resample_ref(line, 0.5))


class TestMeshSurfaceTriangles(unittest.TestCase):
    """[47] Surface 3D issue d'un maillage : ses triangles viennent du maillage, sans triangulation, même carte."""

    def setUp(self):
        import MeshPart
        from cam2027.project import importers

        self.doc = FreeCAD.newDocument("C3Mesh")
        self.mesh = self.doc.addObject("Mesh::Feature", "Cap")
        cap = Part.makeSphere(10).common(Part.makeBox(30, 30, 30, V(-15, -15, 0)))
        self.mesh.Mesh = MeshPart.meshFromShape(cap, LinearDeflection=0.2)
        self.mesh.Placement = FreeCAD.Placement(V(5, 0, 0), FreeCAD.Rotation())
        self.surface = importers.mesh_to_surface(self.doc, self.mesh)
        self.clone = importers.surface_clone(self.surface)
        self.clone.Placement = FreeCAD.Placement(V(1, 2, 3), FreeCAD.Rotation(V(0, 0, 1), 30))
        self.doc.recompute()
        sim._TESSELLATIONS[:] = []

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)
        sim._TESSELLATIONS[:] = []

    def _heights(self, shapes):
        z = sim.ZMap(-20.0, -20.0, 25.0, 25.0, 20.0, 0.25)
        return sim.model_heights(z, shapes)

    def test_same_heights_from_the_mesh(self):
        import numpy

        shapes = [self.surface.Shape, self.clone.Shape]
        for shape in shapes:
            self.assertIsNotNone(sim._mesh_source(shape))
        fast = self._heights(shapes)
        sim._TESSELLATIONS[:] = []
        saved = sim._mesh_source
        sim._mesh_source = lambda shape: None  # triangulation par OpenCascade, comme avant
        try:
            slow = self._heights(shapes)
        finally:
            sim._mesh_source = saved
        numpy.testing.assert_array_equal(numpy.isfinite(fast), numpy.isfinite(slow))
        ok = numpy.isfinite(slow)
        self.assertGreater(ok.sum(), 1000)
        numpy.testing.assert_allclose(fast[ok], slow[ok], atol=1e-9)

    def test_edited_mesh_not_used(self):
        import Mesh

        points, facets = self.mesh.Mesh.Topology
        points = [V(p) for p in points]
        k = facets[-1][0]
        points[k] = points[k] + V(0, 0, 6)  # dernière facette relevée après la conversion
        self.mesh.Mesh = Mesh.Mesh([[points[i] for i in f] for f in facets])
        self.mesh.Placement = FreeCAD.Placement()  # Topology : placement déjà compris dans les points
        self.assertIsNone(sim._mesh_source(self.clone.Shape))

    def test_moved_mesh_not_used(self):
        self.mesh.Placement = FreeCAD.Placement(V(9, 0, 0), FreeCAD.Rotation())
        self.assertIsNone(sim._mesh_source(self.clone.Shape))
        self.assertIsNone(sim._mesh_source(Part.makeBox(1, 1, 1)))


if __name__ == "__main__":
    unittest.main()
