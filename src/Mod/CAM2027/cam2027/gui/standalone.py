# SPDX-License-Identifier: LGPL-2.1-or-later
"""Logiciel autonome CAM2027 (distribution fabriquée par ``scripts/build-distribution.ps1``).

Dans la distribution, ``bin/branding.xml`` nomme l'application « CAM2027 ». Les modules FreeCAD
gardés comme bibliothèques du moteur CAM (Part, Mesh, Draft, Sketcher…) déclarent encore leur
atelier au démarrage : ils sont retirés de l'interface ici, il ne reste que CAM2027. Rien de cela
n'a lieu quand l'atelier est chargé dans un FreeCAD ordinaire.
"""

import FreeCAD

APP_NAME = "Fraiz"
#: ``ExeName`` / ``ExeVendor`` de ``branding.xml`` : identifiant interne, nom du dossier de réglages
#: ``%APPDATA%\Fraiz`` (``scripts/install-shortcut.ps1`` y copie les réglages de l'ancien ``%APPDATA%\CAM2027``)
APP_ID = "Fraiz"
KEEP = ("CAM2027Workbench", "NoneWorkbench")


def is_standalone():
    try:
        return FreeCAD.ConfigGet("ExeName") == APP_ID
    except Exception:
        return False


#: fils OpenBLAS de numpy dans le logiciel autonome : sans limite, ``import numpy`` engage un tampon par cœur
#: (3 Go de mémoire engagée sur 24 cœurs, 435 Mo à 4) ; le code n'utilise pas d'algèbre linéaire multi-fil
#: (``np.linalg.norm`` seulement), temps de calcul inchangés (mesure nuit 3, flux T6)
BLAS_THREADS = "4"


def limit_blas_threads(environ=None):
    """Limite les fils OpenBLAS avant le premier ``import numpy`` (appelé par ``Init.py``) ; logiciel autonome
    seulement, une valeur déjà posée par l'utilisateur est gardée. Retourne la valeur en vigueur (ou ``None``)."""
    import os

    environ = os.environ if environ is None else environ
    if not is_standalone():
        return environ.get("OPENBLAS_NUM_THREADS")
    return environ.setdefault("OPENBLAS_NUM_THREADS", BLAS_THREADS)


def strip_workbenches():
    """Retire du sélecteur tous les ateliers sauf CAM2027 ; retourne la liste retirée."""
    import FreeCADGui

    removed = []
    for name in sorted(FreeCADGui.listWorkbenches()):
        if name in KEEP:
            continue
        try:
            FreeCADGui.removeWorkbench(name)
            removed.append(name)
        except Exception as exc:  # un atelier impossible à retirer ne doit pas bloquer le démarrage
            FreeCAD.Console.PrintWarning("CAM2027: workbench %s not removed: %s\n" % (name, exc))
    return removed


def load_gui_modules():
    """Modules graphiques du moteur CAM normalement chargés par l'atelier CAM (désormais retiré)."""
    for name in ("PartGui", "PathGui", "MeshGui"):
        try:
            __import__(name)
        except ImportError as exc:
            FreeCAD.Console.PrintWarning("CAM2027: %s not loaded: %s\n" % (name, exc))


def window_title():
    from ..version import __version__, RELEASE_STAGE

    return " ".join(part for part in (APP_NAME, __version__, RELEASE_STAGE) if part)


def _freecad_version():
    v = FreeCAD.Version()
    return "%s.%s.%s" % (v[0], v[1], v[2])


def fix_title(title):
    """« Projet - CAM2027 1.1.4 » -> « Projet - Fraiz 0.3.0 » (version de FreeCAD remplacée)."""
    for name in (APP_NAME, APP_ID):
        wrong = "%s %s" % (name, _freecad_version())
        if wrong in title:
            return title.replace(wrong, window_title())
    return title


_title_filter = None


def apply_title():
    """Titre « CAM2027 <version> » maintenu : FreeCAD recompose le titre à chaque document avec sa version."""
    import FreeCADGui
    from .qt import QtCore

    global _title_filter
    mw = FreeCADGui.getMainWindow()

    class TitleFilter(QtCore.QObject):
        def eventFilter(self, obj, event):
            if event.type() == QtCore.QEvent.WindowTitleChange:
                fixed = fix_title(obj.windowTitle())
                if fixed != obj.windowTitle():
                    obj.setWindowTitle(fixed)
            return False

    if _title_filter is None:
        _title_filter = TitleFilter(mw)
        mw.installEventFilter(_title_filter)
    current = mw.windowTitle().replace("[*]", "").strip()
    if current in ("", APP_NAME, APP_ID) or current.startswith((APP_NAME + " ", APP_ID + " ")):
        mw.setWindowTitle("[*] " + window_title())
    else:
        mw.setWindowTitle(fix_title(mw.windowTitle()))
    return mw.windowTitle()


def hide_workbench_selector():
    """Retire le sélecteur d'atelier (barre « Workbench » et Affichage > Sélecteur d'atelier) :
    dans le logiciel il n'y a qu'un atelier, la liste ne montrerait que CAM2027 et « <none> »."""
    import FreeCADGui
    from .qt import QtWidgets

    mw = FreeCADGui.getMainWindow()
    FreeCAD.ParamGet("User parameter:BaseApp/MainWindow/Toolbars").SetBool("Workbench", False)
    hidden = 0
    for tb in mw.findChildren(QtWidgets.QToolBar):
        if tb.objectName() == "Workbench":
            for action in list(tb.actions()):
                tb.removeAction(action)
            tb.toggleViewAction().setVisible(False)
            tb.hide()
            hidden += 1
    for top in mw.menuBar().actions():
        menu = top.menu()
        if menu is None:
            continue
        for action in list(menu.actions()):
            sub = action.menu()
            if sub is not None and any(a.text() == APP_NAME for a in sub.actions()):
                menu.removeAction(action)  # Affichage > Sélecteur d'atelier
                hidden += 1
    return hidden


# -- menus et barres d'outils du logiciel (WorkbenchManipulator de FreeCAD) -------------------------

#: commandes FreeCAD retirées des menus (modélisation, macros, outils de développement, liens FreeCAD)
REMOVED_MENU_ITEMS = (
    # Fichier : « Nouveau document » remplacé par « Nouveau projet », import / export génériques remplacés
    "Std_New", "Std_Revert", "Std_Import", "Std_Export", "Std_MergeProjects", "Std_ProjectInfo", "Std_Print",
    "Std_PrintPreview", "Std_PrintPdf",
    # Édition : outils de modélisation et de sélection avancée
    "Std_Cut", "Std_Copy", "Std_Paste", "Std_DuplicateSelection", "Std_BoxSelection", "Std_BoxElementSelection",
    "Std_SelectAll", "Std_Delete", "Std_SendToPythonConsole", "Std_Placement", "Std_TransformManip",
    "Std_Alignment", "Std_Edit", "Std_Properties", "Std_UserEditMode",
    # Affichage : outils de modélisation / démonstration
    "Std_ViewCreate", "Std_FreezeViews", "Std_SelBoundingBox", "Std_ViewDockUndockFullscreen",
    "Std_ToggleClipPlane", "Std_TextureMapping", "Std_ViewVR", "Std_ToggleNavigation", "Std_RandomColor",
    "Std_Workbench", "Std_LinkSelectActions", "Std_TreeViewActions", "&Stereo",
    # Aide : liens vers FreeCAD (le logiciel n'est pas une version officielle de FreeCAD)
    "Std_FreeCADUserHub", "Std_FreeCADForum", "Std_ReportBug", "Std_DevHandbook", "Std_PythonHelp",
    "Std_FreeCADWebsite", "Std_FreeCADDonation", "Std_OnlineHelp", "Std_About", "Std_WhatsThis",
    "Std_RestartInSafeMode",
    # menus entiers
    "&Tools", "&Macro", "&Windows",
)

#: barres d'outils FreeCAD retirées
REMOVED_TOOLBARS = ("Clipboard", "Macro", "Structure", "Help", "Workbench", "Individual Views")


class CamOnlyManipulator(object):
    """Menus / barres d'outils réduits au métier FAO (réappliqué par FreeCAD à chaque reconstruction)."""

    def modifyMenuBar(self):
        # ajouts d'abord : leurs repères (Std_WhatsThis…) sont retirés ensuite
        changes = [
            {"insert": "CAM2027_NewProject", "menuItem": "Std_Open"},
            {"insert": "CAM2027_ImportModel", "menuItem": "Std_RecentFiles", "after": ""},
            {"append": "CAM2027_Theme", "menuItem": "Std_DrawStyle"},
            {"append": "CAM2027_Language", "menuItem": "CAM2027_Theme"},
            {"append": "CAM2027_AdvancedMode", "menuItem": "Std_DrawStyle"},
            {"append": "CAM2027_UseGpu", "menuItem": "Std_DrawStyle"},
            {"append": "CAM2027_ResetLayout", "menuItem": "Std_DrawStyle"},
            {"append": "CAM2027_ReportBug", "menuItem": "Std_WhatsThis"},
            {"append": "CAM2027_SuggestFeature", "menuItem": "CAM2027_ReportBug"},
            {"append": "CAM2027_SupportProject", "menuItem": "CAM2027_SuggestFeature"},
            {"append": "CAM2027_About", "menuItem": "CAM2027_SupportProject"},
        ]
        changes += [{"remove": name} for name in REMOVED_MENU_ITEMS]
        return changes

    def modifyToolBars(self):
        changes = [{"remove": name} for name in REMOVED_TOOLBARS]
        changes += [
            {"remove": "Std_New"},  # « Nouveau projet » est déjà en tête de la barre CAM2027
            {"remove": "Std_TreeViewActions"},
            {"remove": "Std_Measure"},
            {"remove": "Std_DrawStyle"},  # menu déroulant à l'icône du style choisi (style FreeCAD) ; reste dans Affichage
        ]
        return changes


_manipulator = None


def install_manipulator():
    """Enregistre le manipulateur (une fois) ; FreeCAD l'applique à la construction des menus."""
    import FreeCADGui

    global _manipulator
    if _manipulator is None:
        _manipulator = CamOnlyManipulator()
        FreeCADGui.addWorkbenchManipulator(_manipulator)
    return _manipulator


def fix_menu_titles(titles):
    """Rétablit les accents des titres de menu (FreeCAD relit le titre UTF-8 en Latin-1 : « PrÃ©parer »)."""
    import FreeCADGui

    wanted = {t.encode("utf-8").decode("latin-1"): t for t in titles if t != t.encode("utf-8").decode("latin-1")}
    if not wanted:
        return 0
    fixed = 0
    for action in FreeCADGui.getMainWindow().menuBar().actions():
        if action.text() in wanted:
            action.setText(wanted[action.text()])
            fixed += 1
    return fixed


_menu_guard = None


def guard_menu_titles(titles):
    """Garde les accents des titres de menu : FreeCAD reconstruit la barre de menus (mode avancé, retour sur
    l'atelier...) et relit chaque fois le titre en Latin-1. Un filtre d'événements sur la barre corrige les
    titres à chaque menu ajouté ou modifié."""
    import FreeCADGui
    from PySide import QtCore

    global _menu_guard
    bar = FreeCADGui.getMainWindow().menuBar()
    if _menu_guard is not None:
        _menu_guard.titles = list(titles)
        fix_menu_titles(titles)
        return _menu_guard

    class _Guard(QtCore.QObject):
        def __init__(self, parent, titles):
            super(_Guard, self).__init__(parent)
            self.titles = list(titles)
            self.busy = False

        def eventFilter(self, obj, event):
            if event.type() in (QtCore.QEvent.ActionAdded, QtCore.QEvent.ActionChanged) and not self.busy:
                self.busy = True  # setText déclenche lui-même ActionChanged
                try:
                    fix_menu_titles(self.titles)
                finally:
                    self.busy = False
            return False

    _menu_guard = _Guard(bar, titles)
    bar.installEventFilter(_menu_guard)
    fix_menu_titles(titles)
    return _menu_guard


# -- rapport de plantage -----------------------------------------------------------------------------

#: messages Qt sans conséquence pour l'utilisateur : au journal seulement, pas dans le rapport.
#: « wglMakeCurrent() failed » : à la fermeture, le simulateur de FreeCAD (DlgCAMSimulator::doGlCleanup) remet
#: le contexte OpenGL de la vue 3D sur sa propre fenêtre, de format de pixel différent ; Windows refuse, rien
#: d'autre ne change (la vue 3D reprend son contexte au dessin suivant)
QUIET_QT_MESSAGES = ("wglMakeCurrent() failed",)
_qt_handler = None


def _forward(kind, text):
    getattr(FreeCAD.Console, {"log": "PrintLog", "warning": "PrintWarning", "error": "PrintError"}[kind])(text)


def install_qt_message_filter():
    """Remplace le relais des messages Qt de FreeCAD par le même relais (journal / avertissement / erreur, catégorie
    entre parenthèses), sauf pour ``QUIET_QT_MESSAGES``, envoyés au journal."""
    global _qt_handler
    from .qt import QtCore

    def handler(mode, context, message):
        category = getattr(context, "category", None)
        text = ("(%s) " % category if category and category != "default" else "") + message + "\n"
        if mode in (QtCore.QtMsgType.QtDebugMsg, QtCore.QtMsgType.QtInfoMsg) or any(
                q in message for q in QUIET_QT_MESSAGES):
            _forward("log", text)
        elif mode == QtCore.QtMsgType.QtWarningMsg:
            _forward("warning", text)
        else:
            _forward("error", text)

    if _qt_handler is None:
        _qt_handler = handler
        QtCore.qInstallMessageHandler(handler)
    return _qt_handler


_crash_log = None


def enable_crash_log():
    """Écrit la pile Python de chaque thread dans ``<réglages>/crash-python.log`` en cas de plantage
    (violation d'accès, débordement de pile) : sans cela, un plantage ne laisse qu'un vidage Windows."""
    import datetime
    import faulthandler
    import os

    global _crash_log
    if _crash_log is not None:
        return _crash_log.name
    path = os.path.join(FreeCAD.getUserAppDataDir(), "crash-python.log")
    try:
        _crash_log = open(path, "a", encoding="utf-8")
        _crash_log.write("\n=== Fraiz started %s ===\n" % datetime.datetime.now().isoformat(timespec="seconds"))
        _crash_log.flush()
        faulthandler.enable(_crash_log, all_threads=True)
    except OSError:
        _crash_log = None
        return None
    return path


# -- panneau Tâches ---------------------------------------------------------------------------------

_task_timer = None


def _in_overlay(dock):
    """Vrai quand le panneau est logé dans une superposition FreeCAD (Gui::OverlayTabWidget)."""
    w = dock.parentWidget()
    while w is not None:
        if w.metaObject().className() == "Gui::OverlayTabWidget":
            return True
        w = w.parentWidget()
    return False


def tidy_task_dock():
    """Masque le panneau « Tâches » quand aucune tâche n'est ouverte (sinon il reste vide à côté de l'arbre).
    FreeCAD le rouvre de lui-même à l'ouverture d'une tâche (simulateur...). Retourne True s'il a été masqué."""
    import FreeCADGui
    from .qt import QtWidgets

    dock = FreeCADGui.getMainWindow().findChild(QtWidgets.QDockWidget, "Tasks")
    if dock is not None and _in_overlay(dock):
        # mode superposition de FreeCAD (profil) : le panneau passe pour masqué, mais son cadre vide de la
        # superposition reste par-dessus la vue 3D ; tous les panneaux reviennent à leur place
        FreeCADGui.runCommand("Std_DockOverlayAll")
    if FreeCADGui.Control.activeDialog():
        return False
    if dock is not None and dock.isVisible():
        dock.hide()
        return True
    return False


def install_task_dock_tidier(interval_ms=700):
    """Contrôle léger et périodique (aucun signal Qt ne signale la fin d'une tâche FreeCAD)."""
    global _task_timer
    from .qt import QtCore

    if _task_timer is None:
        _task_timer = QtCore.QTimer()
        _task_timer.setInterval(interval_ms)
        _task_timer.timeout.connect(tidy_task_dock)
        _task_timer.start()
    return _task_timer


# -- mode avancé et disposition par défaut ---------------------------------------------------------

PARAM = "User parameter:BaseApp/Preferences/CAM2027"


def advanced_mode():
    """Mode avancé : éditeur de propriétés FreeCAD visible (préférence, faux par défaut)."""
    import FreeCAD

    return FreeCAD.ParamGet(PARAM).GetBool("AdvancedMode", False)


def _property_views():
    import FreeCADGui
    from .qt import QtWidgets

    return [w for w in FreeCADGui.getMainWindow().findChildren(QtWidgets.QWidget)
            if w.metaObject().className() == "Gui::PropertyView"]


def apply_advanced_mode(on=None):
    """Mode avancé : arbre FreeCAD (dock « Modèle ») et éditeur de propriétés visibles ; sinon masqués, la
    navigation passe par le navigateur métier. Retourne le nombre de vues de propriétés touchées."""
    import FreeCAD
    import FreeCADGui
    from .qt import QtWidgets

    if on is None:
        on = advanced_mode()
    else:
        FreeCAD.ParamGet(PARAM).SetBool("AdvancedMode", bool(on))
    views = _property_views()
    for view in views:
        view.setVisible(bool(on))
    if is_standalone():
        model = FreeCADGui.getMainWindow().findChild(QtWidgets.QDockWidget, "Model")
        if model is not None:
            model.setVisible(bool(on))
        show_properties_command(on)
    return len(views)


def show_properties_command(on):
    """[N6 FZ3, C010] « Propriétés » du menu contextuel de l'arbre (``Std_Properties``, ajouté par FreeCAD après
    les ateliers : pas retirable par le manipulateur) seulement en mode avancé : hors mode avancé, l'éditeur de
    propriétés est masqué et la commande n'affichait rien (l'outil se modifie dans la bibliothèque d'outils).
    Retourne le nombre d'actions touchées."""
    import FreeCADGui

    try:
        actions = FreeCADGui.Command.get("Std_Properties").getAction()
    except Exception:
        return 0
    for action in actions:
        action.setVisible(bool(on))
    return len(actions)


def tidy_toolbars():
    """Logiciel autonome : les barres FreeCAD et les anciennes barres CAM2027 sont rangées (la barre des espaces
    porte les commandes globales ; menus et raccourcis restent) ; retourne les barres masquées."""
    import FreeCADGui
    from .qt import QtWidgets
    from . import shell

    import FreeCAD
    from .qt import QtCore

    params = FreeCAD.ParamGet("User parameter:BaseApp/MainWindow/Toolbars")
    hidden = []
    for tb in FreeCADGui.getMainWindow().findChildren(QtWidgets.QToolBar):
        name = tb.objectName()
        if name in shell.STANDALONE_HIDDEN_TOOLBARS:
            params.SetBool(name, False)  # FreeCAD relit cette préférence quand il reconstruit les barres
            if tb.isVisible():
                tb.hide()
                hidden.append(name)
    if not getattr(tidy_toolbars, "_scheduled", False):
        # les barres de l'atelier sont construites juste après Activated : repasser une fois ensuite
        tidy_toolbars._scheduled = True

        def again():
            tidy_toolbars._scheduled = False
            tidy_toolbars()

        QtCore.QTimer.singleShot(300, again)
    return hidden


#: panneaux FreeCAD masqués par la disposition par défaut (partout), et dans le logiciel autonome seulement
HIDDEN_DOCKS = ("Report view", "Python console", "Selection view")
STANDALONE_HIDDEN_DOCKS = ("Model", "CAM2027_ToolLibrary", "Tasks")


def reset_layout():
    """Disposition par défaut : barre des espaces en haut, navigateur à gauche, panneau contextuel à droite
    (fermé tant qu'aucune tâche), bibliothèque et arbre FreeCAD sur demande, barres FreeCAD rangées."""
    import FreeCADGui
    from .qt import QtCore, QtWidgets
    from . import shell

    mw = FreeCADGui.getMainWindow()
    areas = {"CAM2027_Project": QtCore.Qt.LeftDockWidgetArea, "CAM2027_Inspector": QtCore.Qt.RightDockWidgetArea}
    for dock in mw.findChildren(QtWidgets.QDockWidget):
        name = dock.objectName()
        if name in areas:
            dock.setFloating(False)
            mw.addDockWidget(areas[name], dock)
            dock.setVisible(name == "CAM2027_Project")
        elif name in HIDDEN_DOCKS or (is_standalone() and name in STANDALONE_HIDDEN_DOCKS):
            dock.hide()
    s = shell.install()
    if s is not None:
        s.bar.show()
        try:
            mw.resizeDocks([s.nav_dock, s.insp_dock], [shell.NAVIGATOR_WIDTH, shell.INSPECTOR_WIDTH], QtCore.Qt.Horizontal)
        except Exception:
            pass
        if s.inspector.page is not None:
            s.insp_dock.show()
            s.apply_width_rule()
    if is_standalone():
        tidy_toolbars()
    else:
        for tb in mw.findChildren(QtWidgets.QToolBar):
            if tb.objectName() in ("File", "Edit", "View", "CAM2027"):
                tb.show()
    apply_advanced_mode(False)
