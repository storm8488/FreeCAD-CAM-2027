# SPDX-License-Identifier: LGPL-2.1-or-later
"""Initialisation sans interface de l'atelier CAM2027 (FreeCADCmd et FreeCAD)."""

import FreeCAD

try:
    # avant le premier import de numpy (aucun Init.py ne le charge) : fils OpenBLAS limités dans Fraiz autonome
    from cam2027.gui import standalone as _standalone

    _standalone.limit_blas_threads()
except Exception as exc:  # pragma: no cover
    FreeCAD.Console.PrintWarning("CAM2027: BLAS threads not limited: %s\n" % exc)

try:
    import cam2027.compat as _compat

    _compat.check_minimum_version()
    FreeCAD.Console.PrintLog(
        "CAM2027 %s loaded (FreeCAD %s, tool API %s)\n"
        % (__import__("cam2027").__version__, _compat.freecad_version_string(), _compat.tool_api())
    )
except Exception as exc:  # pragma: no cover - visible dans la console FreeCAD
    FreeCAD.Console.PrintError("CAM2027: initialisation failed: %s\n" % exc)
