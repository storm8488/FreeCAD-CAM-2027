# SPDX-License-Identifier: LGPL-2.1-or-later
"""Traduction de l'atelier.

Les chaînes sources sont en anglais dans le code ; les catalogues JSON de
``cam2027/i18n/<langue>.json`` fournissent les traductions. La langue suit le
réglage « Général > Langue » de FreeCAD (``fr`` si FreeCAD est en français),
avec remplacement possible par la variable d'environnement ``CAM2027_LANG``.

Un catalogue JSON a été préféré aux fichiers Qt ``.qm`` parce que la
distribution Windows de FreeCAD n'embarque pas ``lrelease``. Les clés restent
les chaînes anglaises, ce qui permet une conversion ultérieure vers ``.ts``.
"""

import json
import os

import FreeCAD

_CATALOG_DIR = os.path.join(os.path.dirname(__file__), "i18n")
_catalog = None
_language = None

_FREECAD_LANGUAGE_CODES = {
    "French": "fr",
    "Français": "fr",
    "fr": "fr",
    "fr-FR": "fr",
}


def _detect_language():
    forced = os.environ.get("CAM2027_LANG")
    if forced:
        return forced.lower()[:2]
    try:
        grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/General")
        lang = grp.GetString("Language", "")
    except Exception:
        lang = ""
    if lang:
        return _FREECAD_LANGUAGE_CODES.get(lang, "en")
    # préférence absente : FreeCAD suit la locale du système
    code = ""
    try:
        from PySide import QtCore

        code = QtCore.QLocale.system().name()
    except Exception:
        try:
            import locale

            code = locale.getlocale()[0] or ""
        except Exception:
            code = ""
    return "fr" if code.lower().startswith("fr") else "en"


#: langues de l'interface : code -> nom du réglage « Langue » de FreeCAD
INTERFACE_LANGUAGES = {"en": "English", "fr": "French"}


def save_interface_language(code):
    """Enregistre la langue de l'interface (FreeCAD et CAM2027), appliquée au prochain démarrage."""
    FreeCAD.ParamGet("User parameter:BaseApp/Preferences/General").SetString("Language", INTERFACE_LANGUAGES[code])


def language():
    global _language
    if _language is None:
        _language = _detect_language()
    return _language


def set_language(code):
    """Force une langue (tests, préférence de l'atelier)."""
    global _language, _catalog
    _language = code
    _catalog = None


def _load_catalog():
    global _catalog
    if _catalog is not None:
        return _catalog
    _catalog = {}
    path = os.path.join(_CATALOG_DIR, "%s.json" % language())
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fp:
            data = json.load(fp)
        _catalog = {k: v for k, v in data.items() if not k.startswith("_")}
    return _catalog


def tr(text, **kwargs):
    """Traduit ``text`` puis applique ``str.format`` avec ``kwargs``."""
    translated = _load_catalog().get(text, text)
    if kwargs:
        try:
            return translated.format(**kwargs)
        except (KeyError, IndexError):
            return translated
    return translated


class Msg(str):
    """Message produit par le cœur, traduit à l'affichage : reste une chaîne anglaise (tests, journaux) et garde
    son gabarit et ses paramètres pour ``tr_msg``."""

    def __new__(cls, template, **params):
        obj = str.__new__(cls, template.format(**params) if params else template)
        obj.template = template
        obj.params = params
        return obj


class UserError(ValueError):
    """Erreur destinée à l'utilisateur (gabarit anglais + paramètres, traduite par ``tr_msg``)."""

    def __init__(self, template, **params):
        super(UserError, self).__init__(template.format(**params) if params else template)
        self.template = template
        self.params = params


class UserKeyError(KeyError):
    """Élément introuvable (outil, porte-outil…), même gabarit que ``UserError`` ; reste une ``KeyError`` pour le
    code appelant. ``str()`` donne le message sans les guillemets ajoutés par ``KeyError``."""

    def __init__(self, template, **params):
        super(UserKeyError, self).__init__(template.format(**params) if params else template)
        self.template = template
        self.params = params

    def __str__(self):
        return self.args[0]


def tr_msg(obj):
    """Texte traduit d'un ``Msg``, d'une ``UserError`` ou d'une chaîne (traduite si elle est au catalogue)."""
    parts = getattr(obj, "parts", None)
    if parts is not None:  # plusieurs messages joints
        return "; ".join(tr_msg(p) for p in parts)
    template = getattr(obj, "template", None)
    if template is not None:
        params = {k: (tr_msg(v) if isinstance(v, (Msg, UserError)) else v) for k, v in obj.params.items()}
        return tr(template, **params)
    return tr(str(obj))


def missing_translations(code="fr"):
    """Liste les chaînes utilisées par le code et absentes du catalogue (outil de contrôle)."""
    import re

    used = set()
    root = os.path.dirname(__file__)
    pattern = re.compile(r"\b(?:tr|Msg|UserError|UserKeyError)\(\s*([\"'])((?:\\.|(?!\1).)*)\1")
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(dirpath, name), "r", encoding="utf-8") as fp:
                    for m in pattern.finditer(fp.read()):
                        # échappements Python résolus sans abîmer les caractères non ASCII (°)
                        used.add(m.group(2).encode("latin-1", "backslashreplace").decode("unicode_escape"))
    path = os.path.join(_CATALOG_DIR, "%s.json" % code)
    with open(path, "r", encoding="utf-8") as fp:
        have = set(k for k in json.load(fp) if not k.startswith("_"))
    return sorted(used - have)


#: textes du cœur de FreeCAD (C++) absents de son catalogue français : fenêtre Ouvrir, barre d'état à l'ouverture
CORE_STRINGS_FR = {
    "Supported formats": "Formats pris en charge",
    "Importing project files...": "Importation des fichiers du projet...",
    "Postprocessing...": "Finalisation de l'ouverture...",
}

try:
    from PySide import QtCore as _QtCore
    from PySide import QtWidgets as _QtWidgets

    class CoreStringsTranslator(_QtCore.QTranslator):
        """Traduit en français quelques textes du cœur de FreeCAD, sans toucher aux fichiers amont : Qt interroge
        ce traducteur pour tout ``tr()`` du cœur, quel que soit son contexte ; ``None`` laisse la main aux autres."""

        def isEmpty(self):
            return False

        def translate(self, context, source, disambiguation=None, n=-1):
            return CORE_STRINGS_FR.get(source)
except ImportError:  # pas de Qt (outils de contrôle)
    CoreStringsTranslator = None

_core_translator = None


def install_core_translator():
    """Installe le traducteur des textes du cœur quand l'interface est en français ; faux sinon."""
    global _core_translator
    if CoreStringsTranslator is None or language() != "fr":
        return False
    if _core_translator is None:
        _core_translator = CoreStringsTranslator()
        _QtCore.QCoreApplication.installTranslator(_core_translator)
    return True


_status_hooked = None
_status_filter = None


def translate_status_message(text):
    """Texte français d'un message d'état du cœur (``None`` si ce n'est pas l'un des leurs)."""
    return CORE_STRINGS_FR.get(text) if language() == "fr" else None


def install_status_translator(status_bar):
    """Le cœur écrit « Importing project files... » dans la barre d'état sans passer par ``tr()`` (aucun traducteur ne
    l'atteint) et, dans FreeCAD 1.1, dans une étiquette de la barre plutôt que dans son message : on réécrit le texte
    anglais d'un des textes du cœur au moment où l'étiquette est peinte, et dans le message de la barre (C059). Sans
    effet hors français ou déjà installé."""
    global _status_hooked, _status_filter
    if CoreStringsTranslator is None or language() != "fr" or status_bar is None or _status_hooked is status_bar:
        return False

    class _PaintFilter(_QtCore.QObject):
        def eventFilter(self, obj, event):
            if event.type() == _QtCore.QEvent.Paint:
                french = translate_status_message(obj.text())
                if french:
                    obj.setText(french)
            return False

    _status_filter = _PaintFilter(status_bar)
    for label in status_bar.findChildren(_QtWidgets.QLabel):
        label.installEventFilter(_status_filter)

    def _on_message(text):
        french = translate_status_message(text)
        if french:
            status_bar.showMessage(french)

    status_bar.messageChanged.connect(_on_message)
    _status_hooked = status_bar
    return True


def remove_core_translator():
    global _core_translator
    if _core_translator is not None:
        _QtCore.QCoreApplication.removeTranslator(_core_translator)
        _core_translator = None
