# SPDX-License-Identifier: LGPL-2.1-or-later
"""Stockage et manipulation d'une bibliothèque d'outils (fichier JSON ``.cam2027tools``).

Structure du fichier :

    {
      "format": "cam2027-tool-library",
      "data_version": 1,
      "id": "<uuid>", "name": "...", "revision": 12, "updated": "2026-10-20T10:00:00",
      "tools": [...], "holders": [...], "assemblies": [...]
    }

``revision`` est incrémenté à chaque sauvegarde. Un projet conserve un
instantané complet (voir :meth:`ToolLibrary.snapshot`) : une modification
ultérieure de la bibliothèque ne modifie jamais un projet existant.
"""

import copy
import datetime
import json
import os
import uuid

from ..i18n import UserError, UserKeyError
from ..ids import new_id
from ..version import DATA_VERSION
from .model import ToolDefinition, Holder, ToolAssembly, CuttingPreset, TOOL_TYPES

FORMAT = "cam2027-tool-library"
EXTENSION = ".cam2027tools"


class ToolLibrary(object):
    def __init__(self, name="Library", library_id=None):
        self.id = library_id or new_id()
        self.name = name
        self.revision = 0
        self.updated = None
        self.tools = {}
        self.holders = {}
        self.assemblies = {}
        self.path = None

    # -- accès ---------------------------------------------------------------

    def tool(self, tool_id):
        try:
            return self.tools[tool_id]
        except KeyError:
            raise UserKeyError("tool {id} not found", id=tool_id)

    def holder(self, holder_id):
        try:
            return self.holders[holder_id]
        except KeyError:
            raise UserKeyError("holder {id} not found", id=holder_id)

    def assembly(self, assembly_id):
        try:
            return self.assemblies[assembly_id]
        except KeyError:
            raise UserKeyError("assembly {id} not found", id=assembly_id)

    def resolve_assembly(self, assembly_id):
        """Retourne (assemblage, outil, porte-outil ou None) après validation."""
        asm = self.assembly(assembly_id)
        tool = self.tool(asm.tool_id)
        holder = self.holder(asm.holder_id) if asm.holder_id else None
        asm.validate_against(tool, holder)
        return asm, tool, holder

    # -- édition -------------------------------------------------------------

    def add_tool(self, tool):
        if tool.id in self.tools:
            raise UserError("tool already present: {id}", id=tool.id)
        self.tools[tool.id] = tool
        return tool

    def add_holder(self, holder):
        if holder.id in self.holders:
            raise UserError("holder already present: {id}", id=holder.id)
        self.holders[holder.id] = holder
        return holder

    def add_assembly(self, assembly):
        if assembly.id in self.assemblies:
            raise UserError("assembly already present: {id}", id=assembly.id)
        self.resolve_assembly_obj(assembly)
        self.assemblies[assembly.id] = assembly
        return assembly

    def resolve_assembly_obj(self, assembly):
        tool = self.tool(assembly.tool_id)
        holder = self.holder(assembly.holder_id) if assembly.holder_id else None
        assembly.validate_against(tool, holder)

    def remove_tool(self, tool_id):
        users = [a.name for a in self.assemblies.values() if a.tool_id == tool_id]
        if users:
            raise UserError("tool used by the assemblies: {users}", users=", ".join(users))
        del self.tools[tool_id]

    def remove_holder(self, holder_id):
        users = [a.name for a in self.assemblies.values() if a.holder_id == holder_id]
        if users:
            raise UserError("holder used by the assemblies: {users}", users=", ".join(users))
        del self.holders[holder_id]

    def remove_assembly(self, assembly_id):
        del self.assemblies[assembly_id]

    def duplicate_tool(self, tool_id):
        return self.add_tool(self.tool(tool_id).duplicate())

    def duplicate_holder(self, holder_id):
        return self.add_holder(self.holder(holder_id).duplicate())

    def set_favorite(self, tool_id, value=True):
        self.tool(tool_id).favorite = bool(value)

    def bulk_edit(self, tool_ids, **fields):
        """Édition groupée : applique les champs simples (material, coating, vendor,
        tags, flute_count, rotation) ou géométriques (préfixe ``geometry.``) à
        plusieurs outils. Chaque outil est revalidé ; une erreur annule tout."""
        originals = {tid: copy.deepcopy(self.tool(tid).to_dict()) for tid in tool_ids}
        try:
            for tid in tool_ids:
                tool = self.tool(tid)
                for key, value in fields.items():
                    if key.startswith("geometry."):
                        setattr(tool.geometry, key[len("geometry.") :], value)
                    elif key in ("material", "coating", "vendor", "tags", "flute_count", "rotation", "description"):
                        setattr(tool, key, value)
                    else:
                        raise UserError("bulk edit: field not allowed {key}", key=repr(key))
                tool.validate()
        except Exception:
            for tid, d in originals.items():
                self.tools[tid] = ToolDefinition.from_dict(d)
            raise

    # -- recherche -----------------------------------------------------------

    def search(self, text="", tool_type=None, material=None, favorites_only=False, tags=None):
        """Filtre les outils ; retourne une liste triée par nom."""
        text = (text or "").strip().lower()
        result = []
        for tool in self.tools.values():
            if tool_type and tool.tool_type != tool_type:
                continue
            if material and tool.material.lower() != material.lower():
                continue
            if favorites_only and not tool.favorite:
                continue
            if tags and not set(tags).issubset(set(tool.tags)):
                continue
            if text:
                haystack = " ".join(
                    [tool.name, tool.vendor, tool.product_id, tool.description, tool.tool_type, tool.type_label()]
                    + tool.tags
                ).lower()
                if text not in haystack and not _diameter_match(text, tool):
                    continue
            result.append(tool)
        result.sort(key=lambda t: t.name.lower())
        return result

    def assemblies_for_tool(self, tool_id):
        return [a for a in self.assemblies.values() if a.tool_id == tool_id]

    def ensure_usable(self, tool_id, preset_name="Default"):
        """Rend un outil utilisable par « Ajouter une opération » : un préréglage prudent s'il n'en a aucun
        (12 000 tr/min, 600 mm/min, à ajuster) et un assemblage par défaut s'il n'en a pas (numéro libre,
        premier porte-outil, sortie calculée ; sans porte-outil s'il ne convient pas). Une fraise créée dans la
        bibliothèque n'apparaissait sinon jamais dans la liste. Retourne True si quelque chose a été ajouté."""
        tool = self.tool(tool_id)
        changed = False
        if not tool.presets:
            tool.add_preset(CuttingPreset(preset_name, spindle_rpm=12000, feed_mm_min=600))
            changed = True
        if ensure_cautious_roughing(tool):
            changed = True
        if not self.assemblies_for_tool(tool_id):
            number = max([x.output.tool_number for x in self.assemblies.values()] + [0]) + 1
            for holder_id in [next(iter(self.holders), None), None]:
                asm = ToolAssembly("T%d %s" % (number, tool.name), tool_id, holder_id, output={"tool_number": number})
                try:
                    self.add_assembly(asm)
                except ValueError:
                    continue
                changed = True
                break
        return changed

    def merge_new_from(self, other):
        """Ajoute les porte-outils, outils et assemblages de ``other`` absents d'ici (par identifiant), sans
        toucher à ceux déjà présents. Retourne le nombre d'assemblages ajoutés."""
        def same(tool):  # même outil sous un autre identifiant (autre bibliothèque de démarrage) : pas de doublon
            key = (tool.name, tool.tool_type, json.dumps(tool.geometry.to_dict(), sort_keys=True))
            return any((t.name, t.tool_type, json.dumps(t.geometry.to_dict(), sort_keys=True)) == key
                       for t in self.tools.values())

        for hid, holder in other.holders.items():
            if hid not in self.holders:
                self.holders[hid] = Holder.from_dict(copy.deepcopy(holder.to_dict()))
        new_tools = set()
        for tid, tool in other.tools.items():
            if tid not in self.tools and not same(tool):
                self.tools[tid] = ToolDefinition.from_dict(copy.deepcopy(tool.to_dict()))
                new_tools.add(tid)
        added = 0
        for aid, asm in other.assemblies.items():
            if aid not in self.assemblies and (asm.tool_id in new_tools or
                                               (asm.tool_id in self.tools and not any(
                                                   a.tool_id == asm.tool_id for a in self.assemblies.values()))):
                self.assemblies[aid] = ToolAssembly.from_dict(copy.deepcopy(asm.to_dict()))
                added += 1
        return added

    # -- sérialisation -------------------------------------------------------

    def to_dict(self):
        return {
            "format": FORMAT,
            "data_version": DATA_VERSION,
            "id": self.id,
            "name": self.name,
            "revision": self.revision,
            "updated": self.updated,
            "tools": [t.to_dict() for t in sorted(self.tools.values(), key=lambda t: t.name.lower())],
            "holders": [h.to_dict() for h in sorted(self.holders.values(), key=lambda h: h.name.lower())],
            "assemblies": [
                a.to_dict() for a in sorted(self.assemblies.values(), key=lambda a: a.output.tool_number)
            ],
        }

    @classmethod
    def from_dict(cls, data):
        data = migrate(data)
        if data.get("format") != FORMAT:
            raise UserError("unexpected library format: {format}", format=repr(data.get("format")))
        lib = cls(data.get("name", "Library"), data.get("id"))
        lib.revision = int(data.get("revision", 0))
        lib.updated = data.get("updated")
        for d in data.get("tools", []):
            lib.add_tool(ToolDefinition.from_dict(d))
        for tool in lib.tools.values():  # bibliothèque existante : T11 reçoit son préréglage d'ébauche prudent [M2]
            ensure_cautious_roughing(tool)
        for d in data.get("holders", []):
            lib.add_holder(Holder.from_dict(d))
        for d in data.get("assemblies", []):
            lib.add_assembly(ToolAssembly.from_dict(d))
        return lib

    def snapshot(self):
        """Copie profonde sérialisable, figée pour un projet."""
        return copy.deepcopy(self.to_dict())

    def save(self, path=None):
        path = path or self.path
        if not path:
            raise ValueError("chemin de sauvegarde manquant")
        self.revision += 1
        self.updated = datetime.datetime.now().replace(microsecond=0).isoformat()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(self.to_dict(), fp, indent=2, ensure_ascii=False, sort_keys=False)
        os.replace(tmp, path)
        self.path = path
        return path

    @classmethod
    def load(cls, path):
        with open(path, "r", encoding="utf-8-sig") as fp:
            data = json.load(fp)
        lib = cls.from_dict(data)
        lib.path = path
        return lib

    # -- statistiques --------------------------------------------------------

    def summary(self):
        by_type = {}
        for t in self.tools.values():
            by_type[t.tool_type] = by_type.get(t.tool_type, 0) + 1
        return {
            "tools": len(self.tools),
            "holders": len(self.holders),
            "assemblies": len(self.assemblies),
            "by_type": by_type,
        }


def _diameter_match(text, tool):
    """Permet de chercher « 6 » ou « 6mm » et de trouver les outils de 6 mm."""
    t = text.replace("mm", "").replace(",", ".").strip()
    try:
        value = float(t)
    except ValueError:
        return False
    return abs(tool.geometry.diameter - value) < 1e-6


#: Préréglage d'ébauche prudent des fraises coniques à pointe très fine (T11 : pointe Ø1, R0,5, 5,4°) [lot M2].
#: Nom et description sont des clés du catalogue français ; la valeur est « à vérifier sur la machine ».
CAUTIOUS_ROUGHING_NAME = "Cautious roughing (to check on the machine)"
CAUTIOUS_ROUGHING_DESCRIPTION = ("Cautious roughing for a very small tapered tip, derived from the finishing preset: "
                                 "feed 40 %, plunge about a quarter of the feed, step down 0.3 mm, step over 0.2 mm. "
                                 "Not measured on the machine: to check on the machine before real cutting.")
#: usage des stratégies d'ébauche (3 axes et 4 axes) : seules elles reçoivent ce préréglage d'office
ROUGHING_KINDS = ("stockrough", "adaptive", "rough3d", "rotary4_rough")
#: pointe de la boule (Ø mm) jusqu'à laquelle la fraise conique est « à pointe très fine » (T11 : 1 mm ; la
#: conique Ø6 de la bibliothèque n'est pas concernée)
FINE_TIP_MAX_DIAMETER = 1.5
_CAUTIOUS_NS = uuid.UUID("6f0f3a52-5d7c-4a3e-9d44-0c11f2a0b7e1")


def is_fine_tapered_ball(tool):
    """Fraise conique à bout sphérique dont la pointe est très fine (T11)."""
    return tool.tool_type == "taperedball" and 0.0 < tool.geometry.diameter <= FINE_TIP_MAX_DIAMETER


def cautious_preset_id(tool_id):
    """Identifiant STABLE du préréglage d'ébauche prudent d'un outil (le même à chaque lecture de la
    bibliothèque, donc jamais de doublon ni d'identifiant qui change)."""
    return str(uuid.uuid5(_CAUTIOUS_NS, tool_id))


def is_cautious_preset(tool, preset):
    return preset is not None and preset.id == cautious_preset_id(tool.id)


def cautious_roughing_preset(tool, base):
    """Préréglage d'ébauche prudent dérivé du préréglage de finition ``base`` (None : valeurs de T11) : même
    broche et même matière, avance de coupe à 40 %, plongée au quart de l'avance, passe de 0,3 mm, largeur de
    0,2 mm (20 % de la pointe de 1 mm : la queue et la boule ne sont jamais chargées à pleine largeur)."""
    from .model import CuttingPreset

    rpm = (base.spindle_rpm if base is not None and base.spindle_rpm else None) or 5000.0
    feed = (base.feed_mm_min if base is not None and base.feed_mm_min else None) or 1000.0
    return CuttingPreset(CAUTIOUS_ROUGHING_NAME, id=cautious_preset_id(tool.id), usage="roughing",
                         material=base.material if base is not None else "",
                         description=CAUTIOUS_ROUGHING_DESCRIPTION, spindle_rpm=rpm,
                         feed_mm_min=round(0.4 * feed, 2), plunge_feed_mm_min=round(0.1 * feed, 2),
                         axial_engagement_mm=0.3, radial_engagement_mm=0.2,
                         coolant=base.coolant if base is not None else "none")


def ensure_cautious_roughing(tool):
    """Ajoute à une fraise conique à pointe fine, qui a déjà un préréglage mais aucun d'ébauche, le préréglage
    prudent (après les siens : l'ordre et les identifiants existants ne changent pas). True si ajouté."""
    if not is_fine_tapered_ball(tool) or not tool.presets:
        return False
    if any(p.usage in ("roughing", "adaptive") for p in tool.presets):
        return False
    base = next((p for p in tool.presets if p.usage == "finishing"), tool.presets[0])
    tool.add_preset(cautious_roughing_preset(tool, base))
    return True


def migrate(data):
    """Migre un dictionnaire de bibliothèque vers DATA_VERSION (sans effet aujourd'hui)."""
    version = int(data.get("data_version", 0))
    if version > DATA_VERSION:
        raise UserError("library written by a newer version (data_version {version} > {supported})",
                        version=version, supported=DATA_VERSION)
    if version < 1:
        data = dict(data)
        data["data_version"] = 1
    return data


def load_or_recover(path):
    """Bibliothèque de ``path`` ; illisible (fichier abîmé, version plus récente, outil invalide) : le fichier est
    renommé ``<nom>.unreadable-<date>`` sans être modifié, une bibliothèque de démarrage est enregistrée à sa place
    et un avertissement (anglais, ``Msg``) le dit. Retourne ``(bibliothèque, avertissement ou None)`` ; sans cela
    chaque commande qui lit la bibliothèque échouait sans message."""
    from ..i18n import Msg

    try:
        return ToolLibrary.load(path), None
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError) as exc:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = "%s.unreadable-%s" % (path, stamp)
        n = 1
        while os.path.exists(backup):
            n += 1
            backup = "%s.unreadable-%s-%d" % (path, stamp, n)
        os.replace(path, backup)
        lib = starter_library()
        lib.save(path)
        return lib, Msg("The tool library {file} could not be read ({error}): it was kept as {backup} and the starter library is used.",
                        file=os.path.basename(path), error=str(exc)[:200], backup=os.path.basename(backup))


def default_library_path():
    """Emplacement par défaut de la bibliothèque utilisateur."""
    import FreeCAD

    base = os.path.join(FreeCAD.getUserAppDataDir(), "CAM2027")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "library" + EXTENSION)


def starter_library():
    """Bibliothèque de démarrage : quelques outils courants, un porte-outil ER20.

    Les conditions de coupe sont des points de départ prudents pour une petite
    fraiseuse de bureau ; elles ne constituent pas une recommandation.
    """
    lib = ToolLibrary("CAM2027 starter")
    er20 = lib.add_holder(
        Holder(
            "ER20 collet chuck (generic)",
            [{"lower_diameter": 28.0, "upper_diameter": 28.0, "length": 20.0},
             {"lower_diameter": 28.0, "upper_diameter": 34.0, "length": 15.0}],
            description="Generic ER20 nut + body; replace with the real G-Penny spindle nose dimensions.",
        )
    )
    specs = [
        ("6 mm flat end mill 2F", "endmill", dict(diameter=6, shank_diameter=6, overall_length=50, flute_length=18), 2,
         [("Wood roughing", "roughing", "wood", 18000, 1800, 3.0, 2.4),
          ("Aluminium finishing", "finishing", "aluminium", 16000, 600, 1.0, 0.6)]),
        ("3 mm flat end mill 2F", "endmill", dict(diameter=3, shank_diameter=3.175, overall_length=38, flute_length=12), 2,
         [("Plastic general", "general", "plastic", 18000, 900, 1.5, 1.2)]),
        ("6 mm ball end mill 2F", "ballend", dict(diameter=6, shank_diameter=6, overall_length=50, flute_length=15), 2,
         [("Wood finishing", "finishing", "wood", 18000, 1500, 1.0, 0.5)]),
        ("6 mm compression 2F", "endmill", dict(diameter=6, shank_diameter=6, overall_length=55, flute_length=22, flute_style="compression"), 2,
         [("Plywood through-cut", "slotting", "wood", 18000, 2400, 6.0, 6.0)]),
        ("60° V-bit", "vbit", dict(diameter=12.7, shank_diameter=6.35, overall_length=50, flute_length=11, tip_included_angle_deg=60, tip_diameter=0.1), 2,
         [("Wood V-carve", "engraving", "wood", 18000, 1200, 3.0, 1.0)]),
        ("90° V-bit", "vbit", dict(diameter=12.7, shank_diameter=6.35, overall_length=50, flute_length=6.35, tip_included_angle_deg=90, tip_diameter=0.1), 2,
         [("Wood V-carve", "engraving", "wood", 18000, 1200, 3.0, 1.0)]),
        ("3 mm drill", "drill", dict(diameter=3, shank_diameter=3, overall_length=60, flute_length=30, tip_included_angle_deg=118), 2,
         [("Wood drilling", "drilling", "wood", 12000, 300, 3.0, 3.0)]),
        ("4 mm thread mill (M5-M8, pitch 0.5-1.25)", "threadmill",
         dict(diameter=4, shank_diameter=6, overall_length=60, flute_length=10, shoulder_length=22,
              pitch=1.25, pitch_min=0.5, thread_teeth=6), 3,
         [("Aluminium threading", "general", "aluminium", 12000, 400, 1.25, 0.3)]),
    ]
    number = 1
    for name, ttype, geom, flutes, presets in specs:
        tool = lib.add_tool(ToolDefinition(name, ttype, geom, flute_count=flutes))
        for pname, usage, material, rpm, feed, ap, ae in presets:
            tool.add_preset(
                CuttingPreset(pname, usage=usage, material=material, spindle_rpm=rpm, feed_mm_min=feed,
                              plunge_feed_mm_min=feed / 3.0, axial_engagement_mm=ap, radial_engagement_mm=ae)
            )
        lib.add_assembly(
            ToolAssembly("T%d %s" % (number, name), tool.id, er20.id,
                         stickout=geom["overall_length"] * 0.7,
                         output={"tool_number": number, "manual_tool_change": True})
        )
        number += 1
    return lib


def merge_starter_tools(lib):
    """Ajoute à ``lib`` les outils de démarrage absents (comparés par nom) avec leurs assemblages.

    Les numéros d'outil des assemblages ajoutés suivent le plus grand numéro déjà
    utilisé ; le porte-outil de démarrage est ajouté s'il manque (par nom).
    Retourne la liste des noms d'outils ajoutés. Ne sauvegarde pas.
    """
    starter = starter_library()
    existing_names = {t.name for t in lib.tools.values()}
    holders_by_name = {h.name: h for h in lib.holders.values()}
    next_number = max([a.output.tool_number for a in lib.assemblies.values()] + [0]) + 1
    added = []
    for tool in sorted(starter.tools.values(), key=lambda t: t.name.lower()):
        if tool.name in existing_names:
            continue
        lib.add_tool(tool)
        for asm in starter.assemblies_for_tool(tool.id):
            holder = starter.holders.get(asm.holder_id) if asm.holder_id else None
            if holder is not None:
                if holder.name in holders_by_name:
                    asm.holder_id = holders_by_name[holder.name].id
                elif holder.id not in lib.holders:
                    lib.add_holder(holder)
                    holders_by_name[holder.name] = holder
            asm.output.tool_number = next_number
            asm.name = "T%d %s" % (next_number, tool.name)
            next_number += 1
            lib.add_assembly(asm)
        added.append(tool.name)
    return added


__all__ = ["ToolLibrary", "starter_library", "merge_starter_tools", "default_library_path", "migrate", "TOOL_TYPES",
           "EXTENSION", "load_or_recover"]
