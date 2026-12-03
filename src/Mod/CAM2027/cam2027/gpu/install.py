# SPDX-License-Identifier: LGPL-2.1-or-later
"""Installe pyopencl et ses 4 dependances (``wheels.json``) dans un dossier propre a Fraiz.

Aucun ajout au Python de FreeCAD : les wheels (fichiers zip) sont decompresses dans ``<dossier>/site`` ; le
processus GPU (``drop.py``) ajoute ce dossier a son ``sys.path`` (``runner.site_dir``). Chaque wheel est controlee
(SHA-256 du manifeste) avant d'etre decompressee ; l'installation est remplacee d'un bloc (pas d'etat a moitie fait).

Dossier par defaut : ``%LOCALAPPDATA%\\Fraiz\\gpu`` (variable ``CAM2027_GPU_DIR`` pour un autre).

    python.exe -I install.py [--wheels <dossier des .whl>] [--dest <dossier> | --into-fraiz <dossier de Fraiz>]
                             [--download] [--status]

``--into-fraiz`` installe dans ``<dossier de Fraiz>/gpu/site`` (copie autonome : c'est le premier endroit regarde par
Fraiz, voir ``bundled_site``), avec ``THIRD-PARTY-LICENSES.md`` a cote de ``site``.

``--download`` telecharge d'abord les wheels (pip, versions du manifeste) dans ``--wheels``.
Sans option : cherche les wheels dans ``./gpu-wheels``. Module standard seulement (pas de FreeCAD requis)."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(HERE, "wheels.json")
ENV_DIR = "CAM2027_GPU_DIR"


def manifest():
    with open(MANIFEST, encoding="utf-8") as f:
        return json.load(f)


def default_dir():
    """Dossier du calcul GPU de l'utilisateur (``CAM2027_GPU_DIR``, sinon ``%LOCALAPPDATA%\\Fraiz\\gpu``)."""
    forced = os.environ.get(ENV_DIR)
    if forced:
        return forced
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "Fraiz", "gpu")


def default_site():
    """Dossier des paquets (celui qui contient ``pyopencl``) : ``<dossier du calcul GPU>/site``."""
    return os.path.join(default_dir(), "site")


def _home():
    """Dossier d'installation de Fraiz (``""`` hors de FreeCAD)."""
    try:
        import FreeCAD

        return FreeCAD.getHomePath()
    except Exception:
        return ""


def bundled_site():
    """Paquets livres avec une copie autonome de Fraiz : ``<dossier de Fraiz>/gpu/site`` (``""`` hors de FreeCAD)."""
    home = _home()
    return os.path.join(home, "gpu", "site") if home else ""


def installed(site=None):
    """Vrai si ``pyopencl`` est dans ``site`` (par defaut le dossier de l'utilisateur)."""
    return os.path.isdir(os.path.join(site or default_site(), "pyopencl"))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(wheels_dir):
    """Telecharge les wheels du manifeste (pip, sans dependances ni compilation) ; retourne la sortie de pip."""
    m = manifest()
    os.makedirs(wheels_dir, exist_ok=True)
    cmd = [sys.executable, "-m", "pip", "download", "--only-binary=:all:", "--no-deps", "--platform", m["platform"],
           "--python-version", m["python"], "-d", wheels_dir] + ["%s==%s" % (p["name"], p["version"]) for p in m["packages"]]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def install(wheels_dir, dest=None):
    """Decompresse les wheels (verifiees) dans ``<dest>/site`` ; retourne ce dossier. ``RuntimeError`` si une wheel
    manque ou si sa somme ne correspond pas (rien n'est alors modifie)."""
    dest = dest or default_dir()
    m = manifest()
    paths = []
    for pkg in m["packages"]:
        path = os.path.join(wheels_dir, pkg["file"])
        if not os.path.isfile(path):
            raise RuntimeError("wheel missing: %s (see --download)" % path)
        if sha256(path) != pkg["sha256"]:
            raise RuntimeError("wrong SHA-256 for %s: not the file of the manifest" % pkg["file"])
        paths.append(path)
    created = not os.path.isdir(dest)
    os.makedirs(dest, exist_ok=True)
    stage = tempfile.mkdtemp(prefix="site-new-", dir=dest)
    try:
        root = os.path.realpath(stage)
        for path in paths:
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():  # jamais en dehors du dossier (chemins « .. »)
                    if not os.path.realpath(os.path.join(stage, name)).startswith(root + os.sep):
                        raise RuntimeError("unsafe path in %s: %s" % (os.path.basename(path), name))
                z.extractall(stage)
        shutil.copyfile(os.path.join(HERE, "THIRD-PARTY-LICENSES.md"), os.path.join(stage, "THIRD-PARTY-LICENSES.md"))
        site = os.path.join(dest, "site")
        old = os.path.join(dest, "site-old")
        shutil.rmtree(old, ignore_errors=True)
        if os.path.isdir(site):
            os.replace(site, old)
        os.replace(stage, site)
        shutil.rmtree(old, ignore_errors=True)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        if created:  # rien de laisse : le dossier cree pour l'occasion disparait aussi
            shutil.rmtree(dest, ignore_errors=True)
        raise
    with open(os.path.join(dest, "installed.json"), "w", encoding="utf-8") as f:
        json.dump({"packages": [(p["name"], p["version"]) for p in m["packages"]]}, f)
    return os.path.join(dest, "site")


def fraiz_gpu_dir(fraiz):
    """Dossier du calcul GPU livre dans un dossier de Fraiz : ``<fraiz>/gpu``."""
    return os.path.join(fraiz, "gpu")


def install_into_fraiz(wheels_dir, fraiz):
    """Installe dans ``<fraiz>/gpu/site`` (wheels verifiees, remplacement d'un bloc) et copie
    ``THIRD-PARTY-LICENSES.md`` dans ``<fraiz>/gpu``. ``RuntimeError`` (rien de laisse) si le dossier de Fraiz
    n'existe pas, si une wheel manque ou si sa somme est fausse ; retourne le dossier ``site``."""
    if not os.path.isdir(fraiz):
        raise RuntimeError("Fraiz folder not found: %s" % fraiz)
    dest = fraiz_gpu_dir(fraiz)
    site = install(wheels_dir, dest)
    shutil.copyfile(os.path.join(HERE, "THIRD-PARTY-LICENSES.md"), os.path.join(dest, "THIRD-PARTY-LICENSES.md"))
    return site


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--wheels", default="gpu-wheels", help="dossier des wheels (defaut : ./gpu-wheels)")
    ap.add_argument("--dest", default=None, help="dossier du calcul GPU (defaut : %%LOCALAPPDATA%%\\Fraiz\\gpu)")
    ap.add_argument("--into-fraiz", default=None, metavar="DIR",
                    help="installer dans <dossier de Fraiz>/gpu/site (copie autonome)")
    ap.add_argument("--download", action="store_true", help="telecharger d'abord les wheels avec pip")
    ap.add_argument("--status", action="store_true", help="dire seulement si pyopencl est installe")
    a = ap.parse_args(argv)
    if a.into_fraiz and a.dest:
        ap.error("--into-fraiz and --dest are exclusive")
    if a.status:
        site = (os.path.join(fraiz_gpu_dir(a.into_fraiz), "site") if a.into_fraiz
                else os.path.join(a.dest, "site") if a.dest else default_site())
        print("installed: %s (%s)" % (installed(site), site))
        return 0 if installed(site) else 1
    try:
        if a.download:
            download(a.wheels)
        site = install_into_fraiz(a.wheels, a.into_fraiz) if a.into_fraiz else install(a.wheels, a.dest)
    except (RuntimeError, subprocess.CalledProcessError, OSError, zipfile.BadZipFile) as e:
        print("GPU install failed: %s" % e, file=sys.stderr)
        return 1
    print("GPU packages installed in %s" % site)
    return 0


if __name__ == "__main__":
    sys.exit(main())
