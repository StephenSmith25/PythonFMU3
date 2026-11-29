import itertools
import platform
import tempfile
import zipfile
from pathlib import Path

import pytest

import pythonfmu3
from pythonfmu3.builder import FmuBuilder, get_platform

PROJECT_TEST_CASES = [
    ("dummy.txt",),
    ("dummy.py", "subdir/dummy.txt"),
    ("dummy.py", "subdir/dummy.txt", "subdir/dummy2.txt"),
    ("dummy.py", "subdir/dummy.txt", "subdir2/dummy2.txt"),
]


lib_extension = ({"Darwin": "dylib", "Linux": "so", "Windows": "dll"}).get(
    platform.system(), None
)


def test_zip_content(tmp_path):

    script_name = "pythonslave.py"
    script_file = Path(__file__).parent / "slaves" / script_name
    fmu = FmuBuilder.build_FMU(script_file, dest=tmp_path)
    assert fmu.exists()
    assert zipfile.is_zipfile(fmu)

    with zipfile.ZipFile(fmu) as files:
        names = files.namelist()

        assert "modelDescription.xml" in names
        assert "/".join(("resources", script_name)) in names
        module_file = "/".join(("resources", "slavemodule.txt"))
        assert module_file in names

        nfiles = 20
        if FmuBuilder.has_binary():
            assert (
                "/".join(("binaries", get_platform(), f"PythonSlave.{lib_extension}"))
                in names
            )
        else:
            nfiles -= 1

        # Check sources
        src_folder = Path(pythonfmu3.__path__[0]) / "pythonfmu-export"
        for f in itertools.chain(
            src_folder.rglob("*.hpp"),
            src_folder.rglob("*.cpp"),
            src_folder.rglob("CMakeLists.txt"),
        ):
            if "build" in f.parts:
                continue
            assert "/".join(("sources", f.relative_to(src_folder).as_posix())) in names

        # Check pythonfmu is embedded
        pkg_folder = Path(pythonfmu3.__path__[0])
        for f in pkg_folder.rglob("*.py"):
            relative_f = f.relative_to(pkg_folder).as_posix()
            if "test" not in relative_f and "/" not in relative_f:  # only top-level modules are embedded
                assert "/".join(("resources", "pythonfmu3", relative_f)) in names

        assert len(names) >= nfiles  # Library + python script + XML + module name + sources

        with files.open(module_file) as myfile:
            assert myfile.read().decode().splitlines() == ["pythonslave", "PythonSlave"]


@pytest.mark.parametrize("pfiles", PROJECT_TEST_CASES)
def test_project_files(tmp_path, pfiles):
    pfiles = map(Path, pfiles)
    script_file = Path(__file__).parent / "slaves/pythonslave.py"
    def build():
        with tempfile.TemporaryDirectory() as project_dir:
            project_dir = Path(project_dir)

            project_files = set()
            for f in pfiles:
                full_name = project_dir / f
                if full_name.suffix:
                    full_name.parent.mkdir(parents=True, exist_ok=True)
                    full_name.write_text("dummy content")
                else:
                    full_name.mkdir(parents=True, exist_ok=True)

                # Add subfolder and not file if common parent exits
                to_remove = None
                for p in project_files:
                    if p.parent == full_name.parent or p == full_name.parent:
                        to_remove = p
                        break
                if to_remove is None:
                    project_files.add(full_name)
                else:
                    project_files.remove(to_remove)
                    project_files.add(full_name.parent)

            return FmuBuilder.build_FMU(script_file, dest=tmp_path, project_files=project_files)

    fmu = build()
    with zipfile.ZipFile(fmu) as files:
        names = files.namelist()

        parents = [p.parent for p in pfiles]
        unique_folders = set(parents)
        common_parents = set()
        if len(unique_folders) < len(parents):
            common_parents = set(filter(lambda f: parents.count(f) > 1, unique_folders))

            pfiles = map(lambda f: f if f.parent in common_parents else f.name, pfiles)

        for pfile in pfiles:
            assert f"resources/{pfile!s}" in names


@pytest.mark.parametrize("pfiles", PROJECT_TEST_CASES)
def test_project_files_containing_script(tmp_path, pfiles):
    orig_script_file = Path(__file__).parent / "slaves/pythonslave.py"
    pfiles = map(Path, pfiles)

    def build():
        with tempfile.TemporaryDirectory() as project_dir:
            project_dir = Path(project_dir)
            script_file = project_dir / "slave.py"
            with open(orig_script_file) as script_f:
                script_file.write_text(script_f.read())

            for f in pfiles:
                full_name = project_dir / f
                if full_name.suffix:
                    full_name.parent.mkdir(parents=True, exist_ok=True)
                    full_name.write_text("dummy content")
                else:
                    full_name.mkdir(parents=True, exist_ok=True)

            return FmuBuilder.build_FMU(
                script_file, dest=tmp_path, project_files=[script_file.parent]
            )

    fmu = build()
    with zipfile.ZipFile(fmu) as files:
        names = files.namelist()

        parents = [p.parent for p in pfiles]
        unique_folders = set(parents)
        common_parents = set()
        if len(unique_folders) < len(parents):
            common_parents = set(filter(lambda f: parents.count(f) > 1, unique_folders))

            pfiles = map(lambda f: f if f.parent in common_parents else f.name, pfiles)

        for pfile in pfiles:
            assert f"resources/{pfile!s}" in names


def test_documentation(tmp_path):
    script_file = Path(__file__).parent / "slaves/pythonslave.py"
    def build():
        with tempfile.TemporaryDirectory() as documentation_dir:
            doc_dir = Path(documentation_dir)
            license_file = doc_dir / "licenses" / "license.txt"
            license_file.parent.mkdir()
            license_file.write_text("Dummy license")
            index_file = doc_dir / "index.html"
            index_file.write_text("dummy index")
            return FmuBuilder.build_FMU(script_file, dest=tmp_path, documentation_folder=doc_dir)

    fmu = build()
    with zipfile.ZipFile(fmu) as files:
        names = files.namelist()

        assert "documentation/index.html" in names
        assert "documentation/licenses/license.txt" in names


def test_terminals(tmp_path):
    script_file = Path(__file__).parent / "slaves/pythonslave.py"
    def build():
        with tempfile.TemporaryDirectory() as terminals_dir:
            terminals_dir = Path(terminals_dir)
            terminals = terminals_dir / "terminalsAndIcons.xml"
            terminals.write_text("Dummy Terminal 1")

            return FmuBuilder.build_FMU(script_file, dest=tmp_path, terminals=terminals)

    fmu = build()
    with zipfile.ZipFile(fmu) as files:
        names = files.namelist()

        assert "terminalsAndIcons/terminalsAndIcons.xml" in names


def test_terminals_file_is_embedded(tmp_path):
    script_file = Path(__file__).parent / "slaves/pythonslave.py"
    terminals = tmp_path / "terminalsAndIcons.xml"
    terminals.write_text("<fmiTerminalsAndIcons fmiVersion=\"3.0\"/>")
    doc = tmp_path / "doc"
    doc.mkdir()
    (doc / "index.html").write_text("<html/>")

    fmu = FmuBuilder.build_FMU(
        script_file, dest=tmp_path, documentation_folder=doc, terminals=terminals
    )
    with zipfile.ZipFile(fmu) as files:
        assert files.read("terminalsAndIcons/terminalsAndIcons.xml") == terminals.read_bytes()


def test_default_cosim_options_in_model_description(tmp_path):
    from xml.etree.ElementTree import parse
    from pythonfmu3.fmi3slave import FMI3_MODEL_OPTIONS_COSIM

    script_file = Path(__file__).parent / "slaves/pythonslave.py"
    fmu = FmuBuilder.build_FMU(script_file, dest=tmp_path)
    with zipfile.ZipFile(fmu) as files:
        cs = parse(files.open("modelDescription.xml")).getroot().find("CoSimulation")
    for option in FMI3_MODEL_OPTIONS_COSIM:
        assert cs.get(option.name) == str(option.value).lower()


def test_class_with_multiline_bases(tmp_path):
    script = tmp_path / "multiline.py"
    script.write_text(
        "from pythonfmu3 import Fmi3Slave, Float64, Fmi3Causality\n"
        "class Multi(\n"
        "    Fmi3Slave,\n"
        "):\n"
        "    def __init__(self, **kwargs):\n"
        "        super().__init__(**kwargs)\n"
        "        self.x = 1.0\n"
        "        self.register_variable(Float64('x', causality=Fmi3Causality.output))\n"
        "    def do_step(self, t, dt):\n"
        "        return True\n"
    )
    fmu = FmuBuilder.build_FMU(script, dest=tmp_path)
    with zipfile.ZipFile(fmu) as files:
        assert files.read("resources/slavemodule.txt").decode().splitlines() == ["multiline", "Multi"]


def test_rebuild_after_a_same_size_edit_uses_the_new_source(tmp_path):
    """The model description must come from the current source, not __pycache__ bytecode keyed on
    mtime in whole seconds and size (an edit_model followed by build_fmu hit this)."""
    script = tmp_path / "gainmodel.py"
    model = ("from pythonfmu3 import Fmi3Slave, Output\n\n"
             "class GainModel(Fmi3Slave):\n    y: float = Output({}, initial=Fmi3Initial.exact)\n\n"
             "    def do_step(self, t, dt):\n        return True\n")
    model = model.replace("from pythonfmu3 import Fmi3Slave, Output", "from pythonfmu3 import Fmi3Initial, Fmi3Slave, Output")
    starts = []
    for value in ("2.0", "4.0"):                       # same size, same second
        script.write_text(model.format(value))
        fmu = FmuBuilder.build_FMU(script, dest=tmp_path / value)
        with zipfile.ZipFile(fmu) as files:
            xml = files.read("modelDescription.xml").decode()
        starts.append(xml.split('name="y"')[1].split('start="')[1].split('"')[0])
    assert starts == ["2", "4"]
