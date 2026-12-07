"""Embed a standalone Python, and packages from the building environment, in an FMU.

An FMU built with ``pythonfmu3 build --embed-python <standalone>`` carries its own
interpreter in ``resources/python``, so it runs on a machine with no Python installed. The
Linux/macOS shim (``shim_loader.cpp``) loads that interpreter in preference to any other,
with ``PYTHONHOME`` pointing at it.

The standalone Python must be relocatable and provide a shared libpython, as the
``install_only`` builds of python-build-standalone do. It must be the same Python version
(major.minor) as the Python running the build, because packages are copied from the
build environment and compiled extensions only work with the version they were built for.
"""
import importlib.metadata
import re
import zipfile
import sys
import tarfile
from pathlib import Path
from typing import Iterable, List, Optional, Set, Tuple

# Standard-library parts an FMU never needs; together about half the size of the stdlib
_SKIP_STDLIB = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "pydoc_data",
                "__pycache__", "site-packages"}

MANIFEST = "resources/python/pythonfmu_embedded.txt"


class Standalone:
    """The parts of a standalone Python the FMU needs: libpython and the standard library."""

    def __init__(self, home: Path):
        self.home = home
        pattern = "libpython3.*.dylib" if sys.platform == "darwin" else "libpython3.*.so.1.0"
        libs = sorted((home / "lib").glob(pattern)) or sorted((home / "lib").glob("libpython3.*.so"))
        if not libs:
            raise ValueError(f"{home}: no shared libpython in lib/ (need a relocatable build with a "
                             "shared library, such as python-build-standalone's install_only)")
        self.libpython = libs[0]
        stdlibs = [p for p in (home / "lib").glob("python3.*") if p.is_dir() and (p / "os.py").is_file()]
        if len(stdlibs) != 1:
            raise ValueError(f"{home}: expected one standard library folder lib/python3.X, found {len(stdlibs)}")
        self.stdlib = stdlibs[0]
        self.version = tuple(int(x) for x in self.stdlib.name[len("python"):].split("."))

    def files(self) -> Iterable[Tuple[Path, str]]:
        """(source, path inside resources/python) for everything to embed."""
        yield self.libpython, f"lib/{self.libpython.name}"
        for f in sorted(self.stdlib.rglob("*")):
            rel = f.relative_to(self.stdlib)
            if not f.is_file() or _SKIP_STDLIB & set(rel.parts) or rel.parts[0].startswith("config-") \
                    or f.name.startswith("_tkinter"):
                continue
            yield f, f"lib/{self.stdlib.name}/{rel.as_posix()}"


def find_standalone(path, work_dir: Path) -> Standalone:
    """A standalone Python from a folder or an install_only .tar.gz (unpacked into work_dir)."""
    path = Path(path)
    if path.is_file() and path.name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(path) as tar:
            tar.extractall(work_dir, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        path = work_dir
    for home in (path, path / "python", path / "install"):
        if (home / "lib").is_dir() and any((home / "lib").glob("python3.*")):
            return Standalone(home)
    raise ValueError(f"{path}: not a standalone Python (no lib/python3.X inside)")


def _requirement_names(dist) -> List[str]:
    """Names of a distribution's requirements, leaving out ones that only apply to extras."""
    names = []
    for req in dist.requires or []:
        if "extra ==" in req.replace("extra==", "extra =="):
            continue
        match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", req)
        if match:
            names.append(match.group(1))
    return names


def package_files(names: Iterable[str]) -> List[Tuple[Path, str]]:
    """(source, path relative to site-packages) for each named installed distribution and the
    requirements it pulls in, taken from the building environment."""
    requested = list(names)
    todo, seen = list(requested), set()   # type: List[str], Set[str]
    files: List[Tuple[Path, str]] = []
    while todo:
        name = todo.pop()
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            dist = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            if name in requested:
                raise ValueError(f"--embed-package {name}: not installed in the Python running the build")
            continue                  # an optional requirement that isn't installed
        for f in dist.files or []:
            if f.parts and f.parts[0] == ".." or "__pycache__" in f.parts or f.suffix == ".pyc":
                continue              # console scripts outside site-packages, bytecode caches
            source = Path(dist.locate_file(f))
            if source.is_file():
                files.append((source, f.as_posix()))
        todo.extend(_requirement_names(dist))
    return files


def check(standalone: Standalone, packages: Iterable[str] = ()) -> None:
    """Raise ValueError if this standalone Python and these packages can't be embedded here."""
    if sys.platform == "win32":
        raise ValueError("embedding Python is supported on Linux and macOS only so far")
    if list(packages) and standalone.version != sys.version_info[:2]:
        raise ValueError(
            f"the standalone Python is {'.'.join(map(str, standalone.version))} but the build runs Python "
            f"{sys.version_info.major}.{sys.version_info.minor}: packages are copied from the build "
            "environment, so build with the same Python version as the one you embed")
    for name in packages:
        try:
            importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            raise ValueError(f"--embed-package {name}: not installed in the Python running the build") from None


def embed(zip_fmu, standalone: Standalone, packages: Iterable[str] = ()) -> int:
    """Write the standalone Python and packages into an open FMU zip; return the bytes added."""
    packages = list(packages)
    check(standalone, packages)
    total = 0
    site = f"lib/{standalone.stdlib.name}/site-packages"
    entries = list(standalone.files()) + [(src, f"{site}/{rel}") for src, rel in package_files(packages)]
    for source, arcname in entries:
        # compressed: the interpreter and packages shrink to about a third
        zip_fmu.write(source, arcname=f"resources/python/{arcname}", compress_type=zipfile.ZIP_DEFLATED)
        total += source.stat().st_size
    zip_fmu.writestr(MANIFEST, f"# libpython of the embedded Python, relative to resources/python\n"
                               f"lib/{standalone.libpython.name}\n")
    return total


def embedded_libpython(resources: Path) -> Optional[Path]:
    """The embedded libpython an FMU's resources folder declares, if any (mirrors the shim)."""
    manifest = Path(resources) / "python" / "pythonfmu_embedded.txt"
    if not manifest.is_file():
        return None
    for line in manifest.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            return Path(resources) / "python" / line.strip()
    return None
