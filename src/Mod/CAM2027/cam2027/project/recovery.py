# SPDX-License-Identifier: LGPL-2.1-or-later
"""Copie de secours du projet avant un long calcul (retour de l'utilisateur, point 9 de la nuit 6).

Le projet de la carpe koï (import, ébauche 4 axes) n'avait jamais été enregistré : Fraiz figé par un calcul, il a
fallu le tuer, tout était perdu (la récupération automatique de FreeCAD, minutée dans la boucle d'événements, n'avait
rien gardé). Avant chaque calcul lancé de l'interface, une copie est écrite (``Document.saveCopy`` : le document, son
nom de fichier et son état « modifié » ne changent pas) :

- projet enregistré : ``<projet>.recovery.FCStd`` à côté de lui (jamais le projet lui-même) ;
- jamais enregistré : ``<dossier utilisateur de FreeCAD>/Fraiz-recovery/<nom du document>.FCStd``.

Jamais de gros enregistrement d'un bloc dans le fil de l'interface : rien n'est écrit si le projet contient plus de
``MAX_SURFACE_FACES`` faces **enregistrées** de surfaces importées d'un maillage (leur BREP : 648 Mo pour la carpe,
24 s de gel ; depuis F8, une grosse surface n'enregistre que ses triangles et ne compte plus).
Chaque copie remplace la copie précédente du même projet (et seulement elle). Rien n'est écrit si le projet est
enregistré et inchangé depuis (le fichier est déjà la copie), ni si la dernière copie a moins de ``MIN_INTERVAL_S``.
"""

import os
import re
import time

import FreeCAD

from ..i18n import tr

SUFFIX = ".recovery.FCStd"
FOLDER = "Fraiz-recovery"
#: dernière copie écrite : chemin et durée (cité par les messages d'erreur du calcul)
LAST = {}
#: au plus une copie par projet dans cet intervalle (s) : la copie de la carpe fige Fraiz ~25 s (C++ d'un bloc),
#: pas avant chaque calcul d'une série de réglages ; au pire 10 min de modifications perdues
MIN_INTERVAL_S = 600.0
_DONE = {}  # nom du document -> (chemin, instant de la copie)
#: au-delà de ce nombre de faces de surfaces importées d'un maillage, pas de copie : leur BREP (648 Mo pour la
#: carpe koï, 1,15 M faces) ferait de la copie, d'un seul appel C++ dans le fil de l'interface, un gel de 24 s et
#: plus (356 Mo de projet chez l'utilisateur, point F8). Le maillage seul s'écrit en une seconde : les surfaces
#: allégées par F8 (faces non enregistrées) ne comptent pas (``surface_faces``).
MAX_SURFACE_FACES = 200000


def _warn(text):
    """Avertissement de la console (notification dans l'interface), déjà traduit (C012 : il s'affichait en anglais)."""
    FreeCAD.Console.PrintWarning(text + "\n")


def path_for(doc):
    """Chemin de la copie de secours de ``doc``."""
    if doc.FileName:
        base = doc.FileName[:-6] if doc.FileName.lower().endswith(".fcstd") else doc.FileName
        return base + SUFFIX
    folder = os.path.join(FreeCAD.getUserAppDataDir(), FOLDER)
    name = re.sub(r"[^\w.-]+", "_", doc.Label or doc.Name).strip("._") or doc.Name
    return os.path.join(folder, name + ".FCStd")


def _modified(doc):
    try:
        import FreeCADGui

        gui = FreeCADGui.getDocument(doc.Name)
        return bool(gui.Modified)
    except Exception:
        return True


class _FastSave(object):
    """Pendant la copie : formes en BREP binaire et compression rapide, comme la récupération automatique de FreeCAD
    (``AutoSaver``) ; préférences de l'utilisateur rétablies ensuite. Carpe koï (1,15 M triangles) : 152 s en BREP
    texte compressé niveau 7 (Fraiz figé), voir le bilan F1."""

    PARAMS = "User parameter:BaseApp/Preferences/Document"

    def __enter__(self):
        g = self.grp = FreeCAD.ParamGet(self.PARAMS)
        self.binary = g.GetBool("SaveBinaryBrep", True) if g.GetBool("SaveBinaryBrep", False) == \
            g.GetBool("SaveBinaryBrep", True) else None  # None : jamais réglé
        self.level = g.GetInt("CompressionLevel", 7) if g.GetInt("CompressionLevel", 7) == \
            g.GetInt("CompressionLevel", 3) else None
        g.SetBool("SaveBinaryBrep", True)
        g.SetInt("CompressionLevel", 1)
        return self

    def __exit__(self, *_exc):
        g = self.grp
        if self.binary is None:
            g.RemBool("SaveBinaryBrep")
        else:
            g.SetBool("SaveBinaryBrep", self.binary)
        if self.level is None:
            g.RemInt("CompressionLevel")
        else:
            g.SetInt("CompressionLevel", self.level)
        return False


#: [P1] clé de ``Document.Meta`` : formes vides non écrites au dernier enregistrement (« Objet.Propriété, ... »)
_EMPTY_META = "FraizEmptyShapes"


def _skip_empty_shapes(doc):
    """[P1] Formes vides (forme interne d'esquisse, forme supprimée d'une révolution...) non écrites : FreeCAD 1.1.4
    les écrit en fichier de 0 octet que la lecture du BREP binaire refuse à chaque réouverture (« Reading failed from
    embedded file », Astra C123). Rien n'est perdu : la forme était vide et le reste à la réouverture.

    FreeCAD enregistre l'état ``Transient`` : la liste des propriétés marquées ici est gardée dans ``doc.Meta`` ;
    rouvertes puis remplies, elles sont de nouveau écrites. Les formes ``Transient`` de Fraiz (surfaces légères F8,
    clones, copies tournées) ne sont jamais touchées. Rend les propriétés à rétablir après l'enregistrement."""
    try:
        meta = dict(doc.Meta)
    except Exception:  # noqa: BLE001
        return []
    before = set(p for p in meta.get(_EMPTY_META, "").split(",") if p)
    skipped = []
    for obj in doc.Objects:
        try:
            for name in obj.PropertiesList:
                if obj.getTypeIdOfProperty(name) != "Part::PropertyPartShape":
                    continue
                key = "%s.%s" % (obj.Name, name)
                transient = "Transient" in obj.getPropertyStatus(name)
                if transient and key not in before:
                    continue  # forme Transient voulue par Fraiz ou FreeCAD
                if getattr(obj, name).isNull():
                    if not transient:
                        obj.setPropertyStatus(name, "Transient")
                    skipped.append(key)
                elif transient:  # marquée vide au dernier enregistrement, remplie depuis : écrite
                    obj.setPropertyStatus(name, "-Transient")
        except Exception:  # noqa: BLE001 - jamais d'échec de l'enregistrement pour ce nettoyage
            continue
    if skipped or before:
        meta[_EMPTY_META] = ",".join(skipped)
        try:
            doc.Meta = meta
        except Exception:  # noqa: BLE001
            pass
    return skipped


def _keep_shapes(doc, skipped):
    """[P1] Propriétés de ``_skip_empty_shapes`` rétablies après l'enregistrement."""
    for key in skipped:
        obj_name, name = key.split(".", 1)
        try:
            doc.getObject(obj_name).setPropertyStatus(name, "-Transient")
        except Exception:  # noqa: BLE001 - objet supprimé entre-temps
            pass


#: [Z2] clé de ``Document.Meta`` : opérations dont le parcours n'a pas été écrit (« Op1,Op2 »), reconstruit à la
#: réouverture (``restore_light_paths``)
_LIGHT_PATHS_META = "FraizLightPaths"
#: [Z2] opération « Custom » d'au moins tant de lignes de G-code : parcours non écrit (Astra C155 : 202 387 lignes,
#: 9,6 Mo de texte, 1,2 s des 3,8 s de l'enregistrement ; reconstruit en ~0,4 s à la réouverture)
LIGHT_PATH_MIN_LINES = 20000


def _custom_frame(obj):
    """[Z2] (tête, queue) du parcours d'une opération « Custom » de FreeCAD autour de son G-code : commentaire du
    nom (et de la remarque), « (Begin Custom) » / « (End Custom) » (``Path.Op.Base.execute``, ``Custom.opExecute``)."""
    head = ["(%s)" % obj.Label]
    if getattr(obj, "Comment", ""):
        head.append("(%s)" % obj.Comment)
    return head + ["(Begin Custom)"], ["(End Custom)"]


def _light_path_ok(obj):
    """[Z2] Vrai si le parcours de ``obj`` se déduit exactement de son G-code enregistré : opération « Custom » de
    Fraiz active, à jour (pas ``Touched`` : G-code inchangé depuis le calcul), en texte, sans hauteurs ajoutées
    (nombre de commandes = G-code + tête + queue)."""
    try:
        if obj.TypeId != "Path::FeaturePython" or getattr(obj, "Source", None) != "Text":
            return False
        if not getattr(obj, "Active", True) or "Touched" in obj.State or "Invalid" in obj.State:
            return False
        n = len(obj.Gcode)
        if n < LIGHT_PATH_MIN_LINES:
            return False
        head, tail = _custom_frame(obj)
        return obj.Path.Size == n + len(head) + len(tail)
    except Exception:  # noqa: BLE001 - dans le doute, écrit comme avant
        return False


def _skip_light_paths(doc):
    """[Z2] Parcours des grosses opérations « Custom » à jour non écrits (``Transient`` pendant l'enregistrement,
    noms gardés dans ``doc.Meta``). Rend les opérations à rétablir après l'enregistrement."""
    try:
        meta = dict(doc.Meta)
    except Exception:  # noqa: BLE001
        return []
    before = set(p for p in meta.get(_LIGHT_PATHS_META, "").split(",") if p)
    skipped = []
    for obj in doc.Objects:
        if "Path" not in obj.PropertiesList or not hasattr(obj, "Gcode"):
            continue
        try:
            if _light_path_ok(obj):
                obj.setPropertyStatus("Path", "Transient")
                skipped.append(obj.Name)
            elif obj.Name in before and "Transient" in obj.getPropertyStatus("Path"):
                obj.setPropertyStatus("Path", "-Transient")  # rouverte puis changée : écrite
        except Exception:  # noqa: BLE001 - jamais d'échec de l'enregistrement pour cet allègement
            continue
    if skipped or before:
        meta[_LIGHT_PATHS_META] = ",".join(skipped)
        try:
            doc.Meta = meta
        except Exception:  # noqa: BLE001
            pass
    return skipped


def _keep_paths(doc, skipped):
    """[Z2] Parcours de ``_skip_light_paths`` de nouveau écrits par les enregistrements suivants (rien à rétablir
    dans la session : le parcours n'a pas changé)."""
    for name in skipped:
        try:
            doc.getObject(name).setPropertyStatus("Path", "-Transient")
        except Exception:  # noqa: BLE001 - objet supprimé entre-temps
            pass


def restore_light_paths(doc):
    """[Z2] Projet rouvert : parcours non écrits reconstruits de leur G-code (C++, sans recalcul de l'opération),
    identiques à ceux enregistrés ; opération non marquée à recalculer, projet non marqué modifié."""
    try:
        names = [p for p in dict(doc.Meta).get(_LIGHT_PATHS_META, "").split(",") if p]
    except Exception:  # noqa: BLE001
        return
    if not names:
        return
    import Path

    gdoc = None
    if FreeCAD.GuiUp:
        import FreeCADGui

        gdoc = FreeCADGui.getDocument(doc.Name)
    modified = gdoc.Modified if gdoc is not None else None
    for name in names:
        obj = doc.getObject(name)
        try:
            if obj is None or obj.Path.Size or not obj.Gcode:
                continue
            head, tail = _custom_frame(obj)
            path = Path.Path()
            path.setFromGCode("\n".join(head + list(obj.Gcode) + tail))
            touched = "Touched" in obj.State
            if path.Size == len(obj.Gcode) + len(head) + len(tail):
                obj.Path = path
            else:  # ligne à plusieurs commandes : calcul de l'opération elle-même (lent, exact)
                obj.Proxy.execute(obj)
            if "Transient" in obj.getPropertyStatus("Path"):
                obj.setPropertyStatus("Path", "-Transient")
            if not touched:
                obj.purgeTouched()
        except Exception as exc:  # noqa: BLE001 - l'opération reste à recalculer (parcours vide)
            FreeCAD.Console.PrintWarning("Fraiz: toolpath of %s not rebuilt: %s\n" % (name, exc))
    if gdoc is not None and modified is not None:
        gdoc.Modified = modified


class _FastProjectSave(object):
    """[FZ4] Enregistrement d'un projet Fraiz (Enregistrer, Enregistrer sous, copie) : compression au niveau 1 si
    l'utilisateur n'a pas choisi de niveau, préférence rétablie (absente) ensuite. FreeCAD 1.1.4 compresse au niveau
    7 par défaut : projet 4 axes de la carpe koï (Astra C023), 5,6 s figées pour 33,7 Mo ; au niveau 1, 1,9 s pour
    31,5 Mo (triangles du maillage, aperçu du parcours et G-code se compressent mal plus fort).

    [G3] Formes en BREP binaire de la même façon (``SaveBinaryBrep``, si l'utilisateur n'a rien choisi) : l'aperçu
    du parcours de la carpe (110 578 segments, Astra C057) s'écrivait en 37,5 Mo de BREP texte, ~2,2 s des ~4 s ;
    en binaire 18 Mo, 1,2 s de moins. Dans l'interface : curseur d'attente et message dans la barre d'état."""

    def __init__(self):
        self.reset = set()  # documents dont la préférence est à remettre absente
        self.reset_binary = set()
        self.empty = {}  # document -> formes vides non écrites pendant l'enregistrement en cours
        self.paths = {}  # [Z2] document -> opérations dont le parcours n'est pas écrit pendant l'enregistrement
        self.busy = set()  # documents dont le curseur d'attente est posé

    def slotStartSaveDocument(self, doc, _filename):
        from . import docobjects

        g = FreeCAD.ParamGet(_FastSave.PARAMS)
        # jamais réglé, ou réglé par un enregistrement qui n'a pas fini (erreur d'écriture : pas de signal de fin)
        level = g.GetInt("CompressionLevel", 7) != g.GetInt("CompressionLevel", 3) or self.reset
        binary = g.GetBool("SaveBinaryBrep", False) != g.GetBool("SaveBinaryBrep", True) or self.reset_binary
        try:
            ours = docobjects.find_info(doc) is not None
        except Exception:  # noqa: BLE001 - document en cours de fermeture
            ours = False
        if not ours:
            return
        try:
            from . import rotary

            rotary.store_model_digests(doc)  # [L1] empreinte du relief reprise à la réouverture (C108)
        except Exception as exc:  # noqa: BLE001 - jamais d'échec de l'enregistrement pour une empreinte
            FreeCAD.Console.PrintWarning("Fraiz: relief fingerprint not saved: %s\n" % exc)
        if level:
            g.SetInt("CompressionLevel", 1)
            self.reset.add(doc.Name)
        if binary:
            g.SetBool("SaveBinaryBrep", True)
            self.reset_binary.add(doc.Name)
        _keep_shapes(doc, self.empty.pop(doc.Name, ()))  # enregistrement précédent interrompu (pas de signal de fin)
        if g.GetBool("SaveBinaryBrep", False):
            self.empty[doc.Name] = _skip_empty_shapes(doc)
        _keep_paths(doc, self.paths.pop(doc.Name, ()))
        self.paths[doc.Name] = _skip_light_paths(doc)  # [Z2] gros parcours déduits du G-code : non écrits (C155)
        if FreeCAD.GuiUp and not self.busy:
            try:
                from PySide import QtCore, QtWidgets
                import FreeCADGui

                QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
                self.busy.add(doc.Name)
                # enregistrement en échec (pas de signal de fin) : retiré au retour de la boucle d'événements
                QtCore.QTimer.singleShot(0, lambda name=doc.Name: self._idle(name))
                bar = FreeCADGui.getMainWindow().statusBar()
                bar.showMessage(tr("Saving the project..."))
                bar.repaint()  # peint tout de suite : l'écriture tient la boucle d'événements
            except Exception:  # noqa: BLE001 - jamais d'échec de l'enregistrement pour un indicateur
                pass

    def slotFinishSaveDocument(self, doc, filename):
        from . import docobjects

        if doc.Name in self.reset:
            self.reset.discard(doc.Name)
            FreeCAD.ParamGet(_FastSave.PARAMS).RemInt("CompressionLevel")
        if doc.Name in self.reset_binary:
            self.reset_binary.discard(doc.Name)
            FreeCAD.ParamGet(_FastSave.PARAMS).RemBool("SaveBinaryBrep")
        _keep_shapes(doc, self.empty.pop(doc.Name, ()))
        _keep_paths(doc, self.paths.pop(doc.Name, ()))
        self._idle(doc.Name)
        try:
            # [H1] projet enregistré sous son nom (pas une copie : copie de secours, Enregistrer une copie)
            saved = docobjects.find_info(doc) is not None and \
                os.path.normcase(os.path.abspath(filename)) == os.path.normcase(os.path.abspath(doc.FileName))
        except Exception:  # noqa: BLE001 - document en cours de fermeture
            saved = False
        if saved:
            _notify_saved(doc, filename)

    def _idle(self, name):
        """Curseur d'attente et message de l'enregistrement de ``name`` retirés (une fois)."""
        if name in self.busy:
            self.busy.discard(name)
            try:
                from PySide import QtWidgets
                import FreeCADGui

                QtWidgets.QApplication.restoreOverrideCursor()
                FreeCADGui.getMainWindow().statusBar().clearMessage()
            except Exception:  # noqa: BLE001
                pass


def saved_message(filename):
    return tr("Project saved: {file}", file=os.path.basename(filename))


def _notify_saved(doc, filename):
    """[H1] Retour immédiat d'un enregistrement dans l'interface (Astra C091 : titre et indicateur « non enregistré »
    jusqu'au retour de la commande, ~1 s après l'écriture sur la carpe 4 axes, et aucune confirmation) : document
    marqué enregistré (FreeCAD le refait juste après), titre et indicateur du projet mis à jour et peints, message
    « Projet enregistré » 5 s dans la barre d'état."""
    if not FreeCAD.GuiUp:
        return
    try:
        import FreeCADGui

        gdoc = FreeCADGui.getDocument(doc.Name)
        gdoc.Modified = False
        mw = FreeCADGui.getMainWindow()
        active = FreeCADGui.ActiveDocument
        if active is not None and active.Document is doc:
            mw.setWindowModified(False)
            from ..gui import shell

            sh = shell.shell()
            if sh is not None:
                sh.refresh_project_label()
                sh.project_label.repaint()
        bar = mw.statusBar()
        bar.showMessage(saved_message(filename), 5000)
        bar.repaint()
    except Exception:  # noqa: BLE001 - jamais d'échec de l'enregistrement pour un indicateur
        pass


_fast_save = None


def install_fast_save():
    """Observateur ``_FastProjectSave`` (une fois) : posé par l'interface de Fraiz et par ``Project.save``."""
    global _fast_save
    if _fast_save is None:
        _fast_save = _FastProjectSave()
        FreeCAD.addDocumentObserver(_fast_save)
    return _fast_save


#: [FZ9] pause de la récupération automatique de FreeCAD pendant un calcul : filtre posé et objet filtré
_PAUSE = {"filter": None, "target": None}


def _autosaver():
    """L'objet Qt ``Gui::AutoSaver`` de FreeCAD (enfant de l'application Qt), ou None (pas d'interface)."""
    import sys

    if "PySide" not in sys.modules:  # pas d'interface ; pas d'import de Qt (~1 s) au début d'un calcul
        return None
    from PySide import QtCore

    app = QtCore.QCoreApplication.instance()
    if app is None:
        return None
    for obj in app.children():
        if obj.metaObject().className() == "Gui::AutoSaver":
            return obj
    return None


def _blocker():
    from PySide import QtCore

    class _TimerBlocker(QtCore.QObject):
        """Avale les tops d'horloge de l'``AutoSaver`` (ses enregistrements), rien d'autre."""

        blocked = 0

        def eventFilter(self, _obj, event):
            if event.type() == QtCore.QEvent.Timer:
                self.blocked += 1
                return True
            return False

    return _TimerBlocker()


def suspend_autosave():
    """[FZ9] Pendant un calcul lancé de l'interface (``GuiTicker``), la récupération automatique de FreeCAD (toutes
    les 15 min, enregistrement du document entier d'un bloc dans le fil de l'interface, appelé depuis le rendu de
    main du calcul) n'enregistre rien : figurine 4 axes, 3,5 s puis jusqu'à 22 s de gel toutes les 15 min (Astra
    C045). La copie de secours écrite avant le calcul (F1) couvre ce temps. Les préférences de l'utilisateur ne
    sont pas touchées (récupération désactivée : rien à suspendre) ; l'horloge de FreeCAD continue, ses tops sont
    seulement ignorés jusqu'à ``resume_autosave``. Vrai si suspendue."""
    if _PAUSE["filter"] is not None:
        return True
    try:
        target = _autosaver()
        if target is None:
            return False
        blocker = _blocker()
        target.installEventFilter(blocker)
    except Exception:  # noqa: BLE001 - pas de PySide, pas d'interface : rien à suspendre
        return False
    _PAUSE.update(filter=blocker, target=target)
    return True


def resume_autosave():
    """Fin de ``suspend_autosave`` : retourne le nombre d'enregistrements automatiques évités."""
    blocker, target = _PAUSE["filter"], _PAUSE["target"]
    _PAUSE.update(filter=None, target=None)
    if blocker is None:
        return 0
    try:
        target.removeEventFilter(blocker)
    except Exception:  # noqa: BLE001 - application Qt en cours de fermeture
        pass
    if blocker.blocked:
        FreeCAD.Console.PrintLog("Fraiz: %d auto-recovery save(s) skipped during the computation\n" % blocker.blocked)
    return blocker.blocked


def surface_faces(doc):
    """Faces **enregistrées** des surfaces importées d'un maillage (``importers.is_mesh_surface``) du document : ce
    qui rend sa copie lente (comptées par leur maillage source, sans parcourir les formes). Une surface allégée
    (F8, ``importers.is_light_surface`` : faces non enregistrées, seulement ses triangles) ne compte pas : copie de
    la carpe koï (1,15 M faces) mesurée à 1,0-1,1 s, 33 Mo (FZ2, console, 3 essais)."""
    from .importers import is_light_surface, is_mesh_surface

    total = 0
    for obj in doc.Objects:
        if not is_mesh_surface(obj) or is_light_surface(obj):
            continue
        src = doc.getObject(obj.Name[:-len("_surface")]) if obj.Name.endswith("_surface") else None
        if src is not None and hasattr(src, "Mesh"):
            total += src.Mesh.CountFacets
        else:
            total += obj.Shape.countElement("Face")
    return total


def save_before_computation(doc):
    """Écrit la copie de secours de ``doc`` (voir le module) ; retourne son chemin, ou None (inchangé, échec)."""
    if doc is None:
        return None
    if doc.FileName and not _modified(doc):
        LAST.pop("path", None)
        return None
    faces = surface_faces(doc)
    if faces > MAX_SURFACE_FACES:  # jamais de gros enregistrement d'un bloc dans le fil de l'interface
        LAST.clear()
        LAST.update(skipped=faces)
        _warn(tr("Fraiz: no recovery copy before the computation: {n} faces of imported surfaces would freeze Fraiz while writing it; save the project yourself", n=faces))
        return None
    path = path_for(doc)
    t0 = time.time()
    done = _DONE.get(doc.Name)
    if done and done[0] == path and t0 - done[1] < MIN_INTERVAL_S and os.path.isfile(path):
        LAST.update(path=path, seconds=0.0)
        return path
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        part = path[:-len(".FCStd")] + ".part.FCStd"  # saveCopy ajoute « .FCStd » à tout autre nom
        if os.path.exists(part):
            os.remove(part)  # reste d'une copie interrompue (sinon FreeCAD en ferait une sauvegarde .FCBak)
        with _FastSave():
            doc.saveCopy(part)
        os.replace(part, path)  # la copie précédente n'est remplacée qu'une fois la nouvelle entière
    except Exception as exc:
        _warn(tr("Fraiz: recovery copy not written ({why})", why=exc))
        LAST.pop("path", None)
        return None
    LAST.update(path=path, seconds=time.time() - t0)
    _DONE[doc.Name] = (path, t0)
    FreeCAD.Console.PrintMessage("Fraiz: recovery copy of the project before the computation: %s (%.1f s)\n"
                                 % (path, LAST["seconds"]))
    return path
