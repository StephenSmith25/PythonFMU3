# Changelog

## Unreleased

### Added
- **FMUs that run without Python installed** (Linux; macOS expected to work, not yet tested).
  `pythonfmu3 build -f model.py --embed-python <standalone> --embed-package numpy` puts a
  relocatable Python (a python-build-standalone `install_only` build) and the named packages
  from the build environment into the FMU's `resources/python`. The Linux/macOS shim loads it
  in preference to any other Python, isolated from the machine's own. See
  [Running without Python installed](dependencies.md#running-without-python-installed).

### Fixed
- The installed package's test suite (`pytest --pyargs pythonfmu3`, as conda-forge runs it)
  passes again: tests that read `examples/` from the repository skip when it isn't there, and
  one test accepted only the error message Python 3.12 and later give.

## 1.4.0 (2026-11-29)

### Added
- **Declare variables at class level.** `Input`, `Output`, `Parameter`, `Local`, `Constant`
  and `State` replace the `register_variable` boilerplate:
  `T: float = Output(293.15, unit="K")`. The annotation or default picks the type, numpy
  defaults make arrays (copied per instance), unit strings get their definitions, `time` is
  registered automatically, `State` creates its derivative `der(x)` as `self.der_x`, and the
  class attributes `author`, `description` and the rest fill in the metadata. Values are plain
  attributes at run time. `register_variable` still works, unchanged, and mixes with
  declarations. See [Declaring variables](variables.md).
- **`pythonfmu3 migrate model.py`** rewrites an existing model's `register_variable` calls as
  declarations, keeps what can't move safely, and checks that the new model's description
  matches the old one before writing anything.
- The Studio templates, the `%%fmu` notebook example, the MCP server's guide for AI agents, the
  home page and the PythonFMU migration guide use class-level declarations, and describe
  `register_variable` as the explicit style it still is.
- **CMake presets** for the native wrapper: `cmake --workflow --preset release` from the
  repository root configures and builds it in one command (CMake 3.25+), against the
  active virtual environment's Python. `debug` and `coverage` (the CI coverage
  job's flags) are there too, and IDEs that read presets list them.

### Changed
- **Faster Float64 arrays across the FMI boundary.** `fmi3SetFloat64` and `fmi3GetFloat64`
  now pass Float64 array variables as one block of memory instead of one Python float per
  element: about 40 times faster to set and 25 times faster to get a 10,000-element array
  (`benchmarks/fmi_array_io.py`). Scalars, other types, custom getters and setters, models
  that override `get_float64`/`set_float64`, and models without numpy work as before.

### Fixed
- PythonFMU3 Studio, the MCP server, `%%fmu` and `pythonfmu3 migrate` could run the previous
  version of a model after an edit that kept the file's size within the same second (Python's
  bytecode cache can't tell them apart), so an AI agent's `edit_model` followed by `simulate`
  could report results for the old code. They now always run the current source.
- An importer that called an FMI function PythonFMU3 doesn't support (such as
  `fmi3GetFloat32`, `fmi3GetClock` or `fmi3GetBinary`) crashed. Those functions now
  return `fmi3Error` and log a message.
- `repr()` of an `EnumerationType` item no longer recurses forever, and an
  `EnumerationType` without values no longer fails.
- Log messages (`LogMsg`) print with their closing parenthesis.

## 1.3.0 (2026-11-18)

### Added
- **Jupyter support** (`%load_ext pythonfmu3`): the `%%fmu` cell magic saves, checks and
  displays a model; `simulate()` returns pandas DataFrames; `build()` builds the FMU; and
  `pythonfmu3.notebook.FMU` inspects and simulates any FMU. Install with
  `pip install "pythonfmu3[notebook]"`. See [Jupyter notebooks](notebooks.md) and
  `examples/notebooks/getting_started.ipynb`.
- **macOS binaries:** the PyPI packages now include the native library for Apple Silicon
  (`aarch64-darwin`) and Intel Macs (`x86_64-darwin`), so FMUs build on macOS without
  compiling anything. CI also runs the tests on macOS.
- `llms.txt` and `llms-full.txt` on the documentation site, so AI assistants can learn the
  PythonFMU3 API and its rules.

### Changed
- Clearer documentation: a variables guide (causality and variability), what the importer
  calls in your class, build options, per-platform installation, and dependencies.
- CI tests every supported Python version (3.11 to 3.15) on Linux, and the oldest and
  newest on Windows and macOS.

## 1.2.0 (2026-11-16)

### Added
- **MCP server for AI agents** (`pythonfmu3 mcp`): Claude, GitHub Copilot in VS Code,
  Cursor and other MCP clients can write, check, simulate and build FMUs, using the same
  checks and simulators as the Studio. Install with `pip install "pythonfmu3[mcp]"`
  (Python 3.10+). See [AI agents (MCP)](mcp.md).

## 1.1.0 (2026-11-14)

### Added
- **PythonFMU3 Studio** (`pythonfmu3 studio`): a local web app to write, check, simulate,
  build and inspect FMUs, with no extra dependencies. It has an editor that checks the
  model on every save, a Python-preview simulator with live sliders (plus fmusim and
  FMPy), an FMU inspector for any FMI 2.0/3.0 FMU, and seven model templates. See
  [PythonFMU3 Studio](studio.md).
- Example: 1D pipe flow for conjugate heat transfer co-simulation
  (`examples/pipe_cht`), with the number of segments as a structural parameter.
- [Migrating from PythonFMU](migration.md): a guide for moving FMI 2.0 PythonFMU models
  to PythonFMU3.

## 1.0.0 (2026-11-12)

### Added
- FMUs can be loaded by native (non-Python) FMI importers on Linux and macOS, such as
  OMSimulator, `fmusim` and Simulink. Previously they only worked inside a Python-based
  importer such as FMPy. See
  [Running FMUs outside Python](install.md#running-fmus-outside-python-linux-and-macos).
- `PYTHONFMU_PYTHON_LIBRARY` environment variable to choose the Python library the FMU loads.
- Python errors raised by a model are reported with their full traceback in the FMU log.

### Changed
- On Linux and macOS, `binaries/<platform>/` now holds two libraries: `<modelIdentifier>`
  (the FMI entry point) and `libpythonfmu-backend`. Keep them together.
- `resources/slavemodule.txt` also records the model class name, and
  `resources/pythonfmu_libpython.txt` records the building interpreter's Python library.
- The builder finds the model class by importing the script, so class definitions whose
  base classes span several lines work. A script must define a single FMU class.
- `Fmi3UpdateDiscreteStatesResult` fields renamed to the FMI names
  `discreteStatesNeedUpdate` and `nominalContinuousStatesChanged`. The old names
  (`discreteStateNeedsUpdate`, `nominalsOfContinuousStatesChanged`) still work as aliases.
- Python 3.9 or later is required; the package is built from `pyproject.toml`.

### Fixed
- Crash (use-after-free) when freeing an instance after a Python exception.
- Possible deadlock when instantiation failed without a Python exception.
- Out-of-bounds reads when an importer requested more values than the model returned.
- `fmi3DoStep` now always sets `eventHandlingNeeded`, `terminateSimulation` and
  `earlyReturn`, and honours the matching `Fmi3StepResult` fields.
- Memory leaks in logging, FMU-state handling and failed instantiation.
- Crash when the importer passes no log callback (allowed by FMI 3.0).
- Default CoSimulation/ModelExchange capability flags in the model description when
  building from Python (e.g. `canHandleVariableCommunicationStepSize` came out `false`).
- `--terminals` packed the wrong file as `terminalsAndIcons.xml`.
- Array variable setters on NumPy 2.5 or later.
- `discreteStatesNeedUpdate` and `nominalContinuousStatesChanged` returned from
  `update_discrete_states` were ignored because of the field-name mismatch above.
- FMUs built on Apple Silicon and ARM Linux use the correct platform folders
  (`aarch64-darwin`, `aarch64-linux`).
- Documentation: corrected the PID controller and quick-start examples (their inputs and
  parameters could not be set), the `pythonfmu3 build` options, the list of supported
  types, and added a limitations section. Documentation examples are now checked to
  produce working models in the test suite.
