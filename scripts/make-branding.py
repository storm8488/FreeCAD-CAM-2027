# SPDX-License-Identifier: LGPL-2.1-or-later
"""Fabrique les images de marque de Fraiz à partir du symbole vectoriel ``Resources/icons/CAM2027.svg``.

    set CAM2027_BRANDING_OUT=src\Mod\CAM2027\Resources\branding
    freecad.exe scripts\make-branding.py      (il faut l'interface pour les polices et QtSvg)

Le symbole (carré sombre, Z en parcours d'outil, fraise orange) est rendu à la taille voulue ; le nom
« fraiz » (Segoe UI Black, minuscules) et la ligne « FAO · USINAGE CNC » sont posés à sa droite.
Les noms de fichiers gardent le préfixe ``cam2027-`` (identifiant interne, lu par le code et la construction).

Sorties (PNG, sauf l'icône) :
- ``cam2027-mark.png`` : symbole seul, carré 512 px (fonds clairs et sombres) ;
- ``cam2027-logo-light.png`` / ``cam2027-logo-dark.png`` : logo horizontal pour fond clair / sombre (français) ;
  ``…-en.png`` : mêmes logos, ligne « CAM · CNC MACHINING » (interface en anglais) ;
- ``cam2027-splash.png`` : écran de démarrage (fond clair, 760 × 380), en anglais : il s'affiche avant que la
  langue de l'interface soit connue ;
- ``cam2027-icon.png`` : icône 256 px (symbole), base du ``.ico`` fabriqué à la construction ;
- ``cam2027-programlogo.png`` : logo sombre de 28 px de haut (coin de la fenêtre principale).
Les images produites sont enregistrées dans le dépôt : la construction n'a besoin d'aucune police.
"""

import os

from PySide import QtCore, QtGui, QtSvg, QtWidgets

DARK_TEXT = "#111827"
LIGHT_TEXT = "#F1F5FA"
ACCENT = "#14B8A6"  # bas de l'écran de démarrage (entre le cyan et le vert du Z)
NAME = "fraiz"
MARK_SVG = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                        "src", "Mod", "CAM2027", "Resources", "icons", "CAM2027.svg")


def render_mark(size):
    """Symbole carré de ``size`` px rendu depuis le SVG (fond transparent)."""
    renderer = QtSvg.QSvgRenderer(MARK_SVG)
    if not renderer.isValid():
        raise SystemExit("symbole illisible : %s" % MARK_SVG)
    out = QtGui.QImage(size, size, QtGui.QImage.Format_ARGB32)
    out.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(out)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    renderer.render(p, QtCore.QRectF(0, 0, size, size))
    p.end()
    return out


def font(px, weight):
    f = QtGui.QFont("Segoe UI")
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


#: ligne sous le nom, par langue de l'interface
TAGS = {"fr": "FAO · USINAGE CNC", "en": "CAM · CNC MACHINING"}


def wordmark(text_colour, tag=TAGS["fr"], height=360):
    """Logo horizontal : symbole + « fraiz » + ``tag``."""
    m = render_mark(height)
    name_font = font(int(height * 0.50), QtGui.QFont.Black)
    name_font.setLetterSpacing(QtGui.QFont.PercentageSpacing, 96)
    tag_font = font(int(height * 0.12), QtGui.QFont.DemiBold)
    tag_font.setLetterSpacing(QtGui.QFont.PercentageSpacing, 140)
    fm_name, fm_tag = QtGui.QFontMetrics(name_font), QtGui.QFontMetrics(tag_font)
    text_w = max(fm_name.horizontalAdvance(NAME), fm_tag.horizontalAdvance(tag))
    gap = int(height * 0.14)
    w = m.width() + gap + text_w + int(height * 0.06)
    out = QtGui.QImage(w, height, QtGui.QImage.Format_ARGB32)
    out.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(out)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing)
    p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
    p.drawImage(0, 0, m)
    x = m.width() + gap
    p.setFont(name_font)
    p.setPen(QtGui.QColor(text_colour))
    p.drawText(x, int(height * 0.60), NAME)
    p.setFont(tag_font)
    p.setPen(QtGui.QColor(text_colour))
    p.drawText(x + int(height * 0.02), int(height * 0.86), tag)
    p.end()
    return out


def splash(logo_light, size=(760, 380)):
    w, h = size
    out = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32)
    out.fill(QtGui.QColor("#F7F9FC"))
    p = QtGui.QPainter(out)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing)
    p.fillRect(0, h - 8, w, 8, QtGui.QColor(ACCENT))
    logo = logo_light.scaledToWidth(int(w * 0.66), QtCore.Qt.SmoothTransformation)
    p.drawImage((w - logo.width()) // 2, int(h * 0.16), logo)
    p.setFont(font(15, QtGui.QFont.Normal))
    p.setPen(QtGui.QColor("#4B5563"))
    p.drawText(QtCore.QRect(0, int(h * 0.72), w, 24), QtCore.Qt.AlignHCenter,
               "Open-source CAM built on FreeCAD and its CAM workbench - LGPL-2.1+")
    p.end()
    return out


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    outputs = {
        "cam2027-mark.png": render_mark(512),
        "cam2027-icon.png": render_mark(256),
        "cam2027-logo-light.png": wordmark(DARK_TEXT),
        "cam2027-logo-dark.png": wordmark(LIGHT_TEXT),
        "cam2027-logo-light-en.png": wordmark(DARK_TEXT, TAGS["en"]),
        "cam2027-logo-dark-en.png": wordmark(LIGHT_TEXT, TAGS["en"]),
    }
    outputs["cam2027-splash.png"] = splash(outputs["cam2027-logo-light-en.png"])
    outputs["cam2027-programlogo.png"] = outputs["cam2027-logo-dark-en.png"].scaledToHeight(
        28, QtCore.Qt.SmoothTransformation)
    for name, image in outputs.items():
        path = os.path.join(out_dir, name)
        if not image.save(path, "PNG"):
            raise SystemExit("écriture impossible : %s" % path)
        print("%s : %d x %d" % (name, image.width(), image.height()))


try:
    main(os.environ["CAM2027_BRANDING_OUT"])
finally:
    app = QtWidgets.QApplication.instance()
    if app is not None:
        QtCore.QTimer.singleShot(200, app.quit)
