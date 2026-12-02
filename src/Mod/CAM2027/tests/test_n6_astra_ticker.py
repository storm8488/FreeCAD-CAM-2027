"""Constat Astra C016 : « partially initialized module 'cam2027.project.modelplace' has no attribute
'stock_size_text' » (26 fois) après le réglage du brut. L'horloge de ``GuiTicker`` fait tourner la boucle Qt depuis un
gestionnaire de signal, à n'importe quelle instruction Python : en plein import d'un module, le rafraîchissement du
navigateur trouvait ce module à moitié chargé. Pendant un import, l'horloge doit attendre le tick suivant."""
import importlib
import os
import sys
import tempfile
import unittest
import unittest.mock

from cam2027.project import operations as opsmod

HOOK = [None]


class TestTickerSkipsImports(unittest.TestCase):
    def _during_import(self, fn):
        """Appelle ``fn(frame)`` depuis le corps d'un module en cours d'import (comme le signal de l'horloge)."""
        HOOK[0] = fn
        tmp = tempfile.mkdtemp()
        name = "astra_c016_probe"
        with open(os.path.join(tmp, name + ".py"), "w", encoding="utf-8") as fp:
            fp.write("import sys\nsys.modules['tests.test_n6_astra_ticker'].HOOK[0](sys._getframe())\n")
        sys.path.insert(0, tmp)
        try:
            sys.modules.pop(name, None)
            importlib.import_module(name)
        finally:
            sys.path.remove(tmp)
            sys.modules.pop(name, None)
            HOOK[0] = None

    def test_importing_detected(self):
        seen = []
        self._during_import(lambda frame: seen.append(opsmod.GuiTicker.importing(frame)))
        self.assertEqual(seen, [True])
        self.assertFalse(opsmod.GuiTicker.importing(sys._getframe()))

    def test_no_event_loop_during_import(self):
        with unittest.mock.patch.object(opsmod, "keep_gui_alive") as pump, \
                unittest.mock.patch.object(opsmod.GuiTicker, "_thread", object()), \
                unittest.mock.patch.object(opsmod.GuiTicker, "_stop", False):
            self._during_import(lambda frame: opsmod.GuiTicker._handler(None, frame))
            pump.assert_not_called()
            opsmod.GuiTicker._handler(None, sys._getframe())
            pump.assert_called_once()

    def test_no_stop_raised_during_import(self):
        with unittest.mock.patch.object(opsmod.GuiTicker, "_thread", object()), \
                unittest.mock.patch.object(opsmod.GuiTicker, "_stop", True), \
                unittest.mock.patch.object(opsmod.GuiTicker, "_stopped_at", 0.0):
            self._during_import(lambda frame: opsmod.GuiTicker._handler(None, frame))  # pas d'arrêt au milieu d'un import : au tick suivant
            with self.assertRaises(opsmod.ComputationStopped):
                opsmod.GuiTicker._handler(None, sys._getframe())

    def test_no_event_loop_while_a_fraiz_module_is_loading(self):
        """Constat Astra C103 (C016 revenu) : l'horloge peut tomber dans le corps d'une classe ou une fonction appelée
        par le module en chargement, pas seulement sur sa ligne ``<module>`` : tant qu'un module cam2027 est à moitié
        chargé, pas de boucle Qt (le navigateur y lirait ``modelplace.stock_size_text`` absent)."""
        import types
        spec = types.SimpleNamespace(_initializing=True)
        half = types.ModuleType("cam2027.project._astra_c103_half")
        half.__spec__ = spec
        with unittest.mock.patch.object(opsmod, "keep_gui_alive") as pump, \
                unittest.mock.patch.object(opsmod.GuiTicker, "_thread", object()), \
                unittest.mock.patch.object(opsmod.GuiTicker, "_stop", False), \
                unittest.mock.patch.dict(sys.modules, {half.__name__: half}):
            opsmod.GuiTicker._handler(None, sys._getframe())
            pump.assert_not_called()
            spec._initializing = False
            opsmod.GuiTicker._handler(None, sys._getframe())
            pump.assert_called_once()


if __name__ == "__main__":
    unittest.main()
