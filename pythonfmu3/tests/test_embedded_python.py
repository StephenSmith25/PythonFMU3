"""FMUs with an embedded Python (pythonfmu3 build --embed-python).

The end-to-end tests need a relocatable standalone Python of the same version as the one
running the tests, such as a python-build-standalone install_only build: point
PYTHONFMU3_STANDALONE_PYTHON at its folder or .tar.gz. They run the FMU from a plain C
program with every other way of finding Python disabled, and check that the model ran on
the embedded interpreter with the embedded numpy.
"""
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

import pythonfmu3
from pythonfmu3.builder import FmuBuilder
from pythonfmu3.embed import embedded_libpython, find_standalone, package_files
from pythonfmu3.osutil import get_lib_extension, get_platform

HERE = Path(__file__).parent
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
STANDALONE = os.environ.get("PYTHONFMU3_STANDALONE_PYTHON")

def fake_standalone(root: Path, version="3.99") -> Path:
    home = root / "python"
    (home / "lib" / f"python{version}" / "test").mkdir(parents=True)
    (home / "lib" / f"python{version}" / "config-x").mkdir()
    (home / "lib" / f"python{version}" / "os.py").write_text("# os\n")
    (home / "lib" / f"python{version}" / "test" / "big.py").write_text("# skipped\n")
    (home / "lib" / f"python{version}" / "config-x" / "libpython.a").write_text("skipped")
    lib = "libpython3.99.dylib" if sys.platform == "darwin" else "libpython3.99.so.1.0"
    (home / "lib" / lib).write_text("elf")
    return root


def test_standalone_layout_and_pruning(tmp_path):
    s = find_standalone(fake_standalone(tmp_path), tmp_path / "work")
    assert s.version == (3, 99)
    names = [arc for _, arc in s.files()]
    assert names[0].startswith("lib/libpython3.99")
    assert "lib/python3.99/os.py" in names
    assert not any("/test/" in n or "config-" in n for n in names)


def test_not_a_standalone_python(tmp_path):
    with pytest.raises(ValueError, match="not a standalone Python"):
        find_standalone(tmp_path, tmp_path / "work")


@pytest.mark.skipif(sys.platform == "win32", reason="embedding is supported on Linux/macOS only")
def test_packages_need_the_same_version(tmp_path):
    with pytest.raises(ValueError, match="same Python version"):
        FmuBuilder.build_FMU(HERE / "slaves" / "pythonslave.py", dest=tmp_path,
                             embed_python=fake_standalone(tmp_path / "py"), embed_packages=["pytest"])
    assert not list(tmp_path.glob("*.fmu")), "nothing is written when embedding is impossible"


@pytest.mark.skipif(sys.platform == "win32", reason="embedding is supported on Linux/macOS only")
def test_missing_package_is_caught_before_writing(tmp_path):
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    with pytest.raises(ValueError, match="not installed"):
        FmuBuilder.build_FMU(HERE / "slaves" / "pythonslave.py", dest=tmp_path,
                             embed_python=fake_standalone(tmp_path / "py", version),
                             embed_packages=["no-such-package-pythonfmu3"])
    assert not list(tmp_path.glob("*.fmu"))


def test_package_needs_embedded_python(tmp_path):
    with pytest.raises(ValueError, match="needs --embed-python"):
        FmuBuilder.build_FMU(HERE / "slaves" / "pythonslave.py", dest=tmp_path, embed_packages=["pytest"])


def test_package_files_follow_requirements():
    files = dict((rel, src) for src, rel in package_files(["pytest"]))
    assert any(rel.startswith("_pytest/") for rel in files)
    assert any(rel.startswith("pluggy/") for rel in files), "pytest requires pluggy"
    assert not any("__pycache__" in rel or rel.startswith("..") for rel in files)


def test_unknown_package():
    with pytest.raises(ValueError, match="not installed"):
        package_files(["no-such-package-pythonfmu3"])


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    out = tmp_path_factory.mktemp("host") / "fmi3_host"
    include = Path(pythonfmu3.__path__[0]) / "pythonfmu-export" / "src" / "fmi"
    libs = ["-ldl"] if sys.platform.startswith("linux") else []
    subprocess.run([CC, f"-I{include}", str(HERE / "data" / "fmi3_host.c"), "-o", str(out), *libs], check=True)
    return out


@pytest.fixture(scope="module")
def embedded_fmu(tmp_path_factory):
    pytest.importorskip("numpy")
    dest = tmp_path_factory.mktemp("fmu")
    fmu = FmuBuilder.build_FMU(HERE / "slaves" / "embedprobe.py", dest=dest,
                               embed_python=STANDALONE, embed_packages=["numpy"])
    target = dest / "extracted"
    with zipfile.ZipFile(fmu) as z:
        z.extractall(target)
    for so in (target / "resources" / "python").rglob("*.so*"):
        so.chmod(0o755)     # zip doesn't keep permissions; extension modules must be loadable
    (target / "resources" / "pythonfmu_libpython.txt").unlink(missing_ok=True)   # no fallback
    return target


@pytest.mark.skipif(sys.platform == "win32", reason="embedding is supported on Linux/macOS only")
@pytest.mark.skipif(not STANDALONE, reason="set PYTHONFMU3_STANDALONE_PYTHON to a standalone Python")
@pytest.mark.skipif(not FmuBuilder.has_binary(), reason="needs the compiled wrapper")
@pytest.mark.skipif(CC is None, reason="needs a C compiler")
def test_runs_on_the_embedded_python_only(host, embedded_fmu, tmp_path):
    resources = embedded_fmu / "resources"
    assert embedded_libpython(resources).is_file()
    report = tmp_path / "report.json"
    library = embedded_fmu / "binaries" / get_platform() / f"EmbedProbe.{get_lib_extension()}"
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "TMPDIR")}
    env.update(PYTHONFMU3_PROBE_REPORT=str(report),
               PYTHONFMU_PYTHON_LIBRARY="/nonexistent/libpython.so",   # would fail if consulted
               PYTHONPATH="/nonexistent")                                 # must be ignored
    proc = subprocess.run([str(host), str(library), str(resources), "1", "6"],
                          capture_output=True, text=True, timeout=120, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    info = json.loads(report.read_text())
    python_home = (resources / "python").resolve()
    assert Path(info["prefix"]).resolve() == python_home
    if sys.platform.startswith("linux"):
        assert info["libpython"], "no libpython mapped"
        assert all(Path(p).resolve().is_relative_to(python_home) for p in info["libpython"]), info["libpython"]
    assert Path(info["numpy"]).resolve().is_relative_to(python_home)
    assert Path(info["pythonfmu3"]).resolve().is_relative_to(resources.resolve())
    assert tuple(info["version"]) == sys.version_info[:2]
