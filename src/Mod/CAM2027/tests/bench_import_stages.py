# SPDX-License-Identifier: LGPL-2.1-or-later
"""Opt-in real STL benchmark. Run with FreeCADCmd -M ... this_file.py.

FRAIZ_IMPORT_MODEL selects the read-only STL, FRAIZ_IMPORT_REPORT the JSON output.
FRAIZ_IMPORT_REUSE=1 uses the already-read preview mesh when accepting the import.
Times are inclusive; nested conversion times must not be added to import_total.
"""
import json
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import FreeCAD
from tests import no_throttle
from cam2027.project import importers, modelplace

no_throttle.disable()
SOURCE = os.environ.get("FRAIZ_IMPORT_MODEL", r"C:\Users\damou\Documents\Carpes_Koi_V3_D29_L200.stl")
REPORT = Path(os.environ.get("FRAIZ_IMPORT_REPORT", "import-stages.json"))
result = {"version": FreeCAD.Version(), "source": SOURCE, "stages": {}}


def save():
    REPORT.write_text(json.dumps(result, indent=2), encoding="utf-8")


@contextmanager
def timed(name):
    start = time.perf_counter()
    try:
        yield
    finally:
        value = time.perf_counter() - start
        result["stages"][name] = result["stages"].get(name, 0.0) + value
        save()
        print("STAGE %s %.6f s" % (name, value), flush=True)


def instrument(module, name, stage):
    original = getattr(module, name)

    def wrapped(*args, **kwargs):
        with timed(stage):
            return original(*args, **kwargs)

    setattr(module, name, wrapped)


def main():
    import Mesh
    assert FreeCAD.Version()[:3] == ["1", "1", "4"], FreeCAD.Version()
    with timed("read_preview_source"):
        box, mesh = modelplace.read_source(SOURCE)
    result["triangles"] = mesh.CountFacets
    result["points"] = mesh.CountPoints
    result["source_bytes"] = os.path.getsize(SOURCE)
    stock = {"xmin": 0., "xmax": 300., "ymin": -25., "ymax": 25., "zmin": -25., "zmax": 25.}
    with timed("placement_matrix"):
        matrix, info = modelplace.placement_matrix(box, {"orientation": "top"}, stock)
    # Exact Coin preview, identical geometry construction to ImportPage, no GUI required.
    from pivy import coin
    import numpy
    with timed("preview_coin"):
        points, facets = mesh.Topology
        coords = coin.SoCoordinate3()
        coords.point.setValues(0, len(points), [(p.x, p.y, p.z) for p in points])
        faces = coin.SoIndexedFaceSet()
        indices = numpy.hstack((numpy.array(facets, dtype=numpy.int64).reshape(-1, 3),
                                numpy.full((len(facets), 1), -1, dtype=numpy.int64))).ravel()
        faces.coordIndex.set("[" + ",".join(map(str, indices.tolist())) + "]")
    del points, facets, coords, faces, indices
    cached = os.environ.get("FRAIZ_IMPORT_REUSE") == "1"
    result["reuse_preview_mesh"] = cached
    options = {"source_mesh": mesh} if cached else {}
    if not cached:
        del mesh
    instrument(Mesh, "insert", "read_import")
    instrument(modelplace, "bake_mesh", "placement_mesh")
    instrument(importers, "mesh_to_surface", "mesh_to_shape")
    instrument(importers, "_surface_from_topology", "build_faces")
    doc = FreeCAD.newDocument("ImportStages")
    try:
        with timed("import_total"):
            imported = importers.import_file(doc, SOURCE, matrix=matrix, **options)
        obj = imported.objects[0]
        result["kind"] = imported.kind
        result["faces"] = obj.Shape.countElement("Face")
        result["area"] = obj.Shape.Area
        result["bounds"] = [getattr(obj.Shape.BoundBox, k) for k in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax")]
        with timed("job_clone"):
            clone = importers.surface_clone(obj)
        result["clone_faces"] = clone.Shape.countElement("Face")
        save()
    finally:
        FreeCAD.closeDocument(doc.Name)


try:
    main()
except Exception:
    import traceback
    result["error"] = traceback.format_exc()
    save()
    raise
sys.exit(0)
