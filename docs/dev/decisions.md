# Design decisions

Short records of why PythonFMU3 works the way it does. Newest first. Each entry: the
decision, why, and what it rules out. Add one when a PR settles a question someone might
otherwise reopen; mark an entry *Open* while it's undecided.

## 2026-11-28: Float64 arrays cross the boundary as bytes

`fmi3SetFloat64`/`fmi3GetFloat64` pass Float64 arrays as one `bytes` object of native
float64 values (`_set_float64_values` / `_get_float64_values` in `Fmi3SlaveBase`), not as a
list of Python floats. `bytes` rather than the buffer protocol because the wrapper is
built against the stable ABI of Python 3.2 (`Py_LIMITED_API`), and the buffer API only
joined it in 3.11. The fast path applies only when a request holds more values than
variables, and only to arrays with the default accessor; everything else, including a
subclass that overrides `get_float64`/`set_float64`, takes the list path as before.
Measured with `benchmarks/fmi_array_io.py`.

## 2026-11-28: Unsupported FMI functions return `fmi3Error` (PR #54)

FMI 3 functions PythonFMU3 doesn't implement (Float32, Int8/16, UInt8/16/32, Clock,
Binary, interval/shift, variable dependencies, adjoint derivative,
`fmi3EvaluateDiscreteStates`, `fmi3ActivateModelPartition`) log "FMI function not
supported" and return `fmi3Error`. They used to throw a C++ exception out of an
`extern "C"` function, which calls `std::terminate` and kills the importer. Rule: no C++
exception may leave an FMI entry point.

## 2026-11-28: Coverage floors in CI (PRs #54, #55)

The `coverage` job fails below its Python and C++ line floors, set just below the
measured level and raised as coverage goes up, never lowered. Python coverage counts the
copy of the package embedded in FMUs; C++ coverage excludes the vendored
`cppfmu/cppfmu_cs.cpp`, whose defaults `PySlaveInstance` always overrides.

## Open: Python exceptions as `fmi3Fatal` or `fmi3Error`

Every Python exception in a model reaches the importer as `fmi3Fatal`
(`handle_py_exception` throws `cppfmu::FatalError`). Under FMI 3, `fmi3Fatal` means all
instances of the model are unusable, so an importer stops the whole simulation even for a
recoverable error such as an invalid value passed to a setter. `fmi3Error` is probably
right for most of these, but changing it changes behaviour for existing FMUs.

## Open: Tooling out of FMUs

Every FMU embeds the whole top-level package, including `mcp_server.py` and
`notebook.py`, and `test_builder.py::test_zip_content` asserts it. Plan: move tooling to
`pythonfmu3/tools/` and change that test in the same PR.

## Open: Minimum Python version

`requires-python` is `>=3.9`, but CI tests 3.11 to 3.15. Either raise it to `>=3.11` or
add a 3.9 job.
