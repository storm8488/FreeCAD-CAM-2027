# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux C4 (nuit 5) : corrections de l'audit « recto-verso, 4e axe, palpage » (constats 18 à 27)."""

import math
import os
import re
import tempfile
import unittest

import FreeCAD

from cam2027.project.machine import MachineProfile


def machine(**kw):
    return MachineProfile("test", controller="grbl", post_processor="grbl",
                          post_processor_args="--no-show-editor --precision=3", **kw)


PROBE = {"present": True, "tip_diameter_mm": 2.0, "plate_thickness_mm": 0.0, "feed_mm_min": 100.0,
         "travel_mm": 25.0}


def _words(line):
    return dict((a, float(b)) for a, b in re.findall(r"([XYZ])([-+]?[\d.]+)", re.sub(r"\(.*?\)", "", line)))


def run_hole(lines, start, D, tip):
    """Programme de trou exécuté dans un trou rond exact centré en (0, 0) : origine (X, Y) trouvée."""
    R = D / 2.0 - tip / 2.0
    pos, off, rel = list(start), [0.0, 0.0], False
    for line in lines:
        w = _words(line)
        if line.startswith("G91"):
            rel = True
            continue
        if line.startswith("G90"):
            rel = False
            continue
        if line.startswith("G38.2"):
            ax = 0 if "X" in w else 1
            o = pos[1 - ax]
            pos[ax] = math.copysign(math.sqrt(R * R - o * o), w["XY"[ax]])
        elif line.startswith(("G10", "G92")):
            for i, a in enumerate("XY"):
                if a in w:
                    off[i] = pos[i] - w[a]
        elif line.startswith("G0"):
            for i, a in enumerate("XY"):
                if a in w:
                    pos[i] = pos[i] + w[a] if rel else off[i] + w[a]
    return off


def run_corner(lines, s, r=1.0):
    """Coin avant gauche (pièce x >= 0, y >= 0, z <= 0), départ à ``s`` mm des deux bords : « ok », « rapid »
    (rapide descendu sur la pièce), « alarm » (aucun contact, ou palpage lancé palpeur déjà en contact)."""
    p, rel, touching = [float(s), float(s), 10.0], False, False
    for line in lines:
        w = _words(line)
        if line.startswith("G91"):
            rel = True
            continue
        if line.startswith("G90"):
            rel = False
            continue
        over = lambda q: q[0] > -r and q[1] > -r  # bille au-dessus de la pièce
        if line.startswith(("G38.2", "G38.3")):
            if touching:
                return "alarm"  # GRBL : palpeur déjà déclenché au départ d'un palpage
            ax = "XYZ".index(next(iter(w)))
            d = w["XYZ"[ax]]
            if ax == 2:
                new = p[2] + d
                if over(p) and new < r:  # contact avec le dessus
                    p[2], touching = r, True
                    if line.startswith("G38.3"):
                        continue
                elif line.startswith("G38.3"):
                    p[2] = new
                    continue
                touching = False
            else:
                if p[ax] + d > -r:
                    p[ax], touching = -r, False
                else:
                    return "alarm"
        elif line.startswith("G0") and rel:
            new = [p[i] + w.get(a, 0.0) for i, a in enumerate("XYZ")]
            if new[2] < r and over(new):
                return "rapid"
            p, touching = new, False
        elif line.startswith("G0"):  # absolu : le repère fixé est celui de la pièce (bords en 0)
            p = [w.get(a, p[i]) for i, a in enumerate("XYZ")]
    return "ok"


class TestProbeHole(unittest.TestCase):
    """[20] centre de trou : la précision ne dépend plus du point de départ."""

    def test_off_centre_start(self):
        from cam2027.project import probe

        m = machine(probe=dict(PROBE))
        lines = probe.probe_gcode(m, "hole", hole_diameter=10.0)
        for start in ((0.0, 0.0), (0.0, 1.0), (0.0, 2.0), (1.0, 2.0), (0.0, 3.0), (2.0, -2.0)):
            ox, oy = run_hole(lines, start, 10.0, 2.0)
            self.assertLess(math.hypot(ox, oy), 0.05, (start, ox, oy))
        g92 = probe.probe_gcode(m, "hole", hole_diameter=10.0, offset_mode="G92")
        self.assertLess(math.hypot(*run_hole(g92, (0.0, 3.0), 10.0, 2.0)), 0.05)


class TestProbeCorner(unittest.TestCase):
    """[21] coin extérieur : plage de départ écrite, plus de rapide descendu sur la pièce."""

    def test_start_range(self):
        from cam2027.project import probe

        lines = probe.probe_gcode(machine(probe=dict(PROBE)), "corner", corner="front-left")
        self.assertIn("4 to 15 mm inside both edges", lines[0])
        for s in (4.5, 10, 14):
            self.assertEqual(run_corner(lines, s), "ok", s)
        for s in (16, 25, 40):  # trop loin du bord : arrêt sur la pièce, puis alarme (jamais un rapide)
            self.assertEqual(run_corner(lines, s), "alarm", s)
        self.assertEqual(run_corner(lines, 2), "alarm")
        self.assertFalse([l for l in lines if l.startswith("G0 Z-")], lines)


class TestProbeTravel(unittest.TestCase):
    """[27] course courte : le programme de Fraiz ne se signale plus lui-même."""

    def test_own_program_passes(self):
        from cam2027.project import probe

        m = machine(probe=dict(PROBE, travel_mm=6.0))
        for mode, kw in (("z", {}), ("corner", {}), ("inner_corner", {}), ("hole", {"hole_diameter": 30.0})):
            text = "\n".join(probe.probe_gcode(m, mode, **kw))
            self.assertEqual(probe.verify({"probe": probe.analyze(text)}, m), [], mode)
        long_z = "G21\nG54\nM5\nG91\nG38.2 Z-40 F100\nG10 L20 P1 Z0\nG90\n"  # recherche Z plus longue : signalée
        issues = probe.verify({"probe": probe.analyze(long_z)}, m)
        self.assertEqual([lvl for lvl, _m in issues], ["warning"], issues)


if __name__ == "__main__":
    unittest.main()
