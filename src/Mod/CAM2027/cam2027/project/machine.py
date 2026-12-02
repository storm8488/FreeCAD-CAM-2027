# SPDX-License-Identifier: LGPL-2.1-or-later
"""Profil machine.

Toute donnée inconnue vaut ``None`` et est affichée « à renseigner ». Aucune
course, avance maximale, plage de broche ni caractéristique de l'axe A n'est
déduite du modèle de machine : elles proviennent uniquement de l'utilisateur.
"""

from ..i18n import UserError, tr
from ..ids import new_id
from ..version import DATA_VERSION

CONTROLLERS = ("grbl", "linuxcnc", "mach3", "marlin", "smoothie", "unknown")


class RotaryAxis(object):
    """Axe rotatif A (par convention autour de X)."""

    FIELDS = (
        "name",
        "about",
        "positive_direction",
        "center_offset_mm",
        "min_deg",
        "max_deg",
        "max_feed_deg_min",
        "acceleration_deg_s2",
        "angle_mode",
        "chuck_diameter_mm",
        "chuck_length_mm",
        "jaw_count",
        "tailstock",
        "present",
        "chuck_jaw_length_mm",
        "chuck_jaw_diameter_mm",
        "tailstock_diameter_mm",
        "tailstock_length_mm",
    )

    def __init__(self, **kwargs):
        self.name = kwargs.pop("name", "A")
        self.about = kwargs.pop("about", "X")
        self.positive_direction = kwargs.pop("positive_direction", None)  # "ccw_looking_from_plus_x" ...
        self.center_offset_mm = kwargs.pop("center_offset_mm", None)  # (y, z) du centre de rotation
        self.min_deg = kwargs.pop("min_deg", None)
        self.max_deg = kwargs.pop("max_deg", None)
        self.max_feed_deg_min = kwargs.pop("max_feed_deg_min", None)
        self.acceleration_deg_s2 = kwargs.pop("acceleration_deg_s2", None)
        self.angle_mode = kwargs.pop("angle_mode", None)  # "continuous" | "wrap_360" | "limited"
        self.chuck_diameter_mm = kwargs.pop("chuck_diameter_mm", None)
        self.chuck_length_mm = kwargs.pop("chuck_length_mm", None)
        self.jaw_count = kwargs.pop("jaw_count", None)
        self.tailstock = kwargs.pop("tailstock", None)  # bool ou None
        self.present = kwargs.pop("present", False)
        # mors : dépassement devant la face du mandrin (le long de X, jusqu'au brut) et diamètre de leur enveloppe ;
        # ``chuck_length_mm`` est alors la longueur du corps seul (sans mors : longueur totale comptée depuis le brut)
        self.chuck_jaw_length_mm = kwargs.pop("chuck_jaw_length_mm", None)
        self.chuck_jaw_diameter_mm = kwargs.pop("chuck_jaw_diameter_mm", None)
        # contre-pointe (facultative) : diamètre et longueur de son enveloppe côté X max
        self.tailstock_diameter_mm = kwargs.pop("tailstock_diameter_mm", None)
        self.tailstock_length_mm = kwargs.pop("tailstock_length_mm", None)
        if kwargs:
            raise UserError("rotary axis: unknown fields {fields}", fields=sorted(kwargs))

    def to_dict(self):
        return {f: getattr(self, f) for f in self.FIELDS}

    @classmethod
    def from_dict(cls, d):
        return cls(**d)


#: libellés anglais (traduits par l'interface) des champs machine, y compris ceux de l'axe A
FIELD_LABELS = {
    "name": "Name", "vendor": "Vendor", "model": "Model", "controller": "Controller",
    "post_processor": "Post processor", "post_processor_args": "Post arguments",
    "travel_x_mm": "Travel X (mm)", "travel_y_mm": "Travel Y (mm)", "travel_z_mm": "Travel Z (mm)",
    "max_feed_xy_mm_min": "Max feed XY (mm/min)", "max_feed_z_mm_min": "Max feed Z (mm/min)",
    "acceleration_mm_s2": "Acceleration (mm/s²)",
    "spindle_min_rpm": "Spindle min (rpm)", "spindle_max_rpm": "Spindle max (rpm)",
    "spindle_power_w": "Spindle power (W)", "collet": "Collet", "notes": "Notes",
    "tool_change": "Tool change", "coolant_options": "Coolant options", "feed_mode_rotary": "Rotary feed mode (G93/G94)",
    "rotary.positive_direction": "A axis positive direction", "rotary.center_offset_mm": "A axis centre offset (mm)",
    "rotary.min_deg": "A axis min (deg)", "rotary.max_deg": "A axis max (deg)",
    "rotary.max_feed_deg_min": "A axis max feed (deg/min)", "rotary.angle_mode": "A axis angle mode",
    "rotary.acceleration_deg_s2": "A axis acceleration (deg/s²)",
    "rotary.chuck_diameter_mm": "Chuck diameter (mm)", "rotary.chuck_length_mm": "Chuck length (mm)",
    "rotary.jaw_count": "Jaw count", "rotary.tailstock": "Tailstock",
    "rotary.chuck_jaw_length_mm": "Jaw length past the chuck face (mm)",
    "rotary.chuck_jaw_diameter_mm": "Jaw envelope diameter (mm)",
    "rotary.tailstock_diameter_mm": "Tailstock diameter (mm)", "rotary.tailstock_length_mm": "Tailstock length (mm)",
}

#: mandrin K12-100 (4 mors autocentrants, Ø 100) de l'utilisateur, cotes catalogue : corps Ø 100 (D), hauteur du
#: corps sans les mors H1 = 55 mm, hauteur totale mors compris H = 74,5 mm (mors : 19,5 mm devant la face),
#: 3 vis M8, serrage extérieur jusqu'à Ø 80 environ. Sources : Machinery House, fiche C721 « 4 Jaw Self Centring
#: Lathe Chuck - K12-100 » (https://the.machineryhouse.com.au/print?code=c721 : D1 72, D2 84, D3 22, H 74,5,
#: H1 55, h 3,5) ; Little Machine Shop 2361 (hauteur 55 mm, 3 M8, jusqu'à Ø 80). Le catalogue ne donne pas
#: l'enveloppe radiale des mors : le diamètre du corps est pris (prudent), à mesurer et corriger dans le profil.
K12_100 = {
    "chuck_diameter_mm": 100.0,
    "chuck_length_mm": 55.0,
    "chuck_jaw_length_mm": 19.5,
    "chuck_jaw_diameter_mm": 100.0,
    "jaw_count": 4,
}


def fill_chuck(rotary, preset=K12_100, overwrite=False):
    """Écrit les cotes du mandrin ``preset`` dans l'axe ``rotary`` : seulement les champs vides, sauf ``overwrite``
    (les valeurs saisies par l'utilisateur sont gardées)."""
    for key, value in preset.items():
        if overwrite or getattr(rotary, key) is None:
            setattr(rotary, key, value)
    return rotary


class MachineProfile(object):
    FIELDS = (
        "name",
        "vendor",
        "model",
        "controller",
        "post_processor",
        "post_processor_args",
        "travel_x_mm",
        "travel_y_mm",
        "travel_z_mm",
        "max_feed_xy_mm_min",
        "max_feed_z_mm_min",
        "acceleration_mm_s2",
        "spindle_min_rpm",
        "spindle_max_rpm",
        "spindle_power_w",
        "collet",
        "tool_change",
        "coolant_options",
        "feed_mode_rotary",
        "notes",
    )

    def __init__(self, name, **kwargs):
        self.id = kwargs.pop("id", None) or new_id()
        self.name = name
        self.vendor = kwargs.pop("vendor", "")
        self.model = kwargs.pop("model", "")
        self.controller = kwargs.pop("controller", "unknown")
        self.post_processor = kwargs.pop("post_processor", None)
        self.post_processor_args = kwargs.pop("post_processor_args", "")
        self.travel_x_mm = kwargs.pop("travel_x_mm", None)
        self.travel_y_mm = kwargs.pop("travel_y_mm", None)
        self.travel_z_mm = kwargs.pop("travel_z_mm", None)
        self.max_feed_xy_mm_min = kwargs.pop("max_feed_xy_mm_min", None)
        self.max_feed_z_mm_min = kwargs.pop("max_feed_z_mm_min", None)
        self.acceleration_mm_s2 = kwargs.pop("acceleration_mm_s2", None)  # estimation du temps (S5) ; inconnue = 500 supposé
        self.spindle_min_rpm = kwargs.pop("spindle_min_rpm", None)
        self.spindle_max_rpm = kwargs.pop("spindle_max_rpm", None)
        self.spindle_power_w = kwargs.pop("spindle_power_w", None)
        self.collet = kwargs.pop("collet", None)
        self.tool_change = kwargs.pop("tool_change", "manual")
        self.coolant_options = list(kwargs.pop("coolant_options", ["none"]))
        self.feed_mode_rotary = kwargs.pop("feed_mode_rotary", None)  # "G93" | "G94" | None
        self.notes = kwargs.pop("notes", "")
        # palpeur : present, tip_diameter_mm, plate_thickness_mm, feed_mm_min, travel_mm, tool_number (project/probe.py)
        self.probe = dict(kwargs.pop("probe", None) or {})
        rotary = kwargs.pop("rotary", None)
        self.rotary = RotaryAxis.from_dict(rotary) if isinstance(rotary, dict) else (rotary or RotaryAxis())
        if kwargs:
            raise UserError("machine: unknown fields {fields}", fields=sorted(kwargs))
        if self.controller not in CONTROLLERS:
            raise UserError("machine: unknown controller {controller}", controller=repr(self.controller))

    #: champs demandés par la page Machine ; les autres n'y ont pas de case : les exiger empêchait toute
    #: validation de la machine (mode d'avance rotatif, mandrin, contre-pointe...)
    NOT_ASKED = ("feed_mode_rotary",)
    ROTARY_ASKED = ("positive_direction", "center_offset_mm", "min_deg", "max_deg", "max_feed_deg_min")

    def unknown_fields(self):
        """Champs de la page Machine encore à renseigner (None)."""
        missing = [f for f in self.FIELDS if f not in self.NOT_ASKED and getattr(self, f) is None]
        if self.rotary.present:
            missing += ["rotary.%s" % f for f in self.ROTARY_ASKED if getattr(self.rotary, f) is None]
        return missing

    def spindle_range_error(self):
        """``(mini, maxi)`` si la plage de broche est incohérente (mini > maxi), sinon None. Rien n'est corrigé."""
        lo, hi = self.spindle_min_rpm, self.spindle_max_rpm
        return (lo, hi) if lo is not None and hi is not None and lo > hi else None

    def to_dict(self):
        d = {"id": self.id, "data_version": DATA_VERSION}
        for f in self.FIELDS:
            d[f] = getattr(self, f)
        d["rotary"] = self.rotary.to_dict()
        d["probe"] = dict(self.probe)
        return d

    @classmethod
    def from_dict(cls, d):
        d = dict(d)
        d.pop("data_version", None)
        return cls(d.pop("name"), **d)


#: dernier profil appliqué par l'utilisateur (JSON) : repris par chaque nouveau projet
DEFAULT_PARAM = "User parameter:BaseApp/Preferences/CAM2027"


def default_machine():
    """Profil des nouveaux projets : le dernier appliqué dans la page Machine, sinon ``lunyee_4040_nova()``."""
    import json

    import FreeCAD

    text = FreeCAD.ParamGet(DEFAULT_PARAM).GetString("DefaultMachine", "")
    if text:
        try:
            m = MachineProfile.from_dict(json.loads(text))
            m.id = new_id()
            return m
        except Exception as exc:  # préférence abîmée : profil d'origine, sans bloquer le nouveau projet
            FreeCAD.Console.PrintWarning("Fraiz: saved machine profile ignored (%s)\n" % exc)
    return lunyee_4040_nova()


def save_default_machine(machine):
    """Garde ``machine`` pour les prochains projets."""
    import json

    import FreeCAD

    FreeCAD.ParamGet(DEFAULT_PARAM).SetString("DefaultMachine", json.dumps(machine.to_dict()))
    # écrit tout de suite : FreeCAD n'écrit user.cfg qu'à une fermeture normale ; Fraiz fermé par Windows
    # (« Ne répond pas ») perdait le profil saisi, à refaire au projet suivant
    try:
        FreeCAD.saveParameter("User parameter")
    except Exception as exc:
        FreeCAD.Console.PrintWarning("Fraiz: machine profile not written to disk yet (%s)\n" % exc)


def lunyee_4040_nova():
    """Profil de la machine de l'utilisateur ; les valeurs inconnues restent None.

    Seuls le nom, le fournisseur, la broche G-Penny 1,5 kW (puissance) et le
    pilotage par CNCjs sont connus. Le contrôleur et le postprocesseur sont
    des hypothèses signalées dans ``notes`` et doivent être confirmés.
    """
    return MachineProfile(
        "LUNYEE 4040 Nova",
        vendor="LUNYEE",
        model="4040 Nova",
        controller="grbl",
        post_processor="grbl",
        post_processor_args="--no-show-editor --precision=3",
        spindle_power_w=1500,
        tool_change="manual",
        coolant_options=["none"],
        notes=tr("Controller assumed to be GRBL (driven by CNCjs): to be confirmed. Travel, maximum feeds, spindle range, collet and A axis: to be filled in."),
        rotary=RotaryAxis(**K12_100),  # mandrin K12-100 de l'utilisateur, cotes catalogue (modifiables)
    )


#: réglages GRBL lus dans un relevé ``$$`` -> champ du profil ; plusieurs numéros pour un champ : la plus faible
#: valeur est gardée (avance et accélération XY : l'axe le plus lent limite)
GRBL_SETTINGS = (
    ("travel_x_mm", (130,)), ("travel_y_mm", (131,)), ("travel_z_mm", (132,)),
    ("max_feed_xy_mm_min", (110, 111)), ("max_feed_z_mm_min", (112,)),
    ("acceleration_mm_s2", (120, 121)),
    ("spindle_max_rpm", (30,)), ("spindle_min_rpm", (31,)),
    ("rotary.max_feed_deg_min", (113,)), ("rotary.acceleration_deg_s2", (123,)),
)


def parse_grbl_settings(text):
    """Valeurs du profil lues dans un relevé GRBL ``$$`` (copié de la console CNCjs ou d'un fichier .txt).

    Lignes entières ``$N=valeur`` (commentaire GRBL 0.9 « (x max travel, mm) » toléré) ; les autres lignes
    (commandes envoyées « > $130=600 », erreurs, valeurs mal formées) et les réglages non repris sont ignorés.
    Retourne ``{champ: float}`` pour les champs trouvés.
    """
    import re

    raw = {}
    for line in (text or "").splitlines():
        m = re.match(r"\s*\$(\d+)\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+))\s*(?:\([^)]*\))?\s*$", line)
        if m:
            raw[int(m.group(1))] = float(m.group(2))
    values = {}
    for field, numbers in GRBL_SETTINGS:
        # course, avance, accélération, broche max nulles ou négatives : réglage absent ou faux, ignoré ;
        # avance et accélération XY seulement si X et Y sont lus (Y seul relevait la limite d'un X plus lent)
        found = [raw[n] for n in numbers if n in raw and (raw[n] > 0 or (n == 31 and raw[n] == 0))]
        if found and len(found) == len(numbers):
            values[field] = min(found)
    return values


def grbl_changes(current, values):
    """``[(champ, ancienne, nouvelle)]`` des valeurs de ``values`` différentes de ``current`` (``{champ: valeur}``,
    nombre, texte ou None), dans l'ordre de ``GRBL_SETTINGS``."""
    changes = []
    for field, _numbers in GRBL_SETTINGS:
        if field not in values:
            continue
        old = current.get(field)
        try:
            same = old is not None and str(old).strip() != "" and abs(float(str(old).replace(",", ".")) - values[field]) < 1e-9
        except ValueError:
            same = False
        if not same:
            changes.append((field, old, values[field]))
    return changes
