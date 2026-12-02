# SPDX-License-Identifier: LGPL-2.1-or-later
"""C134 : la conique à bout rond T11 (R0,5, 5,4°, Ø6,35 en haut du cône) absente de la fenêtre de choix d'outil.

Cause trouvée : pas le code. La bibliothèque lue par Fraiz lancé depuis le Bureau (``%APPDATA%\\Fraiz``) n'a que
les 8 outils de démarrage ; celle qui contient T9-T11 n'existe que dans la copie virtualisée de ``%APPDATA%`` d'un
Fraiz lancé depuis l'application Claude (paquet MSIX). Ces tests gardent ce que le code doit faire avec une
bibliothèque qui contient de telles fraises : tout est lu et montré, la conique est proposée là où elle sert."""

import os
import tempfile
import unittest

from cam2027.project import operations as opsmod
from cam2027.project import rotary
from cam2027.tools.library import ToolLibrary, starter_library
from cam2027.tools.model import TOOL_TYPES, ToolDefinition


def _user_like_library():
    """Bibliothèque de démarrage + T9 fraise à surfacer, T10 et T11 coniques à bout rond (cotes de l'utilisateur,
    aucun fichier de l'utilisateur lu)."""
    lib = starter_library()
    for name, ttype, geo in (
            ("fraise à surfacer", "facemill", dict(diameter=24.0, shank_diameter=6.0, overall_length=42.0,
                                                   flute_length=18.0, corner_radius=0.0,
                                                   taper_half_angle_deg=0.0)),
            ("Fraise conique à bout sphérique 6 mm", "taperedball",
             dict(diameter=6.0, shank_diameter=6.0, overall_length=50.0, flute_length=18.0, corner_radius=0.5,
                  taper_half_angle_deg=30.0)),
            ("Conique R0,5 – 5,4° – Ø6,35 – 2 dents", "taperedball",
             dict(diameter=1.0, shank_diameter=6.35, overall_length=76.2, flute_length=28.8, corner_radius=0.5,
                  taper_half_angle_deg=5.4))):
        tool = ToolDefinition(name, ttype, geo)
        lib.add_tool(tool)
        lib.ensure_usable(tool.id, "Vectric")
    return lib


class TestC134Library(unittest.TestCase):
    def test_round_trip_keeps_every_assembly(self):
        """Enregistrée puis relue : 11 assemblages, T9-T11 avec leur nom et leur type."""
        lib = _user_like_library()
        path = os.path.join(tempfile.mkdtemp(prefix="cam2027-c134-"), "library.cam2027tools")
        lib.save(path)
        back = ToolLibrary.load(path)
        got = {a.output.tool_number: back.tool(a.tool_id) for a in back.assemblies.values()}
        self.assertEqual(sorted(got), list(range(1, 12)))
        self.assertEqual((got[9].name, got[9].tool_type), ("fraise à surfacer", "facemill"))
        self.assertEqual((got[10].name, got[10].tool_type), ("Fraise conique à bout sphérique 6 mm", "taperedball"))
        self.assertEqual(got[11].tool_type, "taperedball")

    def test_tapered_ball_offered_where_it_works(self):
        """Proposée en finition 3D et dans les 4 axes (ébauche, finition, reprise, finition 3D rotative) ; refusée
        là où elle ne peut pas servir (ébauche 3D plane, adaptative, perçage, filetage, waterline sans le correctif
        d'entaille des fraises composées)."""
        t11 = _user_like_library().tools
        t11 = next(t for t in t11.values() if t.name.startswith("Conique"))
        for kind in ("surface3d",):
            self.assertTrue(opsmod.tool_fits(kind, t11), kind)
        for tools in (rotary.ROUGH4_TOOLS, rotary.FINISH4_TOOLS, rotary.REST4_TOOLS, rotary.WRAP_TOOLS + rotary.CONE_TOOLS):
            self.assertIn(t11.tool_type, tools)
        for kind in ("rough3d", "adaptive", "pocket", "drilling", "threadmill", "waterline", "millface"):
            self.assertFalse(opsmod.tool_fits(kind, t11), kind)


class TestC134Window(unittest.TestCase):
    def test_window_lists_every_tool(self):
        """Fenêtre Bibliothèque, filtre décoché : chaque outil de la bibliothèque est listé (aucun type perdu par
        les groupes), T10 et T11 dans le groupe « Fraise conique à bout sphérique »."""
        from tests.test_nuit5_c4 import _app

        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        from cam2027.gui import panels, state

        saved = state._library
        self.addCleanup(state.set_library, saved)
        lib = _user_like_library()
        state.set_library(lib)
        p = panels.ToolLibraryPanel()
        self.addCleanup(p.deleteLater)
        p.set_pick(None, None)
        listed = [p._tool_id(it) for it in p.tool_items()]
        self.assertEqual(sorted(listed), sorted(lib.tools))
        self.assertTrue(set(t.tool_type for t in lib.tools.values()) <= set(TOOL_TYPES))
        groups = {p.tree.topLevelItem(i).text(0).split("  (")[0]: p.tree.topLevelItem(i)
                  for i in range(p.tree.topLevelItemCount())}
        from cam2027.i18n import tr

        cone = groups[tr(TOOL_TYPES["taperedball"][0])]
        self.assertEqual(cone.childCount(), 2)
        # stratégie de finition 3D, filtre coché : T10 et T11 restent proposées
        p.set_pick(lambda t: opsmod.tool_fits("surface3d", t), None)
        shown = {p._tool_id(it) for it in p.tool_items()}
        self.assertTrue({t.id for t in lib.tools.values() if t.tool_type == "taperedball"} <= shown)


if __name__ == "__main__":
    unittest.main()
