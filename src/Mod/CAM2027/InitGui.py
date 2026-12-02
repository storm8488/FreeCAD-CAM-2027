# SPDX-License-Identifier: LGPL-2.1-or-later
"""Enregistrement de l'atelier CAM2027 dans l'interface FreeCAD.

FreeCAD exécute ce fichier avec des espaces de noms séparés : tout ce dont la
classe a besoin est défini dans ses méthodes (pas de variables de module).
"""

import FreeCADGui


class CAM2027Workbench(FreeCADGui.Workbench):
    MenuText = "Fraiz"
    ToolTip = "Fraiz - wood / plastics / aluminium CAM, XYZ and XYZ+A"

    def __init__(self):
        import os
        import sys

        icon = ""
        for p in sys.path:
            cand = os.path.join(p, "Resources", "icons", "CAM2027.svg")
            if os.path.isfile(cand):
                icon = cand
                break
        self.__class__.Icon = icon

    def Initialize(self):
        import FreeCAD
        from cam2027.gui import commands

        from cam2027.i18n import tr

        commands.register()
        self.appendToolbar("CAM2027", commands.TOOLBAR)
        self.appendToolbar("CAM2027 Drawing", commands.aspirecmds.DRAWING_MENU)  # S5 : dessin vectoriel
        # un menu par espace : Préparer / Dessiner / Usiner / Vérifier et exporter (accès complémentaire)
        for title, names in commands.STAGE_MENUS:
            self.appendMenu(tr(title), names)
        from cam2027.gui import standalone

        if not standalone.is_standalone():
            self.appendMenu("Fraiz", commands.WORKBENCH_MENU)
        FreeCAD.Console.PrintLog("CAM2027 workbench initialised\n")

    def Activated(self):
        import FreeCAD
        from cam2027.gui import decimalkeys, panels, prefs, standalone

        decimalkeys.install()  # point ou virgule dans toutes les cases de nombre
        from cam2027 import i18n

        # fenêtre Ouvrir et barre d'état du cœur en français (C058, C059) : avant tout le reste, pour qu'une erreur
        # plus loin dans l'ouverture ne l'empêche pas ; Std_Open lit le traducteur à chaque ouverture de la fenêtre
        i18n.install_core_translator()
        try:
            import FreeCADGui

            i18n.install_status_translator(FreeCADGui.getMainWindow().statusBar())
        except Exception as exc:
            FreeCAD.Console.PrintWarning("CAM2027: status translator not installed: %s\n" % exc)
        if standalone.is_standalone() and not getattr(self.__class__, "_stripped", False):
            standalone.load_gui_modules()
            removed = standalone.strip_workbenches()
            self.__class__._stripped = True
            standalone.apply_title()
            standalone.hide_workbench_selector()
            from cam2027.gui import welcome

            welcome.install()
            standalone.install_task_dock_tidier()
            standalone.enable_crash_log()
            standalone.install_qt_message_filter()
            FreeCAD.Console.PrintLog("CAM2027: standalone, %d workbenches removed\n" % len(removed))

        done = None
        try:
            done = prefs.apply_cam_only_profile()
        except Exception as exc:  # jamais bloquer l'atelier pour une préférence
            FreeCAD.Console.PrintWarning("CAM2027: CAM-only profile not applied: %s\n" % exc)
        else:
            if done:
                FreeCAD.Console.PrintLog("CAM2027: CAM-only profile applied (%d theme keys, %d workbenches hidden)\n"
                                         % (done["dark_pack"], len(done["hidden"])))
        try:
            # après le pack « FreeCAD Dark », qui contient ses propres couleurs de parcours
            prefs.apply_scene_colors(force=bool(done))
        except Exception as exc:
            FreeCAD.Console.PrintWarning("CAM2027: scene colours not applied: %s\n" % exc)
        from cam2027.gui import shell

        shell.install()  # barre des espaces, navigateur, panneau contextuel
        panels.ensure_project_panel()
        if standalone.is_standalone():
            standalone.tidy_toolbars()
        shell.shell().bar.show()
        self._fix_menu_titles()
        from PySide import QtCore
        from cam2027.gui import commands

        QtCore.QTimer.singleShot(0, commands.refresh_icons)  # barres construites juste après Activated
        try:
            from cam2027.gui import alpha

            alpha.install_status_badge()
        except Exception as exc:  # jamais bloquer l'atelier pour le repère alpha
            FreeCAD.Console.PrintWarning("CAM2027: alpha badge not installed: %s\n" % exc)
        if standalone.is_standalone():
            standalone.apply_advanced_mode()

    @staticmethod
    def _fix_menu_titles():
        from cam2027.gui import commands, standalone
        from cam2027.i18n import tr
        from PySide import QtCore

        titles = [tr(title) for title, _names in commands.STAGE_MENUS]
        # les menus de l'atelier sont construits juste après Activated
        QtCore.QTimer.singleShot(0, lambda: standalone.guard_menu_titles(titles))

    def Deactivated(self):
        # mode atelier dans un FreeCAD complet : la coquille se retire pour laisser les autres ateliers intacts
        from cam2027.gui import shell, standalone

        if not standalone.is_standalone() and shell._shell is not None:
            shell._shell.bar.hide()
            shell._shell.nav_dock.hide()
            shell._shell.insp_dock.hide()

    def GetClassName(self):
        return "Gui::PythonWorkbench"


FreeCADGui.addWorkbench(CAM2027Workbench())


def _cam2027_standalone_menus():
    # logiciel autonome : menus / barres FreeCAD réduits au métier, avant la première construction
    from cam2027.gui import standalone

    if standalone.is_standalone():
        standalone.install_manipulator()


_cam2027_standalone_menus()
