"""Cost of fmi3SetFloat64 / fmi3GetFloat64 through the native wrapper, for array and scalar
variables of the pipe CHT example, at several array sizes.

Run from the repository root after building the wrapper for this platform:

    python benchmarks/fmi_array_io.py

Prints the best of 7 repeats, in microseconds per call. Linux and macOS only (it loads the
FMU's shared library with ctypes). Compare before and after a change to the wrapper or to
Fmi3SlaveBase's get/set methods.
"""
import argparse
import ctypes as C
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples" / "pipe_cht")]

from pythonfmu3.builder import FmuBuilder  # noqa: E402
from pipe1d import Pipe1D  # noqa: E402


def load(fmu_dir: Path):
    suffix = ".dylib" if sys.platform == "darwin" else ".so"
    lib = C.CDLL(str(next(p for p in (fmu_dir / "binaries").rglob(f"*{suffix}") if "backend" not in p.name)))
    logcb = C.CFUNCTYPE(None, C.c_void_p, C.c_int, C.c_char_p, C.c_char_p)
    lib.fmi3InstantiateCoSimulation.restype = C.c_void_p
    lib.fmi3InstantiateCoSimulation.argtypes = [C.c_char_p] * 3 + [C.c_bool] * 4 + [
        C.c_void_p, C.c_size_t, C.c_void_p, logcb, C.c_void_p]
    lib.fmi3EnterInitializationMode.argtypes = [C.c_void_p, C.c_bool, C.c_double, C.c_double, C.c_bool, C.c_double]
    lib.fmi3ExitInitializationMode.argtypes = [C.c_void_p]
    lib.fmi3FreeInstance.argtypes = [C.c_void_p]
    lib.fmi3DoStep.argtypes = [C.c_void_p, C.c_double, C.c_double, C.c_bool] + [C.POINTER(C.c_bool)] * 3 + [
        C.POINTER(C.c_double)]
    lib.fmi3GetFloat64.argtypes = lib.fmi3SetFloat64.argtypes = [
        C.c_void_p, C.POINTER(C.c_uint32), C.c_size_t, C.POINTER(C.c_double), C.c_size_t]
    lib.fmi3SetUInt64.argtypes = [C.c_void_p, C.POINTER(C.c_uint32), C.c_size_t, C.POINTER(C.c_uint64), C.c_size_t]
    return lib, logcb(lambda *args: None)


def best_us(call, n):
    times = []
    for _ in range(7):
        start = time.perf_counter()
        for _ in range(n):
            call()
        times.append((time.perf_counter() - start) / n)
    return 1e6 * min(times)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sizes", type=int, nargs="+", default=[1, 10, 100, 1000, 10000])
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp())
    fmu = FmuBuilder.build_FMU(ROOT / "examples" / "pipe_cht" / "pipe1d.py", dest=tmp)
    with zipfile.ZipFile(fmu) as z:
        z.extractall(tmp / "fmu")
    lib, logger = load(tmp / "fmu")
    refs = {v.name: v.value_reference for v in Pipe1D(instance_name="probe").vars.values()}

    def vr(name):
        return (C.c_uint32 * 1)(refs[name])

    print(f"{'N':>6} {'set array':>10} {'get array':>10} {'set scalar':>11} {'get scalar':>11}   (us per call)")
    for n in args.sizes:
        c = lib.fmi3InstantiateCoSimulation(b"bench", b"", str(tmp / "fmu" / "resources").encode(),
                                            False, False, False, False, None, 0, None, logger, None)
        lib.fmi3SetUInt64(c, vr("N"), 1, (C.c_uint64 * 1)(n), 1)
        lib.fmi3EnterInitializationMode(c, False, 0.0, 0.0, False, 0.0)
        lib.fmi3ExitInitializationMode(c)
        flags, last = [C.c_bool() for _ in range(3)], C.c_double()
        lib.fmi3DoStep(c, 0.0, 0.1, True, *[C.byref(f) for f in flags], C.byref(last))
        wall = (C.c_double * n)(*np.linspace(320.0, 340.0, n))
        out, one = (C.c_double * n)(), (C.c_double * 1)()
        calls = 2000 if n <= 1000 else 300
        print(f"{n:>6} {best_us(lambda: lib.fmi3SetFloat64(c, vr('T_wall'), 1, wall, n), calls):>10.2f}"
              f" {best_us(lambda: lib.fmi3GetFloat64(c, vr('T_fluid'), 1, out, n), calls):>10.2f}"
              f" {best_us(lambda: lib.fmi3SetFloat64(c, vr('m_dot'), 1, one, 1), 2000):>11.2f}"
              f" {best_us(lambda: lib.fmi3GetFloat64(c, vr('T_out'), 1, one, 1), 2000):>11.2f}")
        lib.fmi3FreeInstance(c)


if __name__ == "__main__":
    main()
