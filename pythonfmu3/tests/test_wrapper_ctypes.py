"""Exercise the native wrapper directly through ctypes (no fmpy needed).

Each scenario runs in its own interpreter so a crash in the wrapper fails the test
instead of taking down the test session.
"""
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from pythonfmu3.builder import FmuBuilder

pytestmark = pytest.mark.skipif(
    not FmuBuilder.has_binary() or not sys.platform.startswith("linux"),
    reason="needs the compiled wrapper (ctypes driver is Linux-only)",
)

HERE = Path(__file__).parent
DRIVER = HERE / "fmi3_ctypes_driver.py"


def _extract(script: Path, dest: Path) -> Path:
    fmu = FmuBuilder.build_FMU(script, dest=dest)
    target = dest / fmu.stem
    with zipfile.ZipFile(fmu) as z:
        z.extractall(target)
    return target


@pytest.fixture(scope="module")
def python_slave(tmp_path_factory):
    # A space in the path exercises the resource-path handling
    return _extract(HERE / "slaves/pythonslave.py", tmp_path_factory.mktemp("with space"))


@pytest.fixture(scope="module")
def exception_slave(tmp_path_factory):
    return _extract(HERE / "slaves/PythonSlaveWithException.py", tmp_path_factory.mktemp("exc"))


def _run(scenario: str, fmu_dir: Path):
    proc = subprocess.run(
        [sys.executable, str(DRIVER), scenario, str(fmu_dir)],
        capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"OK {scenario}" in proc.stdout


@pytest.mark.parametrize(
    "scenario",
    ["basic", "bad_vr_type", "too_few_values", "null_logger", "bad_resources", "uri_resources"],
)
def test_wrapper(scenario, python_slave):
    _run(scenario, python_slave)


def test_wrapper_exception_in_step(exception_slave):
    _run("exception_in_step", exception_slave)


@pytest.fixture(scope="module")
def int64_slave(tmp_path_factory):
    return _extract(HERE / "slaves/pythonslave_int64.py", tmp_path_factory.mktemp("int64"))


@pytest.fixture(scope="module")
def me_slave(tmp_path_factory):
    return _extract(HERE / "slaves/pythonslaveMX.py", tmp_path_factory.mktemp("me"))


@pytest.mark.parametrize(
    "scenario", ["version_and_logging", "serialize_state", "not_implemented"],
)
def test_wrapper_more(scenario, python_slave):
    _run(scenario, python_slave)


def test_wrapper_int64(int64_slave):
    _run("int64", int64_slave)


def test_wrapper_enumeration(tmp_path):
    _run("enumeration", _extract(HERE / "slaves/pythonslave_enum.py", tmp_path))


@pytest.fixture(scope="module")
def faulty_slave(tmp_path_factory):
    return _extract(HERE / "slaves/pythonslave_faulty.py", tmp_path_factory.mktemp("faulty"))


@pytest.mark.parametrize("scenario", ["faulty", "faulty_returns", "logging"])
def test_wrapper_error_paths_and_logging(scenario, faulty_slave):
    """A failing or misbehaving model gives an error status and a log message, never a crash;
    and the model's log messages reach the importer with their status and category."""
    _run(scenario, faulty_slave)


def test_wrapper_float64_arrays(tmp_path):
    """Float64 arrays cross the boundary as one block of bytes: values arrive bit for bit
    (NaN, inf, -0.0, denormals), in request order, next to scalars and custom accessors."""
    _run("float64_arrays", _extract(HERE / "slaves/pythonslave_float64_arrays.py", tmp_path))


def test_wrapper_model_exchange(me_slave):
    _run("model_exchange", me_slave)
