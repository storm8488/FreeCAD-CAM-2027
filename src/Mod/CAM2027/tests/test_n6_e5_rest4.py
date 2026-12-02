# SPDX-License-Identifier: LGPL-2.1-or-later
"""Night 6 E5: 4-axis rest machining (``rotary4_rest``).

A finer tool machines only the zones where the previous operations of the program leave excess stock on the part,
located by the 4-axis material check (remaining-radius map of ``sim_rotary``): cuts only there, no gouge, excess
removed; operation list / dialog / export / stale state like the other 4-axis operations."""

import json
import math
import os
import unittest

import FreeCAD
import Part

from cam2027.i18n import UserError
from cam2027.project import rotary, sim_rotary
from tests.test_n6_post4 import FIGURINE
from tests.test_nuit5_c3 import _tool
from tests.test_nuit5_c4 import _app
from tests.test_v4_v1 import _project

SMALL = "2 mm ball end mill"


def tips(moves, radius):
    """Tool tip of each feed move in the part frame: ``(x, theta, r)`` (theta in [0, 2 pi))."""
    out = []
    for m in moves:
        if m[0] == "rapid":
            continue
        dy = m[4] if len(m) > 4 else 0.0
        h = radius + m[3]
        out.append((m[1], (m[2] / radius + math.atan2(dy, h)) % (2.0 * math.pi), math.hypot(dy, h)))
    return out


def near_flagged(stock, flagged, x, theta, r, reach):
    """A flagged cell lies within ``reach`` (mm, in X and along the arc at radius ``r``) of ``(x, theta)``."""
    import numpy as np

    rows = np.abs(stock.xs - x) <= reach + stock.res_x
    d = np.abs((stock.ts - theta + math.pi) % (2.0 * math.pi) - math.pi)
    cols = d * max(r, 1e-6) <= reach + stock.res_t * max(r, 1e-6)
    return bool(flagged[np.ix_(rows, cols)].any())


class TestRestMoves(unittest.TestCase):
    """``rest4_moves`` on a cylinder R8 with a known excess patch: cuts only around the patch, tip on the part,
    approach above the remaining stock, engagement = excess thickness."""

    def setUp(self):
        import numpy as np

        self.model = rotary.RotaryModel([Part.makeCylinder(8.0, 40.0, FreeCAD.Vector(), FreeCAD.Vector(1, 0, 0))],
                                        (0.0, 0.0))
        st = sim_rotary.RadialStock(0.0, 40.0, 12.0, res=0.5)
        st.r[:] = 8.0
        self.patch = (st.xs[:, None] > 15.0) & (st.xs[:, None] < 20.0) & (st.ts[None, :] > 1.0) & \
            (st.ts[None, :] < 1.5)
        st.r[self.patch] = 9.0
        self.stock = st
        self.excess = st.r - 8.0
        self.cutter = rotary.cutter_from_spec(("drop", 2.0, 1.0, 8.0))

    def test_cuts_only_around_the_flagged_patch(self):
        moves, info = rotary.rest4_moves(self.model, 12.0, self.cutter, 1.0, 0.5, 0.25, 5.0, self.stock, self.excess,
                                         excess_min=0.1, tilt=False)
        cut = tips(moves, 12.0)
        self.assertTrue(cut)
        self.assertGreater(info["rest_segments"], 0)
        self.assertEqual(info["rest_cells"], int(self.patch.sum()))
        self.assertAlmostEqual(info["excess_max"], 1.0, places=6)
        self.assertAlmostEqual(info["engagement"], 1.0, places=6)
        for x, t, r in cut:
            self.assertAlmostEqual(r, 8.0, delta=0.02)  # ball tip on the cylinder: no gouge, nothing left
            self.assertTrue(near_flagged(self.stock, self.patch, x, t, r, 1.0 + 0.25), (x, t))
        # every segment comes down from above the remaining stock (9 mm from the axis: z = -3), then plunges
        for a, b in zip(moves, moves[1:]):
            if b[0] == "plunge" and a[0] == "rapid":
                self.assertGreaterEqual(a[3], 9.0 - 12.0 + 1.0 - 1e-9)
        # the patch is covered: each flagged cell has a cut tip within the tool radius
        import numpy as np

        cx = np.array([c[0] for c in cut])
        ct = np.array([c[1] for c in cut])
        for i, j in zip(*np.nonzero(self.patch)):
            d = np.abs((ct - self.stock.ts[j] + math.pi) % (2.0 * math.pi) - math.pi) * 8.0
            self.assertTrue(((np.abs(cx - self.stock.xs[i]) <= 1.0) & (d <= 1.0)).any(), (i, j))

    def test_shank_checked_against_the_local_stock(self):
        """Shank 1.5 mm in radius: 2 mm above the tip it clears the 1 mm excess (accepted, although the untouched
        stock is 12 mm from the axis elsewhere); 0.5 mm above the tip it would rub it (refused)."""
        rotary.rest4_moves(self.model, 12.0, self.cutter, 1.0, 0.5, 0.25, 5.0, self.stock, self.excess,
                           excess_min=0.1, tilt=False, bodies=[(1.5, 2.0)])
        with self.assertRaises(UserError) as ctx:
            rotary.rest4_moves(self.model, 12.0, self.cutter, 1.0, 0.5, 0.25, 5.0, self.stock, self.excess,
                               excess_min=0.1, tilt=False, bodies=[(1.5, 0.5)])
        self.assertIn("would rub the stock", ctx.exception.template)

    def test_nothing_to_machine(self):
        with self.assertRaises(UserError) as ctx:
            rotary.rest4_moves(self.model, 12.0, self.cutter, 1.0, 0.5, 0.25, 5.0, self.stock, self.excess,
                               excess_min=1.5, tilt=False)
        self.assertIn("nothing to machine", ctx.exception.template)


def _program(name, rest_params=None):
    """Mushroom project: 4-axis roughing (6 mm flat), 4-axis finishing (6 mm ball, radial only), then the rest
    machining with a 2 mm ball."""
    proj, lib = _project(name)
    lib = proj.library
    small, asm = _tool(lib, SMALL, "ballend", 2.0)
    proj.update_library_snapshot(lib)
    lib = proj.library
    flat = lib.search("6 mm flat end mill")[0]
    ball = lib.search("6 mm ball end mill")[0]
    rough, _r = rotary.add_operation(proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id,
                                     flat.presets[0].id, params={"stepover": 2.0, "sample": 0.5, "step_down": 3.0,
                                                                 "leave": 0.5})
    finish, _f = rotary.add_operation(proj, "rotary4_finish", "Finish", lib.assemblies_for_tool(ball.id)[0].id,
                                      ball.presets[0].id, params={"stepover": 1.0, "sample": 0.5, "tilt": False,
                                                                  "from_rough": rough.Name})
    small = lib.tool(small.id)
    params = dict({"stepover": 0.5, "sample": 0.25, "tilt": False, "excess_min": 0.1}, **(rest_params or {}))
    rest, rec = rotary.add_operation(proj, "rotary4_rest", "Rest", asm, small.presets[0].id, params=params)
    return proj, rough, finish, rest, rec


class TestRestOperation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proj, cls.rough, cls.finish, cls.rest, cls.rec = _program("E5 rest")

    @classmethod
    def tearDownClass(cls):
        cls.proj.close()

    def test_only_flagged_zones_no_gouge_excess_removed(self):
        import numpy as np

        proj, rest = self.proj, self.rest
        info = proj.registry[rest.Name]["info"]
        self.assertGreater(info["rest_cells"], 0)
        self.assertGreater(info["rest_segments"], 0)
        self.assertGreater(info["excess_max"], 0.1)
        before, excess, simulated = sim_rotary.rest_map(proj, rest, rotary.REST4_RESOLUTION)
        self.assertEqual(simulated, ["Rough", "Finish"])
        flagged = np.isfinite(excess) & (excess > 0.1)
        self.assertEqual(int(flagged.sum()), info["rest_cells"])
        moves = rotary.generate(proj, rest)[1]
        p = rotary.defaults("rotary4_rest")
        p.update(proj.registry[rest.Name]["params"])
        for x, t, r in tips(moves, 25.0):
            self.assertTrue(near_flagged(before, flagged, x, t, r, 1.0 + p["sample"]), (x, t, r))
        rep = proj.material_check()
        self.assertEqual(rep["simulated"], ["Rough", "Finish", "Rest"])
        self.assertEqual(rep["rapid_hits"], 0, rep["rapid_hit_at"])
        self.assertEqual(rep["gouge_cells"], 0, (rep["gouge_max"], rep["gouge_at"]))
        after, excess2, _s = sim_rotary.rest_map(proj, None, rotary.REST4_RESOLUTION)
        left = np.where(flagged & np.isfinite(excess2), np.maximum(excess2, 0.0), 0.0)  # below: walls
        was = np.where(flagged, excess, 0.0)
        print("E5 mushroom: flagged %d cells, excess %.3f mm3-ish -> %.3f, max %.3f -> %.3f, still > 0.1: %d"
              % (flagged.sum(), was.sum(), left.sum(), was.max(), left.max(), int((left > 0.1).sum())))
        self.assertLess(left.sum(), 0.5 * was.sum())
        self.assertLess(int((left > 0.1).sum()), 0.5 * int(flagged.sum()))

    def test_export_and_list(self):
        from cam2027.gui.opeditor import extra_label

        proj = self.proj
        self.assertEqual(extra_label("rotary4_rest"), "4-axis rest machining")  # operation list / sheet label
        self.assertIn(proj.operation_state(self.rest), ("computed", "warning"))
        _t, _a, issues = proj.preview_gcode()
        self.assertNotIn("error", [lvl for lvl, _m in issues], [str(m) for _l, m in issues])
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            result = proj.export_gcode(os.path.join(tmp, "rest.nc"))
            with open(result["files"][0], encoding="utf-8") as fp:
                text = fp.read()
        self.assertIn("| Rest | rotary4_rest |", result["sheet_text"])  # setup sheet row
        self.assertIn("G93", text)

    def test_stale_when_a_previous_operation_changes(self):
        proj = self.proj
        reg = proj.registry
        old = dict(reg[self.finish.Name]["params"])
        reg[self.finish.Name]["params"]["stepover"] = 1.5
        proj._save_registry(reg)
        try:
            self.assertEqual(proj.operation_state(self.rest), "stale")
            issues = rotary.export_issues(proj)
            self.assertTrue(any(self.rest.Label in str(m) for _l, m in issues), [str(m) for _l, m in issues])
        finally:
            reg = proj.registry
            reg[self.finish.Name]["params"] = old
            proj._save_registry(reg)
        self.assertIn(proj.operation_state(self.rest), ("computed", "warning"))

    def test_nothing_left_refused_and_settings_kept(self):
        with self.assertRaises(UserError) as ctx:
            rotary.update_operation(self.proj, self.rest, excess_min=50.0)
        self.assertIn("nothing to machine", ctx.exception.template)
        self.assertEqual(self.proj.registry[self.rest.Name]["params"]["excess_min"], 0.1)


class TestRestNeedsPreviousOperations(unittest.TestCase):
    def test_first_in_program_refused(self):
        proj, lib = _project("E5 alone")
        self.addCleanup(proj.close)
        ball = lib.search("6 mm ball end mill")[0]
        with self.assertRaises(UserError) as ctx:
            rotary.add_operation(proj, "rotary4_rest", "Rest", proj.library.assemblies_for_tool(ball.id)[0].id,
                                 ball.presets[0].id)
        self.assertIn("no previous operation", ctx.exception.template)
        self.assertEqual([o for o in proj.operations()], [])

    def test_flat_end_mill_refused(self):
        proj, lib = _project("E5 flat")
        self.addCleanup(proj.close)
        flat = lib.search("6 mm flat end mill")[0]
        with self.assertRaises(UserError) as ctx:
            rotary.add_operation(proj, "rotary4_rest", "Rest", proj.library.assemblies_for_tool(flat.id)[0].id,
                                 flat.presets[0].id)
        self.assertEqual(ctx.exception.template, "4-axis rest machining needs a ball, V or tapered ball end mill")


class TestRestDialog(unittest.TestCase):
    def setUp(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")

    def test_offered_with_its_settings(self):
        from cam2027.gui.rotarydlg import RotaryDialog
        from cam2027.i18n import tr

        proj, lib = _project("E5 dialog")
        self.addCleanup(proj.close)
        dlg = RotaryDialog(proj, None)
        self.addCleanup(dlg.deleteLater)
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary4_rest"))
        self.assertGreaterEqual(dlg.kind.findData("rotary4_rest"), 0)
        self.assertEqual(dlg.name.text(), tr("4-axis rest machining"))
        flat, ball = (lib.search(n)[0] for n in ("6 mm flat end mill", "6 mm ball end mill"))
        self.assertTrue(dlg.asm.fits(ball))
        self.assertFalse(dlg.asm.fits(flat))
        self.assertEqual(dlg.asm.reject_reason(flat), tr("4-axis rest machining needs a ball, V or tapered ball end mill"))
        for key in ("excess", "stepover", "sample", "tilt", "tilt_deg", "rest", "safe"):
            self.assertFalse(dlg.rows[key][1].isHidden(), key)
        for key in ("from_rough", "step_down", "leave", "depth"):
            self.assertTrue(dlg.rows[key][1].isHidden(), key)
        self.assertAlmostEqual(dlg.excess.value(), rotary.defaults("rotary4_rest")["excess_min"])
        dlg.excess.setValue(0.3)
        p = dlg.params()
        self.assertEqual(p["excess_min"], 0.3)
        self.assertNotIn("from_rough", p)
        self.assertIn("Round stock Ø50 mm", dlg.info.text())


class TestRestTranslations(unittest.TestCase):
    def test_french_catalog(self):
        from cam2027 import i18n

        with open(os.path.join(os.path.dirname(i18n.__file__), "i18n", "fr.json"), encoding="utf-8") as fp:
            catalog = json.load(fp)
        for text in (rotary.KINDS4["rotary4_rest"],
                     "4-axis rest machining needs a ball, V or tapered ball end mill",
                     rotary.REST4_NOTHING, rotary.REST4_NO_PREVIOUS,
                     "Minimum excess stock (mm)", rotary.REST4_INFO, rotary.REST4_EXCESS_TIP):
            self.assertIn(text, catalog, text)


@unittest.skipUnless(os.path.isfile(FIGURINE) and os.environ.get("CAM2027_N6_LONG"),
                     "long (~15 min): set CAM2027_N6_LONG=1 (and CAM2027_N6_FIGURINE to the user's STL)")
class TestRestFigurine(unittest.TestCase):
    """The user's figurine (scaled into a R10 stock like ``test_n6_post4``): 4-axis roughing with the 6 mm flat
    end mill, then rest machining with the 2 mm ball: cuts only in the flagged zones, no gouge, excess removed."""

    def test_rest_on_the_figurine(self):
        import time

        import Mesh
        import numpy as np

        from tests.test_n6_post4 import project

        proj, _source = project("E5 figurine")
        self.addCleanup(proj.close)
        mesh = Mesh.Mesh(FIGURINE)
        bb = mesh.BoundBox
        scale = min(12. / bb.ZLength, 12. / math.hypot(bb.XLength, bb.YLength))
        m = FreeCAD.Matrix()
        m.A11, m.A12, m.A13, m.A14 = 0., 0., scale, -bb.ZMin * scale
        m.A21, m.A22, m.A23, m.A24 = scale, 0., 0., -bb.Center.x * scale
        m.A31, m.A32, m.A33, m.A34 = 0., scale, 0., -bb.Center.y * scale
        del mesh
        imported = proj.import_model(FIGURINE, matrix=m).objects[0]
        proj.job.Model.Group = [imported]
        proj.doc.recompute()
        lib = proj.library
        small, asm = _tool(lib, SMALL, "ballend", 2.0)
        proj.update_library_snapshot(lib)
        lib = proj.library
        flat = lib.search("6 mm flat end mill")[0]
        t0 = time.time()
        rotary.add_operation(proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id,
                             flat.presets[0].id, params={"stepover": 1.5, "sample": 0.5, "step_down": 2.0,
                                                         "leave": 0.0})
        t1 = time.time()
        rest, _rec = rotary.add_operation(proj, "rotary4_rest", "Rest", asm, lib.tool(small.id).presets[0].id,
                                          params={"stepover": 0.5, "sample": 0.25, "tilt": False,
                                                  "excess_min": 0.1})
        t2 = time.time()
        info = proj.registry[rest.Name]["info"]
        before, excess, simulated = sim_rotary.rest_map(proj, rest, rotary.REST4_RESOLUTION)
        self.assertEqual(simulated, ["Rough"])
        flagged = np.isfinite(excess) & (excess > 0.1)
        self.assertEqual(int(flagged.sum()), info["rest_cells"])
        moves = rotary.generate(proj, rest)[1]
        for x, t, r in tips(moves, 10.0):
            self.assertTrue(near_flagged(before, flagged, x, t, r, 1.0 + 0.25), (x, t, r))
        rep = proj.material_check()
        self.assertEqual(rep["simulated"], ["Rough", "Rest"])
        self.assertEqual(rep["gouge_cells"], 0, (rep["gouge_max"], rep["gouge_at"]))
        self.assertEqual(rep["rapid_hits"], 0, rep["rapid_hit_at"])
        _after, excess2, _s = sim_rotary.rest_map(proj, None, rotary.REST4_RESOLUTION)
        left = np.where(flagged & np.isfinite(excess2), np.maximum(excess2, 0.0), 0.0)  # below: walls
        was = np.where(flagged, excess, 0.0)
        print("E5 figurine: rough %.0f s, rest %.0f s, %d segments; flagged %d cells, excess sum %.1f -> %.1f, "
              "max %.3f -> %.3f, still > 0.1: %d" % (t1 - t0, t2 - t1, info["rest_segments"], flagged.sum(),
                                                    was.sum(), left.sum(), was.max(), left.max(),
                                                    int((left > 0.1).sum())))
        self.assertLess(left.sum(), 0.5 * was.sum())
        self.assertLess(left.max(), 0.5 * was.max())
        self.assertLess(int((left > 0.1).sum()), 0.2 * int(flagged.sum()))


if __name__ == "__main__":
    unittest.main()
