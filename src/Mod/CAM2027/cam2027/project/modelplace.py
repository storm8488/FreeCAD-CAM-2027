# SPDX-License-Identifier: LGPL-2.1-or-later
"""[B] Placement d'un modèle 3D importé **dans** le brut existant (ordre de travail « brut d'abord »).

Deux pages dans l'interface (``gui/importpage.py``) : « Transformer » (orientation initiale, rotation autour de Z,
taille, centrage) et « Position » (profondeur sous le dessus du brut, rejet de ce qui est sous le plan zéro).
Ce module fait le calcul, sans interface : une matrice ``M`` appliquée aux coordonnées du fichier.

    M = T · S · Rz · Ro

- ``Ro`` : orientation initiale, la face du modèle qui regarde vers +Z (« top » = telle quelle) ;
- ``Rz`` : rotation autour de Z (quarts de tour, ou angle libre en degrés) ; les deux rotations tournent autour de l'origine du fichier ;
- ``S`` : échelle sur X / Y / Z (finaux), autour de l'origine ;
- ``T`` : translation. Le **plan zéro** du modèle est son plan Z = 0 après rotation et échelle, ramené dans la
  hauteur du modèle (un modèle tout au-dessus de son Z = 0 a son plan zéro sur sa face du dessous). Il est posé à
  ``profondeur`` sous le dessus du brut ; en XY le modèle est centré sur le brut, ou garde ses coordonnées.

Pour les quarts de tour, la boîte englobante tournée est exacte (coins de la boîte d'origine) ; pour un angle libre
autour de Z, elle est prise sur les sommets du modèle (``spec["points"]``) : les coins l'agrandissaient.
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
# [N6 H2] refus de l'import dans un brut rond trop petit : diamètre qui tient proposé
ROUND_TOO_SMALL = "No orientation fits completely: {over} mm still stick out. Reduce the model size, or use a round stock of at least Ø{d} mm."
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


def is_quarter(matrix, tol=1e-9):
    """Vrai si la partie rotation de ``matrix`` ne contient que des 0 et des ±1 (quarts de tour, sans échelle)."""
    a = matrix.A
    return all(min(abs(a[4 * i + j]), abs(abs(a[4 * i + j]) - 1.0)) < tol for i in range(3) for j in range(3))


def points_box(points, matrix):
    """Boîte englobante des points (numpy, n x 3) transformés par ``matrix``."""
    import numpy

    a = matrix.A
    rot = numpy.array([[a[0], a[1], a[2]], [a[4], a[5], a[6]], [a[8], a[9], a[10]]])
    p = numpy.asarray(points, dtype=float).reshape(-1, 3).dot(rot.T) + numpy.array((a[3], a[7], a[11]))
    lo, hi = p.min(axis=0), p.max(axis=0)
    return FreeCAD.BoundBox(lo[0], lo[1], lo[2], hi[0], hi[1], hi[2])


def kept_points(points, facets, z):
    """Points du maillage gardés par « rejeter ce qui est sous le plan ``z`` » (numpy) : les sommets au-dessus du
    plan et les points où les arêtes le traversent (le bord coupé ; sans eux, un modèle plus large sous le plan
    était annoncé trop petit). ``facets`` : indices des triangles (numpy, m x 3), ou None (sommets seuls)."""
    import numpy

    p = numpy.asarray(points, dtype=float).reshape(-1, 3)
    out = [p[p[:, 2] >= z - 1e-9]]
    if facets is not None and len(facets):
        f = numpy.asarray(facets, dtype=int).reshape(-1, 3)
        for i, j in ((0, 1), (1, 2), (2, 0)):
            a, b = p[f[:, i]], p[f[:, j]]
            da, db = a[:, 2] - z, b[:, 2] - z
            cross = (da * db) < 0
            if cross.any():
                a, b, da, db = a[cross], b[cross], da[cross], db[cross]
                t = (da / (da - db))[:, None]
                out.append(a + (b - a) * t)
    return numpy.concatenate(out)


def kept_box(points):
    """Boîte englobante de points (numpy) ; None s'il n'y en a pas."""
    if not len(points):
        return None
    lo, hi = points.min(axis=0), points.max(axis=0)
    return FreeCAD.BoundBox(lo[0], lo[1], lo[2], hi[0], hi[1], hi[2])


def oriented_box(box, orientation="top", rotate_z=0.0, points=None):
    """Boîte du modèle après l'orientation et la rotation (avant l'échelle) ; ``points`` : sommets du modèle,
    pour un angle libre."""
    rot = rotation_matrix(orientation, rotate_z)
    if points is not None and not is_quarter(rot):
        return points_box(points, rot)
    return transform_box(box, rot)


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
    centre du brut), ``depth`` (plan zéro sous le dessus du brut ; None = dessus affleurant), ``points`` (sommets
    du modèle dans le fichier, numpy : boîtes exactes pour un angle libre autour de Z).
    Retourne ``(M, info)`` ; ``info`` : ``box`` (boîte finale), ``zero_z`` (Z du plan zéro dans le projet),
    ``scale``, ``depth``."""
    stock = spec.get("stock_bounds") or stock  # [N5] bornes exactes vues par la page (brut rond)
    rot = rotation_matrix(spec.get("orientation", "top"), spec.get("rotate_z", 0.0))
    points = spec.get("points")
    if points is None or is_quarter(rot):
        box_of = lambda mat: transform_box(box, mat)  # noqa: E731
    else:
        box_of = lambda mat: points_box(points, mat)  # noqa: E731
    oriented = box_of(rot)
    if spec.get("size") is not None:
        scale = scale_for_size(oriented, spec["size"])
    else:
        scale = tuple(float(s) for s in spec.get("scale", (1.0, 1.0, 1.0)))
    if min(scale) <= 0:
        raise UserError("the model size must be greater than zero")
    smat = FreeCAD.Matrix()
    smat.scale(*scale)
    sr = smat.multiply(rot)
    scaled = box_of(sr)
    zero = zero_plane(scaled)
    depth = spec.get("depth")
    if depth is None and spec.get("axis_z") is not None:
        # brut rond d'axe X (4e axe) : modèle centré en Z sur l'axe, pas posé au ras du dessus (il dépassait
        # autour de l'axe même bien orienté)
        depth = stock["zmax"] - zero - (float(spec["axis_z"]) - (scaled.ZMin + scaled.ZMax) / 2.0)
    if depth is None:
        depth = default_depth(scaled)
    # [N6 M1] « Centrer au mieux » : décalage en plus du centrage (cercle minimal autour de l'axe A) ; en Z
    # seulement quand le modèle est centré sur l'axe (profondeur automatique), sinon la profondeur saisie décide
    shift = spec.get("axis_shift") or (0.0, 0.0, 0.0)
    if spec.get("depth") is None and spec.get("axis_z") is not None:
        depth -= float(shift[2])
    depth = float(depth)
    dz = stock["zmax"] - depth - zero
    if spec.get("center", True):
        dx = (stock["xmin"] + stock["xmax"]) / 2.0 - (scaled.XMin + scaled.XMax) / 2.0
        dy = (stock["ymin"] + stock["ymax"]) / 2.0 - (scaled.YMin + scaled.YMax) / 2.0
    else:
        dx = dy = 0.0
    dx, dy = dx + float(shift[0]), dy + float(shift[1])
    tmat = FreeCAD.Matrix()
    tmat.move(V(dx, dy, dz))
    m = tmat.multiply(sr)
    final = box_of(m)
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


def mesh_arrays(mesh):
    """[N6 FZ1] ``(sommets (n, 3) float, triangles (m, 3) int64)`` de ``mesh``, identiques à ``mesh.Topology``
    (placement compris), sans ses listes Python : ``Topology`` puis numpy prenait 0,75 s pour la carpe koï
    (1,15 M triangles), dont un appel C++ de 0,34 s, interface figée. Ici le PLY binaire écrit par FreeCAD
    (sommets float32 : ceux du maillage) est relu par numpy (~0,2 s en tout). En-tête inattendu : ``Topology``."""
    import os
    import tempfile

    import numpy

    def topology():  # lent mais exact
        points, facets = mesh.Topology
        return (numpy.array([(p.x, p.y, p.z) for p in points], dtype=float).reshape(-1, 3),
                numpy.array(facets, dtype=numpy.int64).reshape(-1, 3))

    if not hasattr(mesh, "write"):  # objet qui n'a que ``Topology``
        return topology()
    if not mesh.CountFacets:
        return numpy.zeros((0, 3)), numpy.zeros((0, 3), dtype=numpy.int64)
    if not mesh.Placement.isIdentity():  # le PLY porterait le placement en float32 : sommets du noyau, puis placés
        local = mesh.copy()
        local.Placement = FreeCAD.Placement()
        pts, fac = mesh_arrays(local)
        a = mesh.Placement.toMatrix().A
        x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
        return numpy.stack([x * a[4 * r] + y * a[4 * r + 1] + z * a[4 * r + 2] + a[4 * r + 3] for r in range(3)],
                           axis=1), fac
    fd, path = tempfile.mkstemp(suffix=".ply", prefix="cam2027-mesh-")
    os.close(fd)
    try:
        mesh.write(path)
        with open(path, "rb") as fp:
            data = fp.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    end = data.find(b"end_header\n")
    header = data[:end].decode("ascii", "replace").split("\n") if end >= 0 else []
    expected = ["ply", "format binary_little_endian 1.0", "element vertex %d" % mesh.CountPoints,
                "property float32 x", "property float32 y", "property float32 z",
                "element face %d" % mesh.CountFacets, "property list uchar int vertex_index"]
    if [h for h in header if h and not h.startswith("comment")] == expected:
        start = end + len(b"end_header\n")
        nv, nf = mesh.CountPoints, mesh.CountFacets
        pts = numpy.frombuffer(data, dtype="<f4", count=3 * nv, offset=start).reshape(-1, 3).astype(float)
        face = numpy.dtype([("n", "u1"), ("i", "<i4", (3,))])
        rec = numpy.frombuffer(data, dtype=face, count=nf, offset=start + 12 * nv)
        if (rec["n"] == 3).all():
            return pts, rec["i"].astype(numpy.int64)
    return topology()  # format du PLY changé (autre version de FreeCAD)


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


# -- [N5] brut rond (cylindre d'axe Z, ou d'axe X pour le 4e axe) ----------------------------------------------


def round_stock(stock_obj):
    """Brut cylindrique d'un job (``Radius``, ``Height``, ``Placement`` du brut FreeCAD « cylindre ») :
    ``{"base": point du centre de la base, "axis": vecteur unitaire, "radius", "length"}`` ; None pour un autre
    brut. Exact : la boîte englobante d'un cylindre d'OpenCascade ne l'est pas (0,05 mm d'écart vu)."""
    radius = getattr(stock_obj, "Radius", None)
    height = getattr(stock_obj, "Height", None)
    placement = getattr(stock_obj, "Placement", None)
    if radius is None or height is None or placement is None:
        return None
    r = float(getattr(radius, "Value", radius))
    h = float(getattr(height, "Value", height))
    if r <= 0 or h <= 0:
        return None
    axis = placement.Rotation.multVec(V(0, 0, 1))
    axis.normalize()
    return {"base": V(placement.Base), "axis": axis, "radius": r, "length": h}


def round_stock_bounds(cyl):
    """Bornes exactes (dict de ``stock_bounds``) d'un brut rond d'axe Z ou X."""
    a, b, r, h = cyl["axis"], cyl["base"], cyl["radius"], cyl["length"]
    top = b + a * h
    out = {}
    for i, key in enumerate(("x", "y", "z")):
        # étendue d'un disque de normale a sur l'axe i : r * sqrt(1 - a_i²)
        ext = r * max(0.0, 1.0 - a[i] ** 2) ** 0.5
        lo, hi = min(b[i], top[i]) - ext, max(b[i], top[i]) + ext
        out[key + "min"], out[key + "max"] = lo, hi
    out.update(length=out["xmax"] - out["xmin"], width=out["ymax"] - out["ymin"], height=out["zmax"] - out["zmin"])
    return out


def stock_size_text(stock_obj, bounds, fmt):
    """Cotes du brut à afficher : « Ø diamètre × longueur » pour un brut rond (sa boîte englobante « 300 × 50 × 50 »
    se lisait comme un pavé, nuit 6 F4), « longueur × largeur × hauteur » de ``bounds`` sinon ; ``fmt`` : nombre."""
    cyl = round_stock(stock_obj)
    if cyl is not None:
        return "Ø%s × %s" % (fmt(2.0 * cyl["radius"]), fmt(cyl["length"]))
    return "%s × %s × %s" % (fmt(bounds["length"]), fmt(bounds["width"]), fmt(bounds["height"]))


def _radial(points, cyl):
    """Distances des points (liste de FreeCAD.Vector) à l'axe du cylindre (numpy)."""
    import numpy

    if isinstance(points, numpy.ndarray):
        p = points.reshape(-1, 3)
    else:
        p = numpy.array([(v.x, v.y, v.z) for v in points], dtype=float).reshape(-1, 3)
    a = numpy.array((cyl["axis"].x, cyl["axis"].y, cyl["axis"].z))
    d = p - numpy.array((cyl["base"].x, cyl["base"].y, cyl["base"].z))
    along = d.dot(a)
    return numpy.sqrt(numpy.maximum(0.0, (d * d).sum(axis=1) - along * along)), along


def radial_overflow(points, cyl, tol=1e-6):
    """Ce qui dépasse du brut rond **autour de son axe** (mm, 0 si rien) : plus grande distance d'un point du
    modèle à l'axe, moins le rayon. Les points sont ceux du maillage placé (sommets exacts pour un modèle à
    faces planes ou un STL ; à la flèche du maillage d'aperçu près pour une surface courbe)."""
    if len(points) == 0:
        return 0.0
    dist, _along = _radial(points, cyl)
    over = float(dist.max()) - cyl["radius"]
    return over if over > tol else 0.0


def overflow_round(box, points, cyl, tol=1e-6):
    """Dépassements d'un brut rond : ``r`` (autour de l'axe) et, le long de l'axe, les deux bouts (``z-`` /
    ``z+`` pour un cylindre d'axe Z, ``x-`` / ``x+`` d'axe X). Les côtés sans objet valent 0."""
    out = {k: 0.0 for k in ("x-", "x+", "y-", "y+", "z-", "z+")}
    bounds = round_stock_bounds(cyl)
    i = max(range(3), key=lambda k: abs(cyl["axis"][k]))  # axe du cylindre (X ou Z)
    key = "xyz"[i]
    lo = bounds[key + "min"] - (box.XMin, box.YMin, box.ZMin)[i]
    hi = (box.XMax, box.YMax, box.ZMax)[i] - bounds[key + "max"]
    out[key + "-"] = lo if lo > tol else 0.0
    out[key + "+"] = hi if hi > tol else 0.0
    out["r"] = radial_overflow(points, cyl, tol)
    return out


def axis_z(cyl):
    """Z de l'axe d'un brut rond d'axe X (centrage du modèle sur l'axe A) ; None pour un autre axe."""
    if cyl is None or abs(cyl["axis"].x) < 0.999:
        return None
    return float(cyl["base"].z)


def carry_scale(scale, before, after):
    """Échelle (sur les axes finaux) d'une pose ``before`` = (orientation, rotation Z) reportée sur la pose
    ``after`` : chaque axe du fichier garde son facteur (sans cela, une pièce réduite sur un seul axe était
    déformée quand on la tournait)."""
    if tuple(before) == tuple(after):
        return tuple(scale)

    def near(m):
        """Axe du fichier le plus proche de chaque axe final (le seul non nul pour un quart de tour), chacun pris
        une fois : à 45°, X et Y finaux sont à égale distance de X du fichier."""
        out, free = [], [0, 1, 2]
        for i in range(3):
            j = max(free, key=lambda k: abs(m[4 * i + k]))
            free.remove(j)
            out.append(j)
        return out

    a, b = near(rotation_matrix(*before).A), near(rotation_matrix(*after).A)
    source = [1.0, 1.0, 1.0]
    for i in range(3):
        source[a[i]] = scale[i]
    return tuple(source[b[i]] for i in range(3))


def best_fit(box, points, cyl, spec, discard=False, facets=None):
    """Pose (orientation initiale, rotation autour de Z) qui fait le mieux tenir le modèle dans le brut rond
    ``cyl`` : dict ``orientation``, ``rotate_z``, ``scale`` (reportée sur la pose), ``depth`` (gardée si la pose
    courante tient déjà, sinon None : profondeur automatique), ``overflow`` (mm), ``radius`` (plus grande distance
    d'un point gardé à l'axe dans cette pose : le rayon qu'il faudrait au brut [N6 H2]). ``points`` : sommets du modèle
    dans le fichier (numpy, n x 3) ; ``spec`` : réglages de la page ; ``discard`` : ce qui est sous le plan zéro
    est rejeté (une pose qui le rejette entièrement est écartée, la moins rognée est préférée à égalité) ; seuls
    les points gardés comptent (``facets`` : triangles du maillage, pour le bord coupé). Une rotation libre qui
    tient est gardée ; sinon elle est essayée avec les quarts de tour.
    Un modèle long posé debout (« Dessus ») dans le brut du 4e axe le traversait de part en part."""
    import numpy

    pts = numpy.asarray(points, dtype=float).reshape(-1, 3)
    spec = dict(spec)
    if spec.get("points") is None:
        spec["points"] = pts  # angle libre : boîtes prises sur les sommets
    if "axis_z" not in spec:
        spec["axis_z"] = axis_z(cyl)
    stock = spec.get("stock_bounds") or round_stock_bounds(cyl)
    norm = lambda rz: 180 if rz == -180 else rz  # noqa: E731 (-180 et +180 : même pose)
    current = (spec.get("orientation", "top"), norm(spec.get("rotate_z", 0)))
    scale = tuple(spec.get("scale", (1.0, 1.0, 1.0)))

    def score(trial):
        m, info = placement_matrix(box, trial, stock)
        a = m.A
        rot = numpy.array([[a[0], a[1], a[2]], [a[4], a[5], a[6]], [a[8], a[9], a[10]]])
        placed = pts.dot(rot.T) + numpy.array((a[3], a[7], a[11]))
        b = info["box"]
        if discard:
            kept = int((placed[:, 2] >= info["zero_z"] - 1e-9).sum())
            placed = kept_points(placed, facets, info["zero_z"])
            b = kept_box(placed)
        else:
            kept = len(placed)
        if not kept:
            return float("inf"), 0, float("inf")
        over = overflow_round(b, placed, cyl)
        return sum(over.values()), kept, cyl["radius"] + over["r"]

    total, _kept, radius = score(spec)
    if total <= 1e-6:  # déjà dedans : rien ne bouge, profondeur saisie comprise
        return {"orientation": current[0], "rotate_z": spec.get("rotate_z", 0), "scale": scale,
                "depth": spec.get("depth"), "overflow": 0.0, "radius": radius, "axis_shift": spec.get("axis_shift")}
    best = None
    poses = [(o, rz) for o in ORIENTATION_ORDER for rz in ROTATIONS_Z if rz != -180]
    if current not in poses:
        poses.insert(0, current)  # rotation libre : candidate aussi
    for o, rz in poses:
        s = carry_scale(scale, current, (o, rz))
        # [N6 M1] le décalage « Centrer au mieux » ne vaut que pour la pose où il a été calculé
        shift = spec.get("axis_shift") if (o, rz) == current else None
        total, kept, radius = score(dict(spec, orientation=o, rotate_z=rz, scale=s, depth=None, axis_shift=shift))
        key = (round(total, 6), -kept, (o, rz) != current)
        if best is None or key < best[0]:
            best = (key, {"orientation": o, "rotate_z": rz, "scale": s, "depth": None, "overflow": total,
                          "radius": radius, "axis_shift": shift})
    return best[1]


def _circle2(a, b):
    return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0, ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 / 2.0)


def _circle3(a, b, c):
    """Cercle passant par trois points ; presque alignés : le plus grand des cercles sur deux d'entre eux."""
    bx, by, cx, cy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
    d = 2.0 * (bx * cy - by * cx)
    scale = max(bx * bx + by * by, cx * cx + cy * cy, 1e-300)
    if abs(d) <= 1e-12 * scale:
        return max((_circle2(a, b), _circle2(a, c), _circle2(b, c)), key=lambda k: k[2])
    b2, c2 = bx * bx + by * by, cx * cx + cy * cy
    ux, uy = (cy * b2 - by * c2) / d, (bx * c2 - cx * b2) / d
    return (a[0] + ux, a[1] + uy, (ux * ux + uy * uy) ** 0.5)


def _welzl(pts):
    """Cercle minimal de quelques points (liste de (x, y)) : Welzl itératif, ordre mélangé (graine fixe)."""
    import random

    p = list(pts)
    random.Random(0).shuffle(p)

    def inside(c, q):
        return ((q[0] - c[0]) ** 2 + (q[1] - c[1]) ** 2) ** 0.5 <= c[2] + 1e-9 * max(1.0, c[2])

    c = (p[0][0], p[0][1], 0.0)
    for i in range(1, len(p)):
        if inside(c, p[i]):
            continue
        c = (p[i][0], p[i][1], 0.0)
        for j in range(i):
            if inside(c, p[j]):
                continue
            c = _circle2(p[i], p[j])
            for k in range(j):
                if not inside(c, p[k]):
                    c = _circle3(p[i], p[j], p[k])
    return c


def min_circle(points, directions=32, batch=32):
    """[N6 M1] Plus petit cercle contenant les points 2D ``points`` (numpy, n x 2) : ``(cx, cy, rayon)``.
    Welzl sur un petit ensemble (points extrêmes dans ``directions`` directions), puis les points encore dehors
    (les ``batch`` plus loin) y sont ajoutés jusqu'à ce qu'aucun ne dépasse : exact, sans boucle Python sur le
    million de sommets d'un maillage (numpy seulement sur eux)."""
    import math

    import numpy

    p = numpy.asarray(points, dtype=float).reshape(-1, 2)
    if not len(p):
        raise ValueError("min_circle: no point")
    chosen = set()
    for t in range(directions):
        a = math.pi * t / directions
        v = p[:, 0] * math.cos(a) + p[:, 1] * math.sin(a)
        chosen.update((int(v.argmin()), int(v.argmax())))
    while True:
        c = _welzl([(p[i, 0], p[i, 1]) for i in sorted(chosen)])
        d = numpy.hypot(p[:, 0] - c[0], p[:, 1] - c[1])
        out = numpy.nonzero(d > c[2] + 1e-9 * max(1.0, c[2]))[0]
        out = [int(i) for i in out if int(i) not in chosen]
        if not out:
            return c
        out.sort(key=lambda i: -d[i])
        chosen.update(out[:batch])


def _axis_frame(cyl):
    """Base orthonormée (u, w) du plan normal à l'axe du brut rond (numpy)."""
    import numpy

    a = numpy.array((cyl["axis"].x, cyl["axis"].y, cyl["axis"].z))
    u = numpy.cross(a, (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0))
    u /= numpy.linalg.norm(u)
    return u, numpy.cross(a, u)


def axis_center_shift(points, cyl):
    """[N6 M1] « Centrer au mieux » : translation (FreeCAD.Vector, normale à l'axe) qui amène le centre du cercle
    minimal des points (numpy, n x 3, projetés sur le plan normal à l'axe du brut rond ``cyl``) sur l'axe, et le
    rayon de ce cercle : après elle, le plus loin des points est à ce rayon de l'axe (le plus petit possible ;
    centrer la boîte englobante laissait la figurine à 31,3 mm au lieu de 29,7)."""
    import numpy

    p = numpy.asarray(points, dtype=float).reshape(-1, 3)
    u, w = _axis_frame(cyl)
    d = p - numpy.array((cyl["base"].x, cyl["base"].y, cyl["base"].z))
    cu, cw, r = min_circle(numpy.stack((d.dot(u), d.dot(w)), axis=1))
    s = -(cu * u + cw * w)
    return V(float(s[0]), float(s[1]), float(s[2])), r


def part_points(shape, deflection=0.005):
    """Sommets d'une pièce du job (numpy, n x 3) : ceux du maillage d'origine pour une surface de maillage (ou son
    clone), sinon de la triangulation, comme ``rotary.RotaryModel`` les mesure (``r_part``)."""
    import numpy

    from .sim import _mesh_source

    source = _mesh_source(shape)
    if source is not None:
        return numpy.asarray(source[0], dtype=float).reshape(-1, 3)
    v, _f = shape.tessellate(deflection)
    return numpy.array([(q.x, q.y, q.z) for q in v], dtype=float).reshape(-1, 3)


def _moved_objects(obj):
    """Objets à déplacer avec une pièce du job : le clone, et pour une surface de maillage sa surface et le
    maillage d'origine (celui qui est affiché ; ``sim._mesh_source`` relie les trois par leurs placements)."""
    out = [obj]
    for src in getattr(obj, "Objects", None) or []:
        if src.Name.endswith("_surface"):
            out.append(src)
            mesh = src.Document.getObject(src.Name[:-len("_surface")])
            if mesh is not None and hasattr(mesh, "Mesh"):
                out.append(mesh)
    return out


def center_on_axis(proj):
    """[N6 M1] « Centrer au mieux » dans un projet rotatif : la pièce du job (``rotary.part_objects``) est déplacée,
    normalement à l'axe A, pour que le centre du cercle minimal de ses sommets soit sur l'axe du brut rond.
    Appelé seulement par le bouton (l'appelant ouvre la transaction d'annulation). Retourne le rayon de la pièce
    autour de l'axe après le centrage (mm) ; erreur sans brut rond d'axe X ou sans pièce."""
    import numpy

    from .rotary import part_objects

    cyl = round_stock(proj.job.Stock) if proj.has_job else None
    if axis_z(cyl) is None:
        raise UserError("Centring at best needs a round stock along the A axis")
    objs = part_objects(proj)
    if not objs:
        raise UserError("No 3D part to centre")
    pts = numpy.concatenate([part_points(o.Shape) for o in objs])
    shift, r = axis_center_shift(pts, cyl)
    move = FreeCAD.Placement(shift, FreeCAD.Rotation())
    for obj in objs:
        for o in _moved_objects(obj):
            o.Placement = move.multiply(o.Placement)
    proj.doc.recompute()  # un clone Draft garde son placement à son recalcul : la pièce reste où elle est mise
    return r


def fitting_diameter(radius, step=0.1):
    """Diamètre de brut rond à proposer pour une pièce de rayon ``radius`` (mm) autour de l'axe : ``2 * radius``
    arrondi au ``step`` supérieur, donc accepté par l'import et par le contrôle 4 axes (même règle, 1e-6 mm)
    [N6 H2, C067]."""
    import math

    return math.ceil(2.0 * radius / step - 1e-9) * step


def fit_size(box, points, spec, stock, cyl=None, discard=False, rel=1e-6, facets=None):
    """Plus grande échelle uniforme (multipliant l'échelle courante, proportions gardées) qui fait tenir le
    modèle dans le brut, pose et centrage courants, profondeur automatique (dessus affleurant, ou centré sur
    l'axe d'un brut rond). Agrandit un modèle trop petit comme il réduit un modèle trop grand. ``points`` :
    sommets du modèle dans le fichier (numpy, n x 3, ou None : boîte seule) ; ``cyl`` : brut rond ou None ;
    ``discard`` : ce qui est sous le plan zéro ne compte pas (avec ``points`` : les points gardés et le bord
    coupé, ``facets`` : triangles, comme le texte de dépassement de la page). Retourne ``{"scale", "factor"}`` ou None si rien
    ne tient (tout rejeté sous le plan zéro)."""
    import numpy

    pts = numpy.asarray(points, dtype=float).reshape(-1, 3) if points is not None else None
    base = tuple(float(s) for s in spec.get("scale", (1.0, 1.0, 1.0)))
    spec = dict(spec, depth=None)
    spec.pop("size", None)

    shift = spec.get("axis_shift")

    def fits(k):
        trial = dict(spec, scale=tuple(s * k for s in base))
        if shift is not None:  # [N6 M1] le centre du cercle minimal suit l'échelle uniforme
            trial["axis_shift"] = tuple(v * k for v in shift)
        m, info = placement_matrix(box, trial, stock)
        b = info["box"]
        placed = None
        if pts is not None:
            a = m.A
            rot = numpy.array([[a[0], a[1], a[2]], [a[4], a[5], a[6]], [a[8], a[9], a[10]]])
            placed = pts.dot(rot.T) + numpy.array((a[3], a[7], a[11]))
        if discard:
            if placed is not None:
                placed = kept_points(placed, facets, info["zero_z"])
                b = kept_box(placed)
                if b is None:
                    return False
            else:
                if b.ZMax < info["zero_z"] - 1e-9:
                    return False
                b = FreeCAD.BoundBox(b.XMin, b.YMin, max(b.ZMin, info["zero_z"]), b.XMax, b.YMax, b.ZMax)
        if cyl is None:
            return sum(overflow(b, stock).values()) <= 1e-6
        return sum(overflow_round(b, placed, cyl).values()) <= 1e-6

    lo, hi = 1.0, 1.0
    if fits(1.0):
        while fits(hi * 2.0):
            hi *= 2.0
            if hi > 1e6:
                return None
        lo, hi = hi, hi * 2.0
    else:
        while not fits(lo / 2.0):
            lo /= 2.0
            if lo < 1e-9:
                return None
        lo, hi = lo / 2.0, lo
    while hi / lo > 1.0 + rel:  # bissection géométrique : ``lo`` tient toujours
        mid = (lo * hi) ** 0.5
        if fits(mid):
            lo = mid
        else:
            hi = mid
    return {"scale": tuple(s * lo for s in base), "factor": lo,
            "axis_shift": tuple(v * lo for v in shift) if shift is not None else None}


def _away_from_axis(tris, cyl, tol=1e-6):
    """Triangles (numpy (n, 3, 3)) entièrement à plus de ``rayon`` de l'axe : distance de l'axe au triangle
    projeté sur le plan normal à l'axe (0 si l'axe le traverse, sinon distance au plus proche côté)."""
    import numpy

    a = numpy.array((cyl["axis"].x, cyl["axis"].y, cyl["axis"].z))
    u = numpy.cross(a, (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0))
    u /= numpy.linalg.norm(u)
    w = numpy.cross(a, u)
    d = tris - numpy.array((cyl["base"].x, cyl["base"].y, cyl["base"].z))
    p = numpy.stack((d.dot(u), d.dot(w)), axis=2)  # (n, 3, 2)
    q = numpy.roll(p, -1, axis=1)
    e = q - p
    ll = (e * e).sum(axis=2)
    t = numpy.clip(-(p * e).sum(axis=2) / numpy.where(ll > 0, ll, 1.0), 0.0, 1.0)
    near = numpy.sqrt(((p + t[..., None] * e) ** 2).sum(axis=2)).min(axis=1)
    cross = p[..., 0] * e[..., 1] - p[..., 1] * e[..., 0]  # signe : de quel côté de chaque côté est l'axe
    around = (cross > 0).all(axis=1) | (cross < 0).all(axis=1)  # triangle vu sur la tranche : jamais autour
    return (near > cyl["radius"] + tol) & ~around


def overflow_mesh_round(mesh, cyl, tol=1e-6, levels=6, cap=200000):
    """Parties d'un maillage placé hors du brut rond (autour de l'axe ou au-delà d'un bout) : ce qui est montré
    en rouge. Un triangle aux trois sommets dedans est dedans (le cylindre est convexe) ; un triangle sûrement
    dehors (au-delà d'un même bout, ou loin de l'axe sur toute sa surface) est gardé entier ; seuls ceux qui
    traversent la paroi sont découpés en quatre, jusqu'à ``levels`` fois (côtés < rayon / 40), puis gardés si
    leur centre est dehors. [C1] Au-delà de ``cap`` triangles, le découpage s'arrête et ceux qui traversent
    restent rouges entiers (vu avant : 1,8 million de triangles rouges et 24 s d'interface figée, figurine)."""
    import Mesh
    import numpy

    out = Mesh.Mesh()
    if not mesh.CountFacets:
        return out
    pts, facets = mesh_arrays(mesh)  # [N6 FZ1] pas de ``Topology`` (0,34 s d'interface figée, carpe koï)
    tris = pts[facets]  # (n, 3, 3)

    def where(p):
        dist, along = _radial(p.reshape(-1, 3), cyl)
        return (dist > cyl["radius"] + tol) | (along < -tol) | (along > cyl["length"] + tol), along

    keep = []
    limit = cyl["radius"] / 40.0
    for level in range(levels + 1):
        if not len(tris):
            break
        out_v, along = where(tris)
        out_v, along = out_v.reshape(-1, 3), along.reshape(-1, 3)
        tris, along = tris[out_v.any(axis=1)], along[out_v.any(axis=1)]
        if not len(tris):
            break
        sure = (along < -tol).all(axis=1) | (along > cyl["length"] + tol).all(axis=1)
        sure[~sure] = _away_from_axis(tris[~sure], cyl, tol)
        keep.append(tris[sure])
        tris = tris[~sure]
        if not len(tris):
            break
        longest = numpy.max(numpy.linalg.norm(tris - numpy.roll(tris, 1, axis=1), axis=2), axis=1)
        if level < levels and sum(len(k) for k in keep) + 4 * len(tris) > cap:
            keep.append(tris)  # plafond : ceux qui traversent la paroi restent rouges entiers (rien de caché)
            break
        small = numpy.ones(len(tris), dtype=bool) if level == levels else longest <= limit
        done = tris[small]
        keep.append(done[where(done.mean(axis=1))[0]])  # assez petit : le centre décide
        tris = tris[~small]
        if not len(tris):
            break
        a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        tris = numpy.concatenate([numpy.stack(t, axis=1) for t in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))])
    kept = numpy.concatenate(keep) if keep else numpy.zeros((0, 3, 3))
    if len(kept):
        out.addFacets([[tuple(v) for v in t] for t in kept])
    return out
