# SPDX-License-Identifier: LGPL-2.1-or-later
"""Usinage indexé 3+1 (constats rotatifs 16 à 23) : face qui ne regarde pas +Z refusée, géométrie automatique et
fonds par hauteur cherchés à l'angle de l'index, surface maillée entière à un index, copie tournée non enregistrée
et supprimée avec sa dernière opération, brut rond hors de l'axe A refusé à l'export, base None à un index,
pas de « A-0 »."""

import contextlib
import os
import tempfile
import unittest
import zipfile

import FreeCAD
import Part

from cam2027.i18n import UserError

V = FreeCAD.Vector


def _machine(direction="right_hand", center=(0.0, 0.0)):
    from cam2027.project.machine import MachineProfile, RotaryAxis

    m = MachineProfile("4ax", controller="grbl", post_processor="grbl",
                       post_processor_args="--no-show-editor --precision=3",
                       travel_x_mm=300.0, travel_y_mm=200.0, travel_z_mm=80.0)
    m.rotary = RotaryAxis(present=True, about="X", center_offset_mm=center, positive_direction=direction,
                          min_deg=-360.0, max_deg=360.0)
    return m


def _bar_project(tmp, shape, name="k3", direction="right_hand"):
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    step = os.path.join(tmp, name + ".step")
    shape.exportStep(step)
    lib = starter_library()
    proj = Project.create(name, lib, _machine(direction))
    part = proj.import_model(step, label="Bar").objects[0]
    proj.create_job([part], stock={"kind": "cylinder_x", "radius": 22.0, "length": 84.0, "x_start": -2.0,
                                   "center": (0.0, 0.0)})
    return proj, lib, part


def _bar4():
    bar = Part.makeBox(80, 30, 30, V(0, -15, -15))
    bar = bar.cut(Part.makeBox(15, 10, 5, V(5, -5, 10)))     # fond +Z à Z 10 -> A0
    bar = bar.cut(Part.makeBox(15, 5, 10, V(25, 10, -5)))    # fond +Y à Y 10 -> A90
    bar = bar.cut(Part.makeBox(15, 10, 5, V(45, -5, -15)))   # fond -Z à Z -10 -> A180
    return bar.cut(Part.makeBox(15, 5, 10, V(62, -15, -5)))  # fond -Y à Y -10 -> A270


def _floor(clone, axis, value, area=150.0):
    for i, f in enumerate(clone.Shape.Faces, 1):
        bb = f.BoundBox
        lo, hi = {"y": (bb.YMin, bb.YMax), "z": (bb.ZMin, bb.ZMax)}[axis]
        if f.Surface.__class__.__name__ == "Plane" and abs(lo - value) < 1e-6 and abs(hi - value) < 1e-6 \
                and abs(f.Area - area) < 1e-3:
            return "Face%d" % i
    raise AssertionError("no floor %s=%s" % (axis, value))


def _endmill(lib):
    t = [t for t in lib.search("3 mm flat end mill") if t.tool_type == "endmill"][0]
    return t, lib.assemblies_for_tool(t.id)[0], t.presets[0]


@contextlib.contextmanager
def _gui_stubs(msgs):
    """create_operation sans interface : messages enregistrés, éditeur non ouvert."""
    from cam2027.gui import commands, opeditor, panels

    class _B:
        stopped = False

    @contextlib.contextmanager
    def busy(*_a, **_k):
        yield _B()

    saved = (commands.busy, commands._warn, commands._info, commands._after_change, opeditor.open_editor,
             panels.refresh_project_panel)
    commands.busy = busy
    commands._warn = lambda m: msgs.append(("warn", m))
    commands._info = lambda m: msgs.append(("info", m))
    commands._after_change = lambda: None
    opeditor.open_editor = lambda *a, **k: msgs.append(("editor", None))
    panels.refresh_project_panel = lambda: None
    try:
        yield
    finally:
        (commands.busy, commands._warn, commands._info, commands._after_change, opeditor.open_editor,
         panels.refresh_project_panel) = saved


def _lowest_cut(op, x0, x1):
    zs = [c.Parameters["Z"] for c in op.Path.Commands if c.Name in ("G1", "G01") and "Z" in c.Parameters
          and "X" in c.Parameters and x0 <= c.Parameters["X"] <= x1]
    return min(zs) if zs else None


class TestIndexedFaceOrientation(unittest.TestCase):
    """[16] Une face plane sélectionnée doit regarder +Z une fois tournée."""

    def test_face_facing_down_or_sideways_refused(self):
        proj, lib, _part = _bar_project(tempfile.mkdtemp(), _bar4(), "k3o")
        clone = proj.job.Model.Group[0]
        side = _floor(clone, "y", 10.0)
        _t, asm, pre = _endmill(lib)
        for angle in (-90.0, 270.0, 180.0):
            with self.assertRaises(UserError) as cm:
                proj.add_operation("pocket2d", "S", asm.id, pre.id, base=[(clone, [side])],
                                   params={"StepDown": 2.0}, index_deg=angle)
            self.assertIn("A90", str(cm.exception), angle)  # le bon angle est donné
        self.assertEqual(proj.registry, {})
        op, _rec = proj.add_operation("pocket2d", "S", asm.id, pre.id, base=[(clone, [side])],
                                      params={"StepDown": 2.0}, index_deg=90.0)
        r = {x["name"]: x for x in proj.compute()}["S"]
        self.assertTrue(r["valid"])
        self.assertAlmostEqual(r["zmin"], 10.0, places=3)
        for angle in (-90.0, 180.0):  # réindexer : refusé, l'opération garde A90
            with self.assertRaises(UserError):
                proj.set_operation_index(op, angle)
            self.assertEqual(proj.registry[op.Name]["index_deg"], 90.0)
        proj.close()


class TestIndexedAutoGeometry(unittest.TestCase):
    """[17] [18] Géométrie automatique et fonds par hauteur cherchés sur la pièce tournée."""

    def test_auto_floor_at_index(self):
        from cam2027.gui import addop

        proj, lib, part = _bar_project(tempfile.mkdtemp(), _bar4(), "k3a")
        t, asm, pre = _endmill(lib)
        msgs = []
        with _gui_stubs(msgs):
            addop.create_operation(proj, "pocket2d", "", asm.id, pre.id, [], 90.0)
        self.assertFalse([m for m in msgs if m[0] == "warn"], msgs)
        ops = [proj.doc.getObject(n) for n in proj.registry]
        self.assertEqual(len(ops), 1, msgs)
        op = ops[0]
        self.assertEqual(op.Base[0][0].Name, part.Name + "_A90")
        clone = proj.job.Model.Group[0]
        self.assertEqual(list(op.Base[0][1]), [_floor(clone, "y", 10.0)])
        self.assertEqual(proj.operation_state(op), "computed")
        self.assertAlmostEqual(min(c.Parameters["Z"] for c in op.Path.Commands if "Z" in c.Parameters), 10.0, places=3)
        proj.close()

    def test_floor_heights_split_at_index(self):
        from cam2027.gui import addop

        bar = Part.makeBox(80, 30, 30, V(0, -15, -15))
        bar = bar.cut(Part.makeBox(15, 5, 10, V(10, 10, -5)))   # fond +Y à Y 10
        bar = bar.cut(Part.makeBox(15, 3, 10, V(40, 12, -5)))   # fond +Y à Y 12
        proj, lib, _part = _bar_project(tempfile.mkdtemp(), bar, "k3f")
        clone = proj.job.Model.Group[0]
        floors = [_floor(clone, "y", 10.0), _floor(clone, "y", 12.0)]
        t, asm, pre = _endmill(lib)
        msgs = []
        with _gui_stubs(msgs):
            addop.create_operation(proj, "pocket2d", "", asm.id, pre.id, [(clone, floors)], 90.0)
        ops = [proj.doc.getObject(n) for n in proj.registry]
        self.assertEqual(len(ops), 2, [o.Label for o in ops])
        deep = [o for o in ops if _lowest_cut(o, 10, 25) is not None]
        shallow = [o for o in ops if _lowest_cut(o, 40, 55) is not None]
        self.assertAlmostEqual(min(_lowest_cut(o, 10, 25) for o in deep), 10.0, places=3)
        self.assertAlmostEqual(min(_lowest_cut(o, 40, 55) for o in shallow), 12.0, places=3)
        proj.close()


class TestIndexedSurfaceWholePart(unittest.TestCase):
    """[19] Pièce entière à un index : refus immédiat, avant de construire la copie tournée (11 s figées sur la
    figurine). Une base ``[(copie, [])]`` est vidée par FreeCAD : la surface 3D usinerait la pièce à A0 après le
    G0 A90, d'où le refus maintenu (« à décider »)."""

    def test_mesh_surface_whole_part_refused_before_copy(self):
        from tests.test_rotary_speed import _mesh_project

        proj, surf, _mesh, _kind = _mesh_project("k3s")
        clone = proj.job.Model.Group[0]
        _t, asm, pre = _endmill(proj.library)
        for kind in ("surface3d", "waterline", "stockrough"):
            for base in (None, [(clone, [])]):
                with self.assertRaises(UserError):
                    proj.add_operation(kind, "S3", asm.id, pre.id, base=base, index_deg=90.0)
                self.assertIsNone(proj.doc.getObject(surf.Name + "_A90"), (kind, base))
        self.assertEqual(proj.registry, {})
        proj.close()

    def test_refusal_before_rotated_copy(self):
        proj, lib, part = _bar_project(tempfile.mkdtemp(), _bar4(), "k3r")
        clone = proj.job.Model.Group[0]
        _t, asm, pre = _endmill(lib)
        with self.assertRaises(UserError):
            proj.add_operation("pocket", "x", asm.id, pre.id, base=[(clone, [])], index_deg=90)
        self.assertIsNone(proj.doc.getObject(part.Name + "_A90"))
        proj.close()


class TestRotatedCopyStorage(unittest.TestCase):
    """[20] La copie tournée n'est pas enregistrée (remise à l'ouverture) et part avec sa dernière opération."""

    def test_not_saved_and_removed(self):
        from cam2027.project.project import Project

        tmp = tempfile.mkdtemp()
        proj, lib, part = _bar_project(tmp, _bar4(), "k3c")
        clone = proj.job.Model.Group[0]
        _t, asm, pre = _endmill(lib)
        side = _floor(clone, "y", 10.0)
        proj.add_operation("pocket2d", "S", asm.id, pre.id, base=[(clone, [side])], params={"StepDown": 2.0},
                           index_deg=90.0)
        proj.compute()
        path = os.path.join(tmp, "k3c.FCStd")
        proj.save(path)
        name = part.Name + "_A90"
        with zipfile.ZipFile(path) as z:
            self.assertFalse([n for n in z.namelist() if n.startswith(name + ".")], z.namelist())
        proj.close()
        proj = Project.open(path)
        copy = proj.doc.getObject(name)
        self.assertIsNotNone(copy)
        self.assertFalse(copy.Shape.isNull())
        face = copy.Shape.getElement(side)
        self.assertAlmostEqual(face.normalAt(*face.Surface.parameter(face.CenterOfMass)).z, 1.0, places=6)
        self.assertAlmostEqual(face.BoundBox.ZMin, 10.0, places=6)
        op = proj.doc.getObjectsByLabel("S")[0]
        r = {x["name"]: x for x in proj.compute()}["S"]
        self.assertTrue(r["valid"])
        self.assertAlmostEqual(r["zmin"], 10.0, places=3)
        path2 = os.path.join(tmp, "k3c-2.FCStd")  # rouvert puis enregistré : toujours sans la copie
        proj.save(path2)
        with zipfile.ZipFile(path2) as z:
            self.assertFalse([n for n in z.namelist() if n.startswith(name + ".")], z.namelist())
        proj.remove_operation(op)
        self.assertIsNone(proj.doc.getObject(name))
        # même angle de nouveau : copie refaite sous le même nom, opération juste
        op, _rec = proj.add_operation("pocket2d", "S", asm.id, pre.id, base=[(proj.job.Model.Group[0], [side])],
                                      params={"StepDown": 2.0}, index_deg=90.0)
        self.assertEqual(op.Base[0][0].Name, name)
        r = {x["name"]: x for x in proj.compute()}["S"]
        self.assertTrue(r["valid"])
        self.assertAlmostEqual(r["zmin"], 10.0, places=3)
        proj.set_operation_index(op, 0.0)  # réindexée à A0 : la copie A90 ne sert plus
        self.assertIsNone(proj.doc.getObject(name))
        proj.close()


class TestIndexedStockAxis(unittest.TestCase):
    """[21] Opérations indexées et brut rond hors de l'axe A : export refusé."""

    def test_round_stock_off_axis(self):
        from cam2027.project import project as projmod

        tmp = tempfile.mkdtemp()
        proj, lib, _part = _bar_project(tmp, _bar4(), "k3x")
        clone = proj.job.Model.Group[0]
        _t, asm, pre = _endmill(lib)
        proj.add_operation("pocket2d", "S", asm.id, pre.id, base=[(clone, [_floor(clone, "y", 10.0)])],
                           params={"StepDown": 2.0}, index_deg=90.0)
        proj.compute()
        _text, _a, issues = proj.preview_gcode()
        self.assertFalse([m for lvl, m in issues if lvl == "error"], issues)
        proj.set_machine(_machine(center=(0.0, 5.0)))
        proj.compute()
        _text, _a, issues = proj.preview_gcode()
        self.assertTrue(any(lvl == "error" and "A axis" in str(m) for lvl, m in issues), issues)
        with self.assertRaises(projmod.ExportBlocked):
            proj.export_gcode(os.path.join(tmp, "k3x.nc"), write_sheet=False)
        proj.close()


class TestIndexedApi(unittest.TestCase):
    """[22] base=None à un index : trous détectés sur la copie. [23] Main gauche : A0 sans signe moins."""

    def _holes(self):
        bar = Part.makeBox(80, 30, 30, V(0, -15, -15))
        bar = bar.cut(Part.makeCylinder(1.5, 10, V(20, 5, 0), V(0, 1, 0)))   # trou radial sur +Y
        return bar.cut(Part.makeCylinder(1.5, 10, V(50, 0, 5), V(0, 0, 1)))  # trou du dessus

    def _drill(self, lib):
        drills = [t for t in lib.search("drill") if t.tool_type == "drill"]
        d = min(drills, key=lambda t: abs(t.geometry.diameter - 3.0))
        return d, lib.assemblies_for_tool(d.id)[0], d.presets[0]

    def test_base_none_at_index(self):
        proj, lib, part = _bar_project(tempfile.mkdtemp(), self._holes(), "k3n")
        _d, asm, pre = self._drill(lib)
        op, _rec = proj.add_operation("drilling", "D90", asm.id, pre.id, base=None, index_deg=90.0)
        self.assertEqual(op.Base[0][0].Name, part.Name + "_A90")
        self.assertTrue(list(op.Base[0][1]))
        proj.close()

    def test_left_hand_zero(self):
        proj, lib, _part = _bar_project(tempfile.mkdtemp(), self._holes(), "k3l", direction="left_hand")
        _d, asm, pre = self._drill(lib)
        proj.add_operation("drilling", "D0", asm.id, pre.id, base=None, index_deg=0.0)
        proj.compute()
        text, _a, _i = proj.preview_gcode()
        a_moves = [l.strip() for l in text.splitlines() if l.startswith("G0") and " A" in l]
        self.assertEqual(a_moves, ["G0 A0.000"])
        proj.close()


class TestIndexedReview(unittest.TestCase):
    """Relecture Astra : angle conseillé dans la course, perçage d'un fond tourné vers le bas, ébauche dans le brut,
    centre effacé, sélection sur la pièce source, objet « Bloc_Arriere »."""

    def test_advised_angle_in_range(self):
        proj, lib, _part = _bar_project(tempfile.mkdtemp(), _bar4(), "k3g")
        m = _machine()
        m.rotary.min_deg, m.rotary.max_deg = 0.0, 360.0
        proj.set_machine(m)
        clone = proj.job.Model.Group[0]
        _t, asm, pre = _endmill(lib)
        with self.assertRaises(UserError) as cm:  # fond -Y : A-90 hors course, A270 conseillé
            proj.add_operation("pocket2d", "S", asm.id, pre.id, base=[(clone, [_floor(clone, "y", -10.0)])],
                               index_deg=90.0)
        self.assertIn("use A270", str(cm.exception))
        proj.close()

    def test_drill_planar_face_facing_down_refused(self):
        bar = Part.makeBox(80, 30, 30, V(0, -15, -15)).cut(Part.makeCylinder(1.5, 10, V(20, 5, 0), V(0, 1, 0)))
        proj, lib, _part = _bar_project(tempfile.mkdtemp(), bar, "k3d")
        clone = proj.job.Model.Group[0]
        bottom = _floor(clone, "y", 5.0, area=3.141592653589793 * 1.5 ** 2)  # fond du trou borgne ouvert sur +Y
        d = min([t for t in lib.search("drill") if t.tool_type == "drill"], key=lambda t: abs(t.geometry.diameter - 3))
        asm = lib.assemblies_for_tool(d.id)[0]
        with self.assertRaises(UserError):
            proj.add_operation("drilling", "D", asm.id, d.presets[0].id, base=[(clone, [bottom])], index_deg=-90.0)
        proj.close()

    def test_stockrough_refused_at_index(self):
        proj, lib, _part = _bar_project(tempfile.mkdtemp(), _bar4(), "k3k")
        clone = proj.job.Model.Group[0]
        _t, asm, pre = _endmill(lib)
        with self.assertRaises(UserError):
            proj.add_operation("stockrough", "R", asm.id, pre.id, base=[(clone, [_floor(clone, "y", 10.0)])],
                               index_deg=90.0)
        proj.close()

    def test_centre_erased_after_compute(self):
        proj, lib, _part = _bar_project(tempfile.mkdtemp(), _bar4(), "k3e")
        clone = proj.job.Model.Group[0]
        _t, asm, pre = _endmill(lib)
        proj.add_operation("pocket2d", "S", asm.id, pre.id, base=[(clone, [_floor(clone, "y", 10.0)])],
                           params={"StepDown": 2.0}, index_deg=90.0)
        proj.compute()
        m = _machine()
        m.rotary.center_offset_mm = None
        proj.set_machine(m)
        _text, _a, issues = proj.preview_gcode()
        self.assertTrue(any(lvl == "error" and "indexed operations" in str(msg) for lvl, msg in issues), issues)
        proj.close()

    def test_floors_selected_on_source_split(self):
        from cam2027.gui import addop

        bar = Part.makeBox(80, 30, 30, V(0, -15, -15))
        bar = bar.cut(Part.makeBox(15, 5, 10, V(10, 10, -5))).cut(Part.makeBox(15, 3, 10, V(40, 12, -5)))
        proj, lib, part = _bar_project(tempfile.mkdtemp(), bar, "k3p")
        clone = proj.job.Model.Group[0]
        floors = [_floor(clone, "y", 10.0), _floor(clone, "y", 12.0)]
        _t, asm, pre = _endmill(lib)
        with _gui_stubs([]):
            addop.create_operation(proj, "pocket2d", "", asm.id, pre.id, [(part, floors)], 90.0)
        self.assertEqual(len(proj.registry), 2)
        proj.close()

    def test_similar_name_is_not_a_rotated_copy(self):
        from cam2027.project import indexing

        proj, _lib, part = _bar_project(tempfile.mkdtemp(), _bar4(), "k3b")
        other = proj.doc.addObject("Part::Feature", part.Name + "_Arriere")
        other.Shape = part.Shape
        self.assertIs(indexing.source_of_rotated(proj.doc, other), other)
        mine = proj.doc.addObject("Part::Feature", part.Name + "_A90")  # nom d'une copie, objet de l'utilisateur
        mine.Shape = part.Shape
        indexing.purge_rotated(proj.doc)
        self.assertIsNotNone(proj.doc.getObject(part.Name + "_A90"))
        proj.close()


if __name__ == "__main__":
    unittest.main()
