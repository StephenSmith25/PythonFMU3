"""Minimal ctypes FMI 3 co-simulation driver used by test_wrapper_ctypes.py.

usage: python fmi3_ctypes_driver.py <scenario> <extracted_fmu_dir>
"""
import ctypes as C
import sys
from pathlib import Path

scenario, fmu_dir = sys.argv[1], Path(sys.argv[2])
lib_path = next(p for p in (fmu_dir / "binaries").rglob("*.so") if "pythonfmu-backend" not in p.name)
lib = C.CDLL(str(lib_path))

LOGCB = C.CFUNCTYPE(None, C.c_void_p, C.c_int, C.c_char_p, C.c_char_p)
logs = []
@LOGCB
def logger(env, status, category, message):
    logs.append((status, (category or b"").decode(), message.decode()))

inst_fn = lib.fmi3InstantiateCoSimulation
inst_fn.restype = C.c_void_p
inst_fn.argtypes = [C.c_char_p, C.c_char_p, C.c_char_p, C.c_bool, C.c_bool, C.c_bool, C.c_bool,
                    C.c_void_p, C.c_size_t, C.c_void_p, LOGCB, C.c_void_p]
lib.fmi3FreeInstance.argtypes = [C.c_void_p]
for name in ["fmi3EnterInitializationMode"]:
    getattr(lib, name).argtypes = [C.c_void_p, C.c_bool, C.c_double, C.c_double, C.c_bool, C.c_double]
for name in ["fmi3ExitInitializationMode", "fmi3Terminate", "fmi3Reset"]:
    getattr(lib, name).argtypes = [C.c_void_p]
lib.fmi3DoStep.argtypes = [C.c_void_p, C.c_double, C.c_double, C.c_bool,
                           C.POINTER(C.c_bool), C.POINTER(C.c_bool), C.POINTER(C.c_bool), C.POINTER(C.c_double)]
for t, ct in [("Float64", C.c_double), ("Int32", C.c_int32), ("Boolean", C.c_bool), ("String", C.c_char_p)]:
    for op in ("Get", "Set"):
        getattr(lib, f"fmi3{op}{t}").argtypes = [C.c_void_p, C.POINTER(C.c_uint32), C.c_size_t, C.POINTER(ct), C.c_size_t]
lib.fmi3GetFMUState.argtypes = [C.c_void_p, C.POINTER(C.c_void_p)]
lib.fmi3SetFMUState.argtypes = [C.c_void_p, C.c_void_p]
lib.fmi3FreeFMUState.argtypes = [C.c_void_p, C.POINTER(C.c_void_p)]

def vrs(*v):
    return (C.c_uint32 * len(v))(*v)

def instantiate(logcb=logger, resources=None):
    res = str(fmu_dir / "resources") if resources is None else resources
    return inst_fn(b"inst", b"", res.encode(), False, True, False, False, None, 0, None, logcb, None)

def step(c, t, dt):
    ehn, term, early, last = C.c_bool(True), C.c_bool(True), C.c_bool(True), C.c_double(-1)
    st = lib.fmi3DoStep(c, t, dt, True, C.byref(ehn), C.byref(term), C.byref(early), C.byref(last))
    return st, ehn.value, term.value, early.value, last.value

# value references for tests/slaves/pythonslave.py
VR_INTPARAM, VR_REALIN, VR_BOOLPARAM, VR_STRPARAM, VR_REALOUT = 1, 2, 3, 4, 6

if scenario == "basic":
    c = instantiate()
    assert c
    assert lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0) == 0
    assert lib.fmi3ExitInitializationMode(c) == 0
    st, ehn, term, early, last = step(c, 0.0, 0.5)
    assert st == 0 and (ehn, term, early) == (False, False, False), (st, ehn, term, early)
    assert abs(last - 0.5) < 1e-12, last
    out = (C.c_double * 1)()
    assert lib.fmi3GetFloat64(c, vrs(VR_REALOUT), 1, out, 1) == 0
    assert out[0] == 0.5, out[0]
    iv = (C.c_int32 * 1)(7)
    assert lib.fmi3SetInt32(c, vrs(VR_INTPARAM), 1, iv, 1) == 0
    iv2 = (C.c_int32 * 1)()
    assert lib.fmi3GetInt32(c, vrs(VR_INTPARAM), 1, iv2, 1) == 0 and iv2[0] == 7
    sv = (C.c_char_p * 1)(b"cat")
    assert lib.fmi3SetString(c, vrs(VR_STRPARAM), 1, sv, 1) == 0
    sv2 = (C.c_char_p * 1)()
    assert lib.fmi3GetString(c, vrs(VR_STRPARAM), 1, sv2, 1) == 0 and sv2[0] == b"cat"
    bv = (C.c_bool * 1)(True)
    assert lib.fmi3SetBoolean(c, vrs(VR_BOOLPARAM), 1, bv, 1) == 0
    bv2 = (C.c_bool * 1)()
    assert lib.fmi3GetBoolean(c, vrs(VR_BOOLPARAM), 1, bv2, 1) == 0 and bv2[0]
    # FMU state round-trip, including overwriting an existing state
    state = C.c_void_p()
    assert lib.fmi3GetFMUState(c, C.byref(state)) == 0 and state.value
    step(c, 0.5, 0.5)
    assert lib.fmi3GetFMUState(c, C.byref(state)) == 0   # overwrite (old state must be released)
    assert lib.fmi3SetFMUState(c, state) == 0
    assert lib.fmi3FreeFMUState(c, C.byref(state)) == 0
    assert lib.fmi3Reset(c) == 0
    assert lib.fmi3Terminate(c) == 0
    lib.fmi3FreeInstance(c)
    print("OK basic")

elif scenario == "bad_vr_type":
    # Asking Float64 for an Int32 variable raises TypeError in Python -> error status, no crash
    c = instantiate()
    out = (C.c_double * 1)()
    st = lib.fmi3GetFloat64(c, vrs(VR_INTPARAM), 1, out, 1)
    assert st in (3, 4), st
    assert any("TypeError" in m for _, _, m in logs), logs
    lib.fmi3FreeInstance(c)   # previously: double Py_DECREF after an exception
    print("OK bad_vr_type", "traceback logged:", any("Traceback" in m for _, _, m in logs))

elif scenario == "too_few_values":
    # nValues larger than what Python returns -> was an out-of-bounds read
    c = instantiate()
    out = (C.c_double * 5)()
    st = lib.fmi3GetFloat64(c, vrs(VR_REALOUT), 1, out, 5)
    assert st != 0, st
    lib.fmi3FreeInstance(c)
    print("OK too_few_values", logs[-1][2][:80])

elif scenario == "exception_in_step":
    c = instantiate()
    lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0)
    lib.fmi3ExitInitializationMode(c)
    st = step(c, 0.0, 0.1)[0]
    assert st == 4, st  # fatal
    assert any("RuntimeError" in m for _, _, m in logs), logs
    lib.fmi3FreeInstance(c)
    print("OK exception_in_step")

elif scenario == "null_logger":
    c = inst_fn(b"inst", b"", str(fmu_dir / "resources").encode(), False, True, False, False,
                None, 0, None, C.cast(None, LOGCB), None)
    assert c
    out = (C.c_double * 5)()
    lib.fmi3GetFloat64(c, vrs(VR_REALOUT), 1, out, 5)  # error path logs -> must not call NULL
    lib.fmi3FreeInstance(c)
    print("OK null_logger")

elif scenario == "bad_resources":
    c = instantiate(resources="/does/not/exist")
    assert not c
    print("OK bad_resources", logs[-1][2][:60] if logs else "")

elif scenario == "uri_resources":
    c = instantiate(resources="file://" + str(fmu_dir / "resources").replace(" ", "%20") + "/")
    assert c
    lib.fmi3FreeInstance(c)
    print("OK uri_resources")

elif scenario == "version_and_logging":
    lib.fmi3GetVersion.restype = C.c_char_p
    assert lib.fmi3GetVersion() == b"3.0", lib.fmi3GetVersion()
    c = instantiate()
    lib.fmi3SetDebugLogging.argtypes = [C.c_void_p, C.c_bool, C.c_size_t, C.POINTER(C.c_char_p)]
    assert lib.fmi3SetDebugLogging(c, True, 0, None) == 0
    cats = (C.c_char_p * 1)(b"logStatusError")
    assert lib.fmi3SetDebugLogging(c, True, 1, cats) == 0
    assert lib.fmi3SetDebugLogging(c, False, 0, None) == 0
    lib.fmi3FreeInstance(c)
    print("OK version_and_logging")

elif scenario == "serialize_state":
    # Serialise a state, run on, then restore it from the bytes alone
    c = instantiate()
    lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0)
    lib.fmi3ExitInitializationMode(c)
    step(c, 0.0, 0.5)
    out = (C.c_double * 1)()
    lib.fmi3GetFloat64(c, vrs(VR_REALOUT), 1, out, 1)
    saved = out[0]
    state = C.c_void_p()
    assert lib.fmi3GetFMUState(c, C.byref(state)) == 0 and state.value
    size = C.c_size_t()
    lib.fmi3SerializedFMUStateSize.argtypes = [C.c_void_p, C.c_void_p, C.POINTER(C.c_size_t)]
    assert lib.fmi3SerializedFMUStateSize(c, state, C.byref(size)) == 0 and size.value > 0
    buf = (C.c_ubyte * size.value)()
    lib.fmi3SerializeFMUState.argtypes = [C.c_void_p, C.c_void_p, C.POINTER(C.c_ubyte), C.c_size_t]
    assert lib.fmi3SerializeFMUState(c, state, buf, size.value) == 0
    assert lib.fmi3FreeFMUState(c, C.byref(state)) == 0
    step(c, 0.5, 0.5)
    lib.fmi3GetFloat64(c, vrs(VR_REALOUT), 1, out, 1)
    assert out[0] != saved, (out[0], saved)
    restored = C.c_void_p()
    lib.fmi3DeserializeFMUState.argtypes = [C.c_void_p, C.POINTER(C.c_ubyte), C.c_size_t, C.POINTER(C.c_void_p)]
    assert lib.fmi3DeserializeFMUState(c, buf, size.value, C.byref(restored)) == 0 and restored.value
    assert lib.fmi3SetFMUState(c, restored) == 0
    lib.fmi3GetFloat64(c, vrs(VR_REALOUT), 1, out, 1)
    assert out[0] == saved, (out[0], saved)
    assert lib.fmi3FreeFMUState(c, C.byref(restored)) == 0
    # A truncated byte buffer is an error, not a crash
    junk = C.c_void_p()
    st = lib.fmi3DeserializeFMUState(c, buf, max(size.value // 2, 1), C.byref(junk))
    assert st != 0, st
    lib.fmi3FreeInstance(c)
    print("OK serialize_state")

elif scenario == "int64":
    # tests/slaves/pythonslave_int64.py: time 0, i64 1, u64 2, doubled 3
    for op in ("Get", "Set"):
        getattr(lib, f"fmi3{op}Int64").argtypes = [C.c_void_p, C.POINTER(C.c_uint32), C.c_size_t, C.POINTER(C.c_int64), C.c_size_t]
        getattr(lib, f"fmi3{op}UInt64").argtypes = [C.c_void_p, C.POINTER(C.c_uint32), C.c_size_t, C.POINTER(C.c_uint64), C.c_size_t]
    c = instantiate()
    lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0)
    i = (C.c_int64 * 1)()
    assert lib.fmi3GetInt64(c, vrs(1), 1, i, 1) == 0 and i[0] == -5, i[0]
    u = (C.c_uint64 * 1)()
    assert lib.fmi3GetUInt64(c, vrs(2), 1, u, 1) == 0 and u[0] == 7, u[0]
    big = -(2 ** 62)                      # beyond 32 bits, so a truncating path fails
    assert lib.fmi3SetInt64(c, vrs(1), 1, (C.c_int64 * 1)(big), 1) == 0
    assert lib.fmi3SetUInt64(c, vrs(2), 1, (C.c_uint64 * 1)(2 ** 63 + 1), 1) == 0
    lib.fmi3ExitInitializationMode(c)
    step(c, 0.0, 0.1)
    two = (C.c_int64 * 2)()
    assert lib.fmi3GetInt64(c, vrs(1, 3), 2, two, 2) == 0
    assert (two[0], two[1]) == (big, 2 * big), tuple(two)
    assert lib.fmi3GetUInt64(c, vrs(2), 1, u, 1) == 0 and u[0] == 2 ** 63 + 1, u[0]
    lib.fmi3FreeInstance(c)
    print("OK int64")

elif scenario == "enumeration":
    # tests/slaves/pythonslave_enum.py: time 0, mode 1, power 2. FMI 3 reads and writes
    # Enumeration variables through the Int64 functions.
    for op in ("Get", "Set"):
        getattr(lib, f"fmi3{op}Int64").argtypes = [C.c_void_p, C.POINTER(C.c_uint32), C.c_size_t, C.POINTER(C.c_int64), C.c_size_t]
    c = instantiate()
    lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0)
    lib.fmi3ExitInitializationMode(c)
    mode = (C.c_int64 * 1)()
    assert lib.fmi3GetInt64(c, vrs(1), 1, mode, 1) == 0 and mode[0] == 1, mode[0]
    out = (C.c_double * 1)()
    for value, power in [(2, 1000.0), (3, -500.0), (1, 0.0)]:
        assert lib.fmi3SetInt64(c, vrs(1), 1, (C.c_int64 * 1)(value), 1) == 0
        step(c, 0.0, 0.1)
        assert lib.fmi3GetFloat64(c, vrs(2), 1, out, 1) == 0 and out[0] == power, (value, out[0])
    # a value outside the enumeration is an error status, not a crash
    st = lib.fmi3SetInt64(c, vrs(1), 1, (C.c_int64 * 1)(7), 1)
    assert st != 0, st
    assert any("ValueError" in m for _, _, m in logs), logs
    lib.fmi3FreeInstance(c)
    print("OK enumeration")

elif scenario == "model_exchange":
    # tests/slaves/pythonslaveMX.py (Dahlquist, dx/dt = -k x): time 0, x 1, derx 2, k 3
    me = lib.fmi3InstantiateModelExchange
    me.restype = C.c_void_p
    me.argtypes = [C.c_char_p, C.c_char_p, C.c_char_p, C.c_bool, C.c_bool, C.c_void_p, LOGCB]
    c = me(b"me", b"", str(fmu_dir / "resources").encode(), False, True, None, logger)
    assert c, logs
    assert lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0) == 0
    assert lib.fmi3ExitInitializationMode(c) == 0
    n = C.c_size_t()
    lib.fmi3GetNumberOfContinuousStates.argtypes = [C.c_void_p, C.POINTER(C.c_size_t)]
    lib.fmi3GetNumberOfEventIndicators.argtypes = [C.c_void_p, C.POINTER(C.c_size_t)]
    assert lib.fmi3GetNumberOfContinuousStates(c, C.byref(n)) == 0 and n.value == 1, n.value
    assert lib.fmi3GetNumberOfEventIndicators(c, C.byref(n)) == 0 and n.value == 0, n.value
    flags = [C.c_bool() for _ in range(5)]
    t_next = C.c_double()
    lib.fmi3UpdateDiscreteStates.argtypes = [C.c_void_p] + [C.POINTER(C.c_bool)] * 5 + [C.POINTER(C.c_double)]
    assert lib.fmi3UpdateDiscreteStates(c, *[C.byref(f) for f in flags], C.byref(t_next)) == 0
    assert not any(f.value for f in flags), [f.value for f in flags]
    lib.fmi3EnterContinuousTimeMode.argtypes = [C.c_void_p]
    assert lib.fmi3EnterContinuousTimeMode(c) == 0
    arr = C.c_double * 1
    for name in ("GetContinuousStates", "GetContinuousStateDerivatives", "GetNominalsOfContinuousStates",
                 "GetEventIndicators", "SetContinuousStates"):
        getattr(lib, f"fmi3{name}").argtypes = [C.c_void_p, C.POINTER(C.c_double), C.c_size_t]
    x, dx, nom = arr(), arr(), arr()
    assert lib.fmi3GetContinuousStates(c, x, 1) == 0 and x[0] == 1.0, x[0]
    assert lib.fmi3GetContinuousStateDerivatives(c, dx, 1) == 0 and dx[0] == -1.0, dx[0]
    assert lib.fmi3GetNominalsOfContinuousStates(c, nom, 1) == 0 and nom[0] == 1.0, nom[0]
    assert lib.fmi3GetEventIndicators(c, None, 0) == 0
    # one explicit Euler step, as an importer's solver would do it
    lib.fmi3SetTime.argtypes = [C.c_void_p, C.c_double]
    assert lib.fmi3SetTime(c, 0.1) == 0
    assert lib.fmi3SetContinuousStates(c, arr(x[0] + 0.1 * dx[0]), 1) == 0
    assert lib.fmi3GetContinuousStateDerivatives(c, dx, 1) == 0 and abs(dx[0] + 0.9) < 1e-12, dx[0]
    enter, term = C.c_bool(True), C.c_bool(True)
    lib.fmi3CompletedIntegratorStep.argtypes = [C.c_void_p, C.c_bool, C.POINTER(C.c_bool), C.POINTER(C.c_bool)]
    assert lib.fmi3CompletedIntegratorStep(c, True, C.byref(enter), C.byref(term)) == 0
    assert (enter.value, term.value) == (False, False)
    lib.fmi3EnterEventMode.argtypes = [C.c_void_p]
    assert lib.fmi3EnterEventMode(c) == 0
    # a wrong state count is an error, not an out-of-bounds write
    two = (C.c_double * 2)()
    assert lib.fmi3GetContinuousStates(c, two, 2) != 0
    assert lib.fmi3Terminate(c) == 0
    lib.fmi3FreeInstance(c)
    print("OK model_exchange")

elif scenario == "not_implemented":
    # Unsupported FMI functions must return fmi3Error and log; before, they threw out of the
    # library and std::terminate killed the importer's process.
    names = ["GetFloat32", "SetFloat32", "GetInt8", "SetInt8", "GetInt16", "SetInt16",
             "GetUInt8", "SetUInt8", "GetUInt16", "SetUInt16", "GetUInt32", "SetUInt32",
             "GetClock", "SetClock", "GetBinary", "SetBinary",
             "GetNumberOfVariableDependencies", "GetVariableDependencies",
             "GetDirectionalDerivative", "GetAdjointDerivative", "GetOutputDerivatives",
             "GetIntervalDecimal", "GetIntervalFraction", "GetShiftDecimal", "GetShiftFraction",
             "SetIntervalDecimal", "SetIntervalFraction", "SetShiftDecimal", "SetShiftFraction",
             "EvaluateDiscreteStates", "ActivateModelPartition"]
    c = instantiate()
    for name in names:
        fn = getattr(lib, f"fmi3{name}")
        fn.argtypes = [C.c_void_p] * 10      # none of these read their arguments
        before = len(logs)
        st = fn(c, *([None] * 9))
        assert st == 3, (name, st)           # fmi3Error
        assert len(logs) > before, f"{name} logged nothing"
    lib.fmi3FreeInstance(c)
    print("OK not_implemented", len(names))

elif scenario in ("faulty", "faulty_returns", "logging"):
    # tests/slaves/pythonslave_faulty.py picks its failure from PYTHONFMU3_FAULT, read in
    # this same process. VRs: time 0, x 1, derx 2, i 3, i64 4, u64 5, b 6, s 7
    import os
    ERROR, FATAL = 3, 4
    me_fn = lib.fmi3InstantiateModelExchange
    me_fn.restype = C.c_void_p
    me_fn.argtypes = [C.c_char_p, C.c_char_p, C.c_char_p, C.c_bool, C.c_bool, C.c_void_p, LOGCB]
    for t, ct in [("Int64", C.c_int64), ("UInt64", C.c_uint64)]:
        for op in ("Get", "Set"):
            getattr(lib, f"fmi3{op}{t}").argtypes = [C.c_void_p, C.POINTER(C.c_uint32), C.c_size_t, C.POINTER(ct), C.c_size_t]
    for name in ("GetContinuousStates", "GetContinuousStateDerivatives", "GetNominalsOfContinuousStates",
                 "GetEventIndicators", "SetContinuousStates"):
        getattr(lib, f"fmi3{name}").argtypes = [C.c_void_p, C.POINTER(C.c_double), C.c_size_t]
    lib.fmi3GetNumberOfContinuousStates.argtypes = [C.c_void_p, C.POINTER(C.c_size_t)]
    lib.fmi3GetNumberOfEventIndicators.argtypes = [C.c_void_p, C.POINTER(C.c_size_t)]
    lib.fmi3SetTime.argtypes = [C.c_void_p, C.c_double]
    lib.fmi3UpdateDiscreteStates.argtypes = [C.c_void_p] + [C.POINTER(C.c_bool)] * 5 + [C.POINTER(C.c_double)]
    lib.fmi3SerializedFMUStateSize.argtypes = [C.c_void_p, C.c_void_p, C.POINTER(C.c_size_t)]
    lib.fmi3SerializeFMUState.argtypes = [C.c_void_p, C.c_void_p, C.POINTER(C.c_ubyte), C.c_size_t]
    lib.fmi3DeserializeFMUState.argtypes = [C.c_void_p, C.POINTER(C.c_ubyte), C.c_size_t, C.POINTER(C.c_void_p)]

    def fresh(model_exchange=False, init=True):
        os.environ.pop("PYTHONFMU3_FAULT", None)
        logs.clear()
        if model_exchange:
            c = me_fn(b"me", b"", str(fmu_dir / "resources").encode(), False, True, None, logger)
        else:
            c = instantiate()
        assert c, logs
        if init:
            assert lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0) == 0
            assert lib.fmi3ExitInitializationMode(c) == 0
        return c

    def expect_failure(fault, call, c, statuses=(ERROR, FATAL), text=None):
        os.environ["PYTHONFMU3_FAULT"] = fault
        logs.clear()
        st = call(c)
        os.environ.pop("PYTHONFMU3_FAULT", None)
        assert st in statuses, (fault, st, logs)
        text = text or f"injected failure in {fault}"
        assert any(text in m for _, _, m in logs), (fault, logs)
        lib.fmi3FreeInstance(c)

    d1, i1, l1, u1, b1, s1 = (C.c_double * 1)(), (C.c_int32 * 1)(), (C.c_int64 * 1)(), (C.c_uint64 * 1)(), (C.c_bool * 1)(), (C.c_char_p * 1)(b"v")
    flags = [C.c_bool() for _ in range(5)]
    t_next = C.c_double()
    n = C.c_size_t()

    def update(c):
        return lib.fmi3UpdateDiscreteStates(c, *[C.byref(f) for f in flags], C.byref(t_next))

    def get_state(c):
        state = C.c_void_p()
        os.environ.pop("PYTHONFMU3_FAULT", None)
        assert lib.fmi3GetFMUState(c, C.byref(state)) == 0
        return state

    if scenario == "faulty":
        cs_calls = {
            "get_float64": lambda c: lib.fmi3GetFloat64(c, vrs(1), 1, d1, 1),
            "get_int32": lambda c: lib.fmi3GetInt32(c, vrs(3), 1, i1, 1),
            "get_int64": lambda c: lib.fmi3GetInt64(c, vrs(4), 1, l1, 1),
            "get_uint64": lambda c: lib.fmi3GetUInt64(c, vrs(5), 1, u1, 1),
            "get_boolean": lambda c: lib.fmi3GetBoolean(c, vrs(6), 1, b1, 1),
            "get_string": lambda c: lib.fmi3GetString(c, vrs(7), 1, s1, 1),
            "set_float64": lambda c: lib.fmi3SetFloat64(c, vrs(1), 1, d1, 1),
            "set_int32": lambda c: lib.fmi3SetInt32(c, vrs(3), 1, i1, 1),
            "set_int64": lambda c: lib.fmi3SetInt64(c, vrs(4), 1, l1, 1),
            "set_uint64": lambda c: lib.fmi3SetUInt64(c, vrs(5), 1, u1, 1),
            "set_boolean": lambda c: lib.fmi3SetBoolean(c, vrs(6), 1, b1, 1),
            "set_string": lambda c: lib.fmi3SetString(c, vrs(7), 1, s1, 1),
            "do_step": lambda c: step(c, 0.0, 0.1)[0],
            "terminate": lambda c: lib.fmi3Terminate(c),
            "_get_fmu_state": lambda c: lib.fmi3GetFMUState(c, C.byref(C.c_void_p())),
        }
        for fault, call in cs_calls.items():
            expect_failure(fault, call, fresh())
        # failing during initialisation
        expect_failure("enter_initialization_mode",
                       lambda c: lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0), fresh(init=False))
        c = fresh(init=False)
        assert lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0) == 0
        expect_failure("exit_initialization_mode", lambda c: lib.fmi3ExitInitializationMode(c), c)
        # state functions need a valid state first
        c = fresh()
        state = get_state(c)
        expect_failure("_set_fmu_state", lambda c: lib.fmi3SetFMUState(c, state), c)
        for fault, call in [
            ("_fmu_state_to_bytes", lambda c, s: lib.fmi3SerializedFMUStateSize(c, s, C.byref(n))),
            ("_fmu_state_to_bytes", lambda c, s: lib.fmi3SerializeFMUState(c, s, (C.c_ubyte * 64)(), 64)),
        ]:
            c = fresh()
            s = get_state(c)
            expect_failure(fault, lambda c: call(c, s), c)
        c = fresh()
        expect_failure("_fmu_state_from_bytes",
                       lambda c: lib.fmi3DeserializeFMUState(c, (C.c_ubyte * 2)(*b"{}"), 2, C.byref(C.c_void_p())), c)
        # Model Exchange callbacks
        me_calls = {
            "get_continuous_states": lambda c: lib.fmi3GetContinuousStates(c, d1, 1),
            "get_continuous_state_derivatives": lambda c: lib.fmi3GetContinuousStateDerivatives(c, d1, 1),
            "set_continuous_states": lambda c: lib.fmi3SetContinuousStates(c, d1, 1),
            "get_nominals_of_continuous_states": lambda c: lib.fmi3GetNominalsOfContinuousStates(c, d1, 1),
            "get_event_indicators": lambda c: lib.fmi3GetEventIndicators(c, None, 0),
            "get_number_of_continuous_states": lambda c: lib.fmi3GetNumberOfContinuousStates(c, C.byref(n)),
            "get_number_of_event_indicators": lambda c: lib.fmi3GetNumberOfEventIndicators(c, C.byref(n)),
            "set_time": lambda c: lib.fmi3SetTime(c, 0.5),
            "update_discrete_states": update,
        }
        for fault, call in me_calls.items():
            expect_failure(fault, call, fresh(model_exchange=True))
        print("OK faulty", len(cs_calls) + len(me_calls) + 6)

    elif scenario == "faulty_returns":
        # unusual but legal return values
        c = fresh()
        os.environ["PYTHONFMU3_FAULT"] = "step_warning"
        st, ehn, term, early, last = step(c, 0.0, 0.1)
        assert st == 1 and last == 0.0, (st, last)          # fmi3Warning, step not completed
        lib.fmi3FreeInstance(c)
        c = fresh(model_exchange=True)
        os.environ["PYTHONFMU3_FAULT"] = "next_event"
        assert update(c) == 0 and flags[4].value and t_next.value == 2.5, (flags[4].value, t_next.value)
        lib.fmi3FreeInstance(c)
        # and invalid ones: error status and a message, never a crash
        c = fresh()
        expect_failure("step_bad_status", lambda c: step(c, 0.0, 0.1)[0], c, text="[do_step] status")
        expect_failure("bad_list", lambda c: lib.fmi3GetEventIndicators(c, None, 0),
                       fresh(model_exchange=True), text="must return a list")
        expect_failure("bad_next_event", update, fresh(model_exchange=True), text="nextEventTime")
        c = fresh()
        s = get_state(c)
        expect_failure("not_bytes", lambda c: lib.fmi3SerializedFMUStateSize(c, s, C.byref(n)), c,
                       text="must return bytes")
        c = fresh()
        s = get_state(c)
        expect_failure("not_bytes", lambda c: lib.fmi3SerializeFMUState(c, s, (C.c_ubyte * 64)(), 64), c,
                       text="must return bytes")
        # a buffer smaller than fmi3SerializedFMUStateSize said is an error, not an overflow
        c = fresh()
        s = get_state(c)
        assert lib.fmi3SerializedFMUStateSize(c, s, C.byref(n)) == 0 and n.value > 4
        logs.clear()
        assert lib.fmi3SerializeFMUState(c, s, (C.c_ubyte * 4)(), 4) == ERROR
        assert any("buffer is smaller" in m for _, _, m in logs), logs
        lib.fmi3FreeInstance(c)
        print("OK faulty_returns")

    else:  # logging
        os.environ["PYTHONFMU3_FAULT"] = "log"
        logs.clear()
        c = instantiate()
        assert c
        lib.fmi3SetDebugLogging.argtypes = [C.c_void_p, C.c_bool, C.c_size_t, C.POINTER(C.c_char_p)]
        # messages logged in the model's constructor arrive with the first call that flushes them
        lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0)
        lib.fmi3ExitInitializationMode(c)
        logs.clear()
        assert step(c, 0.0, 0.1)[0] == 0
        got = {(s, cat, m) for s, cat, m in logs}
        assert (0, "logStatusOk", "do_step: info") in got or (0, "logAll", "do_step: info") in got, got
        assert any(s == 1 and m == "do_step: warning" and cat == "logStatusWarning" for s, cat, m in got), got
        assert any(cat == "logCustom" and m == "do_step: custom" for s, cat, m in got), got
        assert any(m == "do_step: non-ascii °C ✓" for _, _, m in got), got
        assert any(m == "do_step: debug" for _, _, m in got), got      # loggingOn=True at instantiation
        # with debug logging switched off, debug messages are dropped and the rest still arrive
        assert lib.fmi3SetDebugLogging(c, False, 0, None) == 0
        logs.clear()
        step(c, 0.1, 0.1)
        msgs = [m for _, _, m in logs]
        assert "do_step: debug" not in msgs and "do_step: warning" in msgs, msgs
        lib.fmi3FreeInstance(c)
        os.environ.pop("PYTHONFMU3_FAULT", None)
        print("OK logging")

elif scenario == "float64_arrays":
    # tests/slaves/pythonslave_float64_arrays.py: time 0, a 1 (4), s 2, c 3 (3, custom
    # accessors), c_was_list 4, m 5 (2x3). Arrays take the wrapper's bytes fast path.
    import math
    import struct
    c = instantiate()
    assert lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0) == 0

    def bits(xs):
        return [struct.pack("<d", x) for x in xs]

    special = [float("nan"), float("inf"), -0.0, 5e-324]          # must survive bit for bit
    a_vals, s_val, c_vals = special, -1.25, [1.5, 2.5, 3.5]
    m_vals = [11.0, 12.0, 13.0, 21.0, 22.0, 23.0]
    values = a_vals + [s_val] + c_vals + m_vals
    buf = (C.c_double * len(values))(*values)
    assert lib.fmi3SetFloat64(c, vrs(1, 2, 3, 5), 4, buf, len(values)) == 0, logs
    # read back in a different order, mixing scalar, fast-path and custom arrays
    out = (C.c_double * 14)()
    assert lib.fmi3GetFloat64(c, vrs(5, 3, 2, 1), 4, out, 14) == 0, logs
    assert bits(out[0:6]) == bits(m_vals), list(out[0:6])
    assert list(out[6:9]) == c_vals and out[9] == s_val, list(out)
    assert bits(out[10:14]) == bits(a_vals), list(out[10:14])
    assert math.isnan(out[10]) and math.copysign(1.0, out[12]) == -1.0
    # the custom setter still receives a plain list
    flag = (C.c_bool * 1)()
    assert lib.fmi3GetBoolean(c, vrs(4), 1, flag, 1) == 0 and flag[0], "custom setter got a non-list"
    # a single array, and a scalar alone (which keeps the list path)
    one = (C.c_double * 4)()
    assert lib.fmi3GetFloat64(c, vrs(1), 1, one, 4) == 0 and bits(one) == bits(a_vals)
    sc = (C.c_double * 1)()
    assert lib.fmi3GetFloat64(c, vrs(2), 1, sc, 1) == 0 and sc[0] == s_val
    # asking for more values than the variables hold is an error, not an overread
    big = (C.c_double * 10)()
    logs.clear()
    st = lib.fmi3GetFloat64(c, vrs(1), 1, big, 10)
    assert st != 0 and any("were requested" in m for _, _, m in logs), (st, logs)
    # a non-Float64 variable in the request keeps the usual TypeError
    logs.clear()
    st = lib.fmi3GetFloat64(c, vrs(1, 4), 2, big, 5)
    assert st != 0 and any("not of type Float64" in m for _, _, m in logs), (st, logs)
    lib.fmi3FreeInstance(c)
    print("OK float64_arrays")

elif scenario in ("bouncing_ball_cs", "bouncing_ball_me"):
    # examples/bouncingBall*.py, old or declared style: prints the trajectory of ball.h, ball.v
    import xml.etree.ElementTree as ET
    md = ET.parse(fmu_dir / "modelDescription.xml").getroot()
    vr = {v.get("name"): int(v.get("valueReference")) for v in md.find("ModelVariables")}
    hv = vrs(vr["ball.h"], vr["ball.v"])
    out = (C.c_double * 2)()
    rows = []
    if scenario == "bouncing_ball_cs":
        c = instantiate()
        assert c, logs
        assert lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0) == 0
        assert lib.fmi3ExitInitializationMode(c) == 0
        t, dt = 0.0, 0.01
        for _ in range(300):
            assert step(c, t, dt)[0] == 0, logs
            t += dt
            assert lib.fmi3GetFloat64(c, hv, 2, out, 2) == 0
            rows.append((t, out[0], out[1]))
    else:
        me = lib.fmi3InstantiateModelExchange
        me.restype = C.c_void_p
        me.argtypes = [C.c_char_p, C.c_char_p, C.c_char_p, C.c_bool, C.c_bool, C.c_void_p, LOGCB]
        c = me(b"me", b"", str(fmu_dir / "resources").encode(), False, True, None, logger)
        assert c, logs
        for name in ("GetContinuousStates", "GetContinuousStateDerivatives", "GetEventIndicators",
                     "SetContinuousStates"):
            getattr(lib, f"fmi3{name}").argtypes = [C.c_void_p, C.POINTER(C.c_double), C.c_size_t]
        lib.fmi3SetTime.argtypes = [C.c_void_p, C.c_double]
        lib.fmi3UpdateDiscreteStates.argtypes = [C.c_void_p] + [C.POINTER(C.c_bool)] * 5 + [C.POINTER(C.c_double)]
        lib.fmi3EnterContinuousTimeMode.argtypes = [C.c_void_p]
        lib.fmi3EnterEventMode.argtypes = [C.c_void_p]
        flags = [C.c_bool() for _ in range(5)]
        t_next = C.c_double()
        assert lib.fmi3EnterInitializationMode(c, False, 0, 0, False, 0) == 0
        assert lib.fmi3ExitInitializationMode(c) == 0
        assert lib.fmi3UpdateDiscreteStates(c, *[C.byref(f) for f in flags], C.byref(t_next)) == 0
        assert lib.fmi3EnterContinuousTimeMode(c) == 0
        x, dx, z = (C.c_double * 2)(), (C.c_double * 2)(), (C.c_double * 1)()
        assert lib.fmi3GetEventIndicators(c, z, 1) == 0
        z_prev, t, dt, events = z[0], 0.0, 0.001, 0
        for _ in range(3000):
            assert lib.fmi3GetContinuousStates(c, x, 2) == 0
            assert lib.fmi3GetContinuousStateDerivatives(c, dx, 2) == 0
            t += dt
            assert lib.fmi3SetTime(c, t) == 0
            assert lib.fmi3SetContinuousStates(c, (C.c_double * 2)(x[0] + dt * dx[0], x[1] + dt * dx[1]), 2) == 0
            assert lib.fmi3GetEventIndicators(c, z, 1) == 0
            if (z_prev > 0) != (z[0] > 0):
                events += 1
                assert lib.fmi3EnterEventMode(c) == 0
                assert lib.fmi3UpdateDiscreteStates(c, *[C.byref(f) for f in flags], C.byref(t_next)) == 0
                assert lib.fmi3EnterContinuousTimeMode(c) == 0
                assert lib.fmi3GetEventIndicators(c, z, 1) == 0
            z_prev = z[0]
            assert lib.fmi3GetFloat64(c, hv, 2, out, 2) == 0
            rows.append((t, out[0], out[1]))
        assert events >= 3, events
    assert lib.fmi3Terminate(c) == 0
    lib.fmi3FreeInstance(c)
    for row in rows:
        print("ROW %.17g %.17g %.17g" % row)
    print(f"OK {scenario}")

else:
    raise SystemExit(f"unknown scenario {scenario}")
