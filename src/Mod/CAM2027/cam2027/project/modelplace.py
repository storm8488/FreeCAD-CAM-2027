# SPDX-License-Identifier: LGPL-2.1-or-later
"""[B] Placement d'un modèle 3D importé **dans** le brut existant (ordre de travail « brut d'abord »).

Deux pages dans l'interface (``gui/importpage.py``) : « Transformer » (orientation initiale, rotation autour de Z,
taille, centrage) et « Position » (profondeur sous le dessus du brut, rejet de ce qui est sous le plan zéro).
Ce module fait le calcul, sans interface : une matrice ``M`` appliquée aux coordonnées du fichier.

    M = T · S · Rz · Ro

- ``Ro`` : orientation initiale, la face du modèle qui regarde vers +Z (« top » = telle quelle) ;
- ``Rz`` : rotation autour de Z (multiples de 90°) ; les deux rotations tournent autour de l'origine du fichier ;
- ``S`` : échelle sur X / Y / Z (finaux), autour de l'origine ;
- ``T`` : translation. Le **plan zéro** du modèle est son plan Z = 0 après rotation et échelle, ramené dans la
  hauteur du modèle (un modèle tout au-dessus de son Z = 0 a son plan zéro sur sa face du dessous). Il est posé à
  ``profondeur`` sous le dessus du brut ; en XY le modèle est centré sur le brut, ou garde ses coordonnées.

Les rotations sont des quarts de tour : la boîte englobante tournée est exacte (coins de la boîte d'origine).
"""

import FreeCAD

from ..i18n import UserError

V = FreeCAD.Vector

#: orientation initiale -> (axe, angle) de la rotation qui amène cette face du modèle vers +Z
ORIENTATIONS = {
    "top": (V(0, 0, 1), 0.0),      # telle quelle : le dessus du fichier reste en haut
    "bottom": (V(1, 0, 0), 180.0),  # retourné
    "front": (V(1, 0, 0), -90.0),   # la face avant (-Y) vers le haut
    "back": (V(1, 0, 0), 90.0),     # la face arrière (+Y) vers le haut
    "left": (V(0, 1, 0), 90.0),     # la face gauche (-X) vers le haut
    "right": (V(0, 1, 0), -90.0),   # la face droite (+X) vers le haut
}
ORIENTATION_ORDER = ("top", "bottom", "front", "back", "left", "right")
ROTATIONS_Z = (-180, -90, 0, 90, 180)
INCH = 25.4
#: plus petite taille acceptée pour un côté du modèle (mm) ; un côté nul (dessin plat) garde l'échelle 1
MIN_SIZE = 1e-3


def rotation(orientation="top", rotate_z=0.0):
    """Rotation ``Rz · Ro`` (FreeCAD.Rotation)."""
    if orientation not in ORIENTATIONS:
        raise UserError("unknown orientation: {name}", name=repr(orientation))
    axis, angle = ORIENTATIONS[orientation]
    return FreeCAD.Rotation(V(0, 0, 1), float(rotate_z)).multiply(FreeCAD.Rotation(axis, angle))


def _clean(value):
    """Coefficients d'un quart de tour : -0.0 et 1e-16 ramenés à des entiers exacts."""
    r = round(value)
    return float(r) if abs(value - r) < 1e-9 else value


def rotation_matrix(orientation="top", rotate_z=0.0):
    m = rotation(orientation, rotate_z).toMatrix()
    vals = [_clean(v) for v in m.A]
    out = FreeCAD.Matrix(*vals)
    return out


def transform_box(box, matrix):
    """Boîte englobante de ``box`` (FreeCAD.BoundBox) transformée par ``matrix`` : les 8 coins, exacte pour
    les quarts de tour et les échelles sur les axes."""
    out = FreeCAD.BoundBox()
    for x in (box.XMin, box.XMax):
        for y in (box.YMin, box.YMax):
            for z in (box.ZMin, box.ZMax):
                out.add(matrix.multiply(V(x, y, z)))
    return out


def oriented_box(box, orientation="top", rotate_z=0.0):
    """Boîte du modèle après l'orientation et la rotation (avant l'échelle)."""
    return transform_box(box, rotation_matrix(orientation, rotate_z))


def scale_for_size(oriented, size):
    """Facteurs d'échelle (sx, sy, sz) pour que la boîte orientée prenne la taille ``size`` (x, y, z) ; un côté
    nul garde 1."""
    out = []
    for cur, want in zip((oriented.XLength, oriented.YLength, oriented.ZLength), size):
        if cur <= MIN_SIZE:
            out.append(1.0)
            continue
        if want is None or float(want) < MIN_SIZE:
            raise UserError("the model size must be greater than zero")
        out.append(float(want) / cur)
    return tuple(out)


def proportional_size(oriented, axis, value):
    """Taille (x, y, z) proportionnelle quand l'axe ``axis`` (0, 1, 2) prend ``value`` (« garder les
    proportions »)."""
    lengths = (oriented.XLength, oriented.YLength, oriented.ZLength)
    if lengths[axis] <= MIN_SIZE:
        return lengths
    f = float(value) / lengths[axis]
    return tuple(length * f for length in lengths)


def zero_plane(box):
    """Plan zéro (Z) d'une boîte en coordonnées du modèle : Z = 0 ramené dans [ZMin, ZMax]."""
    return min(max(0.0, box.ZMin), box.ZMax)


def default_depth(box):
    """Profondeur par défaut : le dessus du modèle affleure le dessus du brut."""
    return box.ZMax - zero_plane(box)


def placement_matrix(box, spec, stock):
    """Matrice ``M`` (fichier -> projet) et informations du placement.

    ``box`` : boîte du modèle dans le fichier ; ``stock`` : dict de ``stock_bounds`` (xmin… zmax) ;
    ``spec`` : ``orientation``, ``rotate_z``, ``scale`` (sx, sy, sz) ou ``size`` (x, y, z), ``center`` (XY sur le
    centre du brut), ``depth`` (plan zéro sous le dessus du brut ; None = dessus affleurant).
    Retourne ``(M, info)`` ; ``info`` : ``box`` (boîte finale), ``zero_z`` (Z du plan zéro dans le projet),
    ``scale``, ``depth``."""
    rot = rotation_matrix(spec.get("orientation", "top"), spec.get("rotate_z", 0.0))
    oriented = transform_box(box, rot)
    if spec.get("size") is not None:
        scale = scale_for_size(oriented, spec["size"])
    else:
        scale = tuple(float(s) for s in spec.get("scale", (1.0, 1.0, 1.0)))
    if min(scale) <= 0:
        raise UserError("the model size must be greater than zero")
    smat = FreeCAD.Matrix()
    smat.scale(*scale)
    sr = smat.multiply(rot)
    scaled = transform_box(box, sr)
    zero = zero_plane(scaled)
    depth = spec.get("depth")
    if depth is None:
        depth = default_depth(scaled)
    depth = float(depth)
    dz = stock["zmax"] - depth - zero
    if spec.get("center", True):
        dx = (stock["xmin"] + stock["xmax"]) / 2.0 - (scaled.XMin + scaled.XMax) / 2.0
        dy = (stock["ymin"] + stock["ymax"]) / 2.0 - (scaled.YMin + scaled.YMax) / 2.0
    else:
        dx = dy = 0.0
    tmat = FreeCAD.Matrix()
    tmat.move(V(dx, dy, dz))
    m = tmat.multiply(sr)
    final = transform_box(box, m)
    return m, {"box": final, "zero_z": stock["zmax"] - depth, "scale": scale, "depth": depth}


def is_uniform(scale, tol=1e-9):
    return max(scale) - min(scale) <= tol * max(1.0, max(scale))


def overflow(box, stock, tol=1e-6):
    """Ce qui dépasse du brut, par côté (mm, 0 si rien) : ``{"x-": …, "x+": …, "y-", "y+", "z-", "z+"}``."""
    out = {
        "x-": stock["xmin"] - box.XMin, "x+": box.XMax - stock["xmax"],
        "y-": stock["ymin"] - box.YMin, "y+": box.YMax - stock["ymax"],
        "z-": stock["zmin"] - box.ZMin, "z+": box.ZMax - stock["zmax"],
    }
    return {k: (v if v > tol else 0.0) for k, v in out.items()}


#: côté du brut -> (axe, signe) : le plan de coupe de ce côté et la normale qui garde l'extérieur
_SIDES = {"x-": (0, -1), "x+": (0, 1), "y-": (1, -1), "y+": (1, 1), "z-": (2, -1), "z+": (2, 1)}


def _axis(i, sign=1.0):
    return V(*[float(sign) if j == i else 0.0 for j in range(3)])


def overflow_mesh(mesh, stock):
    """Parties d'un maillage (déjà placé) hors du brut : un maillage par côté dépassé, fusionnés.
    ``trimByPlane(base, n)`` enlève le côté de ``n`` : la normale pointe vers l'intérieur du brut."""
    import Mesh

    out = Mesh.Mesh()
    over = overflow(mesh.BoundBox, stock)
    for side, (axis, sign) in _SIDES.items():
        if not over[side]:
            continue
        key = ("xmin", "ymin", "zmin")[axis] if sign < 0 else ("xmax", "ymax", "zmax")[axis]
        base = V(*[stock[key] if j == axis else 0.0 for j in range(3)])
        part = mesh.copy()
        part.trimByPlane(base, _axis(axis, -sign))
        if part.CountFacets:
            out.addMesh(part)
    return out


def keep_above(mesh, z):
    """Maillage sans ce qui est sous le plan ``z`` (« rejeter ce qui est sous le plan zéro »)."""
    part = mesh.copy()
    part.trimByPlane(V(0, 0, z), V(0, 0, -1))
    return part


def keep_above_shape(shape, z, margin=1.0):
    """Forme sans ce qui est sous le plan ``z`` (intersection avec une boîte au-dessus du plan)."""
    import Part

    bb = shape.BoundBox
    if bb.ZMin >= z:
        return shape
    if bb.ZMax <= z:
        return Part.Shape()
    box = Part.makeBox(bb.XLength + 2 * margin, bb.YLength + 2 * margin, bb.ZMax - z + margin,
                       V(bb.XMin - margin, bb.YMin - margin, z))
    return shape.common(box)


#: formats d'un modèle 3D placé dans le brut (les dessins 2D et les images gardent leur chemin)
MESH_EXTENSIONS = (".stl", ".obj", ".3mf", ".ast", ".ply", ".off")
SHAPE_EXTENSIONS = (".step", ".stp", ".iges", ".igs", ".brep", ".brp")
MODEL_EXTENSIONS = SHAPE_EXTENSIONS + MESH_EXTENSIONS


def is_model_file(path):
    import os

    return os.path.splitext(path)[1].lower() in MODEL_EXTENSIONS


def read_source(path):
    """Lecture du fichier pour les pages d'import, sans rien ajouter au document : ``(boîte, maillage)``. La
    boîte est celle des coordonnées du fichier (exacte) ; le maillage sert à l'aperçu et aux dépassements."""
    import os

    import Mesh

    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in MESH_EXTENSIONS:
            mesh = Mesh.Mesh(path)
            box = mesh.BoundBox
        else:
            import Part
            import MeshPart

            shape = Part.read(path)
            box = shape.optimalBoundingBox() if shape.Faces else shape.BoundBox
            deflection = max(0.02, box.DiagonalLength / 1000.0) if box.isValid() else 0.1
            mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=deflection, AngularDeflection=0.35)
    except Exception as exc:
        raise UserError("{file}: unreadable or damaged file ({error})", file=os.path.basename(path),
                        error=str(exc).strip() or type(exc).__name__)
    if not box.isValid() or max(box.XLength, box.YLength, box.ZLength) <= MIN_SIZE or not mesh.CountFacets:
        raise UserError("{file}: no 3D geometry to place in the stock", file=os.path.basename(path))
    return box, mesh


def bake_part(obj, matrix, keep_z=None):
    """Applique ``matrix`` à la forme d'un objet Part (coordonnées globales, sorti de son conteneur STEP) ;
    ``keep_z`` : rejette ce qui est sous ce plan."""
    shape = obj.Shape.copy()
    shape.Placement = obj.getGlobalPlacement()
    new = shape.transformed(matrix, False, True)  # échelle uniforme : transformation exacte ; sinon générale
    if keep_z is not None:
        new = keep_above_shape(new, keep_z)
    parent = obj.getParentGeoFeatureGroup()
    if parent is not None:
        parent.removeObject(obj)
    obj.Placement = FreeCAD.Placement()
    obj.Shape = new
    return obj


def bake_mesh(obj, matrix, keep_z=None):
    """Applique ``matrix`` au maillage d'un objet Mesh (avant sa conversion en solide ou en surface)."""
    mesh = obj.Mesh.copy()
    placement = obj.Placement
    mesh.Placement = FreeCAD.Placement()
    mesh.transform(matrix.multiply(placement.toMatrix()))
    if keep_z is not None:
        mesh = keep_above(mesh, keep_z)
    obj.Placement = FreeCAD.Placement()
    obj.Mesh = mesh
    return obj
