"""[FZ9] Constat Astra C045 : figurine 4 axes (maillage de 578 000 triangles, ébauche, finition, reprise de ~40 min),
Fraiz figé toutes les 15 minutes, de plus en plus longtemps (3,5 s, 5,8 s, 11,3 s, 22,1 s, 21,1 s ; « Ne répond pas »
sur la fenêtre de progression). C'est la récupération automatique de FreeCAD (``Gui::AutoSaver``, toutes les
``AutoSaveTimeout`` = 15 min) : son horloge Qt passe dans le rendu de main du calcul (``keep_gui_alive``) et
enregistre le document entier, d'un bloc, dans le fil de l'interface (compression déjà au niveau 1 : le niveau de
FZ4 n'y change rien). Correctif : pendant un calcul (``GuiTicker``), les tops de l'``AutoSaver`` sont ignorés (filtre
d'événements Qt), rétablis à la fin ; préférences de l'utilisateur jamais touchées."""
import unittest
import unittest.mock

import FreeCAD

from cam2027.project import operations as opsmod
from cam2027.project import recovery

try:
    from PySide import QtCore
except ImportError:  # pragma: no cover - PySide toujours livré avec FreeCAD 1.1.4
    QtCore = None


class _FakeAutoSaver(object):
    """Comme ``Gui::AutoSaver`` vu de Qt : filtres d'événements, puis son enregistrement (``timerEvent``). Distribué à
    la main : pas d'application Qt dans FreeCADCmd."""

    def __init__(self):
        self.filters, self.ticks, self.others = [], 0, 0

    def installEventFilter(self, f):
        if f not in self.filters:
            self.filters.append(f)

    def removeEventFilter(self, f):
        self.filters.remove(f)

    def send(self, event):
        if any(f.eventFilter(self, event) for f in list(self.filters)):
            return
        if event.type() == QtCore.QEvent.Timer:
            self.ticks += 1  # l'enregistrement automatique de FreeCAD
        else:
            self.others += 1


def _fake_autosaver():
    return _FakeAutoSaver()


def _tick(obj):
    obj.send(QtCore.QTimerEvent(1))

@unittest.skipIf(QtCore is None, "PySide absent")
class TestAutosavePausedDuringComputation(unittest.TestCase):
    PARAMS = "User parameter:BaseApp/Preferences/Document"

    def setUp(self):
        recovery.resume_autosave()
        self.saver = _fake_autosaver()

    def tearDown(self):
        recovery.resume_autosave()

    def test_ticks_pass_outside_a_computation(self):
        _tick(self.saver)
        self.assertEqual(self.saver.ticks, 1)

    def test_suspended_then_restored(self):
        with unittest.mock.patch.object(recovery, "_autosaver", return_value=self.saver):
            self.assertTrue(recovery.suspend_autosave())
            self.assertTrue(recovery.suspend_autosave())  # imbriqué : un seul filtre
            _tick(self.saver)
            _tick(self.saver)
            self.assertEqual(self.saver.ticks, 0, "enregistrement automatique pendant le calcul")
            self.assertEqual(recovery.resume_autosave(), 2)
        _tick(self.saver)
        self.assertEqual(self.saver.ticks, 1, "récupération automatique non rétablie après le calcul")

    def test_other_events_pass(self):
        with unittest.mock.patch.object(recovery, "_autosaver", return_value=self.saver):
            recovery.suspend_autosave()
            self.saver.send(QtCore.QEvent(QtCore.QEvent.User))
            recovery.resume_autosave()
        self.assertEqual(self.saver.others, 1)
        self.assertEqual(self.saver.filters, [])

    def test_no_gui_nothing_suspended(self):
        with unittest.mock.patch.object(recovery, "_autosaver", return_value=None):
            self.assertFalse(recovery.suspend_autosave())
        self.assertEqual(recovery.resume_autosave(), 0)

    def test_gui_ticker_block_suspends_and_restores_without_touching_preferences(self):
        g = FreeCAD.ParamGet(self.PARAMS)
        before = [(g.GetBool("AutoSaveEnabled", True), g.GetBool("AutoSaveEnabled", False)),
                  (g.GetInt("AutoSaveTimeout", 15), g.GetInt("AutoSaveTimeout", 16))]
        with unittest.mock.patch.object(recovery, "_autosaver", return_value=self.saver), \
                unittest.mock.patch.object(opsmod, "_gui_up", return_value=True):
            with opsmod.GuiTicker():
                self.assertTrue(opsmod.GuiTicker.active())
                with opsmod.GuiTicker():  # bloc imbriqué
                    _tick(self.saver)
                _tick(self.saver)
                self.assertEqual(self.saver.ticks, 0)
            _tick(self.saver)
        self.assertEqual(self.saver.ticks, 1)
        self.assertIsNone(recovery._PAUSE["filter"])
        after = [(g.GetBool("AutoSaveEnabled", True), g.GetBool("AutoSaveEnabled", False)),
                 (g.GetInt("AutoSaveTimeout", 15), g.GetInt("AutoSaveTimeout", 16))]
        self.assertEqual(before, after, "préférences de récupération automatique modifiées")

    def test_finds_freecad_autosaver_by_class_name(self):
        app = QtCore.QCoreApplication.instance()
        if app is None:
            self.assertIsNone(recovery._autosaver())
        else:
            found = recovery._autosaver()
            if found is not None:
                self.assertEqual(found.metaObject().className(), "Gui::AutoSaver")


if __name__ == "__main__":
    unittest.main()
