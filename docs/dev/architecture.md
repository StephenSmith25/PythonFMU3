# How PythonFMU3 works

Two journeys through the code. The **build line** runs once, in Python, when you call
`pythonfmu3 build`: it turns a model class into a zipped FMU. The **run line** runs inside any
FMI importer (FMPy, fmusim, Simulink, STAR-CCM+, ...), every time it uses the FMU: it carries
the importer's C calls back into the model's `do_step`.

```mermaid
flowchart LR
  subgraph build["Build line: pythonfmu3 build, once"]
    direction LR
    B1["1 Your class"] --> B2["2 Variables registered"] --> B3["3 Builder imports it"] --> B4["4 modelDescription.xml"] --> B5["5 Zipped FMU"]
  end
  subgraph run["Run line: inside the importer, every use"]
    direction LR
    R1["6 Importer loads the library"] --> R2["7 Python starts"] --> R3["8 Your class is instantiated"] --> R4["9 Every step"] --> R5["10 Values cross"]
  end
  B5 -. "the .fmu goes to the importer" .-> R1
```

Each station below says what happens, where the code is, and what is worth knowing. Code
references name a function or class, not a line, so they survive edits;
`tests/test_architecture_doc.py` fails if one of them stops existing.

The running example is the PID controller template,
[`studio/templates/pid_controller.py`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/studio/templates/pid_controller.py).

## Build line

### 1. Your class

A model is one class. Inputs, outputs and parameters are declared at class level with
`Input`, `Output` and `Parameter`; `do_step` is the behaviour. Anything else on the class
(the PID's `_integral`) stays private Python state.

- `Fmi3Slave` gives co-simulation; `Fmi3SlaveBase` with `ModelExchange` gives model exchange.
- The type annotation (`float`, `int`, `bool`, `str`, or a numpy array default) picks the FMI type.
- `pythonfmu3 migrate` rewrites older `register_variable` models into this form and checks the
  interface is unchanged.

### 2. Variables registered

When the class is defined,
[`Fmi3SlaveBase.__init_subclass__`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/fmi3slave.py)
gathers the declarations that
[`collect`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/declarations.py)
finds. When an instance is created,
[`Fmi3SlaveBase._register_declaration`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/fmi3slave.py)
turns each into a plain attribute plus a `ModelVariable` with a getter and setter, registered
through
[`Fmi3SlaveBase.register_variable`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/fmi3slave.py)
after `time`.

- The value reference is the registration order: `time` is 0, then the declarations in order.
  Reordering declarations changes value references.
- A declaration defines no `__get__`, so `self.output` is an ordinary attribute in `do_step`.
- Arrays get a getter that flattens the numpy array and a setter that reshapes it back.

### 3. Builder imports it

[`FmuBuilder.build_FMU`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/builder.py)
copies the script and any project files into a temporary folder.
[`get_model_description`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/builder.py)
imports it, picks the class with
[`_find_slave_class`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/builder.py)
and creates one throwaway instance, `dummyInstance`. The model's `__init__` really runs at
build time.

- Candidates are the module's own `Fmi3SlaveBase` subclasses; the one matched by the
  `class X(Fmi3Slave...)` pattern wins a tie. Keep one model class per script.
- Files `__init__` reads must be passed as project files, or the build fails here.

### 4. modelDescription.xml

[`Fmi3SlaveBase.to_xml`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/fmi3slave.py)
turns the live instance into the FMI 3 model description: variables with causality,
variability, units and start values, plus the co-simulation or model-exchange capabilities.

- Start values are read through the getters after `__init__`, not from the source text.
- `variableNamingConvention` is always `structured`, so names like `pipe.htc` are legal.
- Build flags such as `--no-variable-step` set the `CoSimulation` attributes.

### 5. Zipped FMU

[`FmuBuilder.build_FMU`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/builder.py)
writes the zip. No compiler runs: the binaries are prebuilt and only renamed.

| Path in the FMU | What it is |
| --- | --- |
| `resources/<script>.py` | the model |
| `resources/pythonfmu3/` | a copy of the library, so the target needs Python but not PythonFMU3 |
| `resources/slavemodule.txt` | two lines: module name, class name |
| `resources/pythonfmu_libpython.txt` | Linux/macOS: where the building Python's libpython is (from [`_libpython_candidates`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/builder.py)) |
| `binaries/<platform>/<modelIdentifier>.so/.dylib/.dll` | the entry library, renamed to the model |
| `binaries/<platform>/libpythonfmu-backend.*` | Linux/macOS: the Python-dependent backend, not renamed |
| `sources/` | the C++ wrapper source |
| `modelDescription.xml` | from station 4 |

- Third-party packages (numpy, ...) are not bundled: `pythonfmu3 deploy` installs a
  `requirements.txt` or `environment.yml` shipped in `resources/`
  ([`deploy`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/deploy.py)).

## Run line

### 6. Importer loads the library

On Linux and macOS the library the importer opens is a small shim with no link-time
dependency on Python, so any FMI tool can load it. On first instantiation
[`ensureBackendLoaded`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/shim/shim_loader.cpp)
finds libpython (unless the host process already runs Python) and loads the backend. Every
FMI function is forwarded by `fmi3_forwarders.cpp`, generated by
[`generate`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/generate_shim.py)
from the FMI headers; never edit it by hand.

- libpython is searched in
  [`libpythonCandidates`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/shim/shim_loader.cpp)
  order: `PYTHONFMU_PYTHON_LIBRARY`, the hint file from station 5, then common names for
  Python 3.8 to 3.20.
- Windows has no shim: one DLL linked against the version-independent `python3.dll`.

### 7. Python starts

The backend starts the interpreter on a thread of its own, once per process, and finalises it
from the same thread
([`Worker`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/pythonfmu/PyState.hpp)).
If the importer is already Python (FMPy), its interpreter is used.

- `Py_Initialize` and `Py_Finalize` must run on the same thread, and importers may load and
  unload FMUs from different ones; hence the dedicated thread.
- All PythonFMU3 FMUs in one process share one interpreter.

### 8. Your class is instantiated

[`fmi3InstantiateCoSimulation`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/cppfmu/fmi_functions.cpp)
calls
[`CppfmuInstantiateSlave`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/pythonfmu/PySlaveInstance.cpp),
which creates a
[`PySlaveInstance::PySlaveInstance`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/pythonfmu/PySlaveInstance.cpp).
It puts the FMU's `resources/` first on `sys.path`, imports the module named by
[`readSlaveModuleInfo`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/pythonfmu/PySlaveInstance.cpp),
and calls the class with `instance_name` and `resources`.

- Because `resources/` is first on `sys.path`, the bundled `pythonfmu3` is the one imported,
  not an installed one. Rebuild the FMU after changing the library.
- `self.resources` is the folder to read data files from.
- Every Python exception reaches the importer as `fmi3Fatal`, with the traceback in the log
  (see `decisions.md`).

### 9. Every step

[`fmi3DoStep`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/cppfmu/fmi_functions.cpp)
reaches
[`PySlaveInstance::DoStep`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/pythonfmu/PySlaveInstance.cpp),
which takes the GIL and calls `do_step(current_time, step_size)`. `True` means `fmi3OK`,
`False` means `fmi3Discard`; an `Fmi3StepResult` can also ask for event handling or
termination.

- Calls from different threads are safe but never run Python in parallel.
- Messages queued with `self.log()` are flushed to the importer after each call.

### 10. Values cross

[`fmi3GetFloat64`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/cppfmu/fmi_functions.cpp)
reaches
[`PySlaveInstance::GetFloat64`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/pythonfmu-export/src/pythonfmu/PySlaveInstance.cpp),
which calls `get_float64` with value references. Float64 arrays take a fast path,
[`Fmi3SlaveBase._get_float64_values`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/fmi3slave.py),
that passes the whole array as one block of bytes instead of one Python float per element.

- The fast path is used only with the default accessors; overriding `get_float64` turns it off.
- Measure changes here with `benchmarks/fmi_array_io.py`.

## One step, traced

The PID template, built and stepped through its C interface with setpoint 1.0, measurement
0.2 and a 0.1 s step:

| Layer | Call | Code |
| --- | --- | --- |
| Importer | `fmi3DoStep(inst, 0.0, 0.1, ...)` | any FMI tool |
| Shim (Linux/macOS) | forwards to the backend | `fmi3_forwarders.cpp` |
| Backend | `PySlaveInstance::DoStep` takes the GIL, calls `do_step(0.0, 0.1)` | `PySlaveInstance.cpp` |
| Model | `PIDController.do_step` returns `True` | `pid_controller.py` |

`fmi3GetFloat64(output)` then returns 2·0.8 + 1·(0.8·0.1) + 0 = 1.68.

## Keeping this page true

If a pull request changes what a station does, update that station in the same pull request.
Add new code references in the same form, a backticked name linking to the file on `master`:
the test checks that each linked file exists and still defines the name.
