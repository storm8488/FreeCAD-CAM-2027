# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, FZ8 (constats Astra C038, C041, C043, C044) : l'avancement affiché d'un calcul 4 axes en plusieurs
étapes ne recule jamais (82 % -> 73 %, 99 % -> 79 % quand une passe de plus demandait du travail) ; une étape sans
unités (maillage allégé, carte de la matière restante de la reprise) est nommée au lieu d'un « 0 % » figé."""

import re
import unittest


def _pct(text):
    m = re.search(r"(\d+) %", text)
    return int(m.group(1)) if m else None


class TestMonotonicProgress(unittest.TestCase):
    def setUp(self):
        from cam2027.project import progress

        self.p = progress
        self.now = [100.0]
        self._clock = progress._clock
        progress._clock = lambda: self.now[0]
        self.addCleanup(self._restore)

    def _restore(self):
        self.p._clock = self._clock
        self.p.end()

    def test_multi_phase_never_goes_backwards(self):
        """Faux calcul en trois étapes (passes radiales, subdivisions, passe inclinée) dont le travail dépasse le
        plan : la part affichée et le pourcentage du texte ne descendent jamais ; 100 % seulement à la fin."""
        p = self.p
        shown, pcts = [], []

        def look():
            st = p.current()
            shown.append(st["shown"])
            pcts.append(_pct(p.text(st)))

        p.begin("Rest", total=100, estimate=600.0)
        look()
        p.phase("Radial passes")
        for _ in range(82):
            self.now[0] += 2.0
            p.step()
            look()
        p.phase("Refining the passes")
        p.ensure_work(40)  # 82 faits + 40 > 100 : le total grandit (82 % -> 67 % avant)
        for _ in range(40):
            self.now[0] += 2.0
            p.step()
            look()
        p.phase("Tilted rest pass")
        p.ensure_work(60)  # encore plus de travail que prévu (99 % -> 79 % avant)
        for _ in range(60):
            self.now[0] += 2.0
            p.step()
            look()
        self.assertEqual(shown, sorted(shown))
        self.assertEqual(pcts, sorted(pcts))
        self.assertLess(max(shown), 1.0)  # jamais 100 % avant la fin
        self.assertEqual(p.current()["fraction"], 1.0)  # unités : tout le travail demandé est fait
        p.finish()
        self.assertEqual(p.current()["shown"], 1.0)
        self.assertEqual(_pct(p.text()), 100)

    def test_phase_names_the_step(self):
        """L'étape en cours est nommée dans le texte (traduite) : le temps restant qui remonte s'explique."""
        from cam2027.i18n import tr

        p = self.p
        p.begin("Rest", total=10, estimate=60.0)
        p.phase("Tilted rest pass")
        p.advance(4)
        text = p.text()
        self.assertIn(tr("Tilted rest pass"), text)
        self.assertEqual(_pct(text), 40)

    def test_busy_phase_shows_no_frozen_zero(self):
        """Étape sans unités (maillage allégé, carte de la matière restante) : nommée avec son temps écoulé, pas
        de « 0 % » ; dès que des unités avancent, le pourcentage revient."""
        from cam2027.i18n import tr

        p = self.p
        p.begin("Rest", total=50, estimate=1200.0)
        p.phase("Mapping the stock left by the previous operations", busy=True)
        self.now[0] += 240.0
        st = p.current()
        self.assertTrue(st["busy"])
        text = p.text(st)
        self.assertIn(tr("Mapping the stock left by the previous operations"), text)
        self.assertIsNone(_pct(text))
        self.assertIn(p.duration(240.0), text)
        self.assertAlmostEqual(st["remaining"], 1200.0)  # l'estimation ne prévoit pas cette étape
        p.phase("Radial passes")
        self.assertAlmostEqual(p.current()["remaining"], 1200.0)
        self.now[0] += 60.0
        p.advance(5)
        self.assertEqual(_pct(p.text()), 10)
        self.assertAlmostEqual(p.current()["remaining"], 0.9 * 1200.0 + 0.1 * 600.0 - 60.0)  # sans les 240 s
        self.assertFalse(p.current()["busy"])


class TestRestProgressFirstPhase(unittest.TestCase):
    def test_rest_and_mesh_phases_are_reported(self):
        """Reprise 4 axes : la carte de la matière restante (première étape, ~4 min sur la figurine) et la
        préparation du maillage sont annoncées par l'avancement avant les passes."""
        from cam2027.project import progress, rotary, sim_rotary

        seen = []
        listener = (lambda st: seen.append((st["phase"], st["busy"])) if st else None)
        progress.add_listener(listener)
        self.addCleanup(progress.remove_listener, listener)

        class Stop(Exception):
            pass

        def fake_map(*_a, **_k):
            seen.append(("rest_map called", None))
            return None, None, ["prev"]

        def fake_model(*_a, **_k):
            seen.append(("model called", None))
            raise Stop()

        for mod, name, fake in ((sim_rotary, "rest_map", fake_map), (rotary, "RotaryModel", fake_model),
                                (rotary, "_previous_ops", lambda *_a: ["prev"]),
                                (rotary, "_paths_digest", lambda *_a: "prev")):
            self.addCleanup(setattr, mod, name, getattr(mod, name))
            setattr(mod, name, fake)
        from tests.test_v4_v1 import _project

        proj, lib = _project("FZ8 rest progress")
        self.addCleanup(proj.close)
        ball = lib.search("6 mm ball end mill")[0]
        with self.assertRaises(Stop):
            rotary.add_operation(proj, "rotary4_rest", "Rest", lib.assemblies_for_tool(ball.id)[0].id,
                                 ball.presets[0].id)
        self.assertIsNone(progress.current())  # fermé même en cas d'erreur
        names = [s[0] for s in seen]
        i_map, i_model = names.index("rest_map called"), names.index("model called")
        self.assertIn(("Mapping the stock left by the previous operations", True), seen[:i_map])
        self.assertIn(("Preparing the part mesh", True), seen[i_map:i_model])


if __name__ == "__main__":
    unittest.main()
