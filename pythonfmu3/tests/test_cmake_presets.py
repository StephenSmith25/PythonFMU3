"""The CMake presets for the native wrapper stay valid and in step with CI."""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "main.yml"

# The presets and the root CMakeLists.txt are in the repository, not in the installed package
pytestmark = pytest.mark.skipif(not (ROOT / "CMakePresets.json").is_file(), reason="only in a clone")
PRESETS = json.loads((ROOT / "CMakePresets.json").read_text()) if (ROOT / "CMakePresets.json").is_file() else {}


def configure(name):
    return next(p for p in PRESETS["configurePresets"] if p["name"] == name)


def cache(name):
    """A configure preset's cache variables, inherited ones included."""
    preset = configure(name)
    merged = cache(preset["inherits"]) if "inherits" in preset else {}
    return {**merged, **preset.get("cacheVariables", {})}


def test_every_build_and_workflow_preset_points_at_a_configure_preset():
    names = {p["name"] for p in PRESETS["configurePresets"]}
    assert {"release", "debug", "coverage"} <= names
    for build in PRESETS["buildPresets"]:
        assert build["configurePreset"] in names
    builds = {b["name"] for b in PRESETS["buildPresets"]}
    for workflow in PRESETS["workflowPresets"]:
        kinds = [s["type"] for s in workflow["steps"]]
        assert kinds[0] == "configure"
        for step in workflow["steps"]:
            assert step["name"] in (names if step["type"] == "configure" else builds)


def test_presets_build_against_the_active_python():
    for name in ("release", "debug", "coverage"):
        assert cache(name)["Python3_FIND_VIRTUALENV"] == "FIRST"
        assert cache(name)["Python3_FIND_STRATEGY"] == "LOCATION"


def test_build_types_and_folders():
    assert cache("release")["CMAKE_BUILD_TYPE"] == "Release"
    assert cache("debug")["CMAKE_BUILD_TYPE"] == "Debug"
    folders = {configure(n)["binaryDir"] for n in ("release", "debug", "coverage")}
    assert len(folders) == 3     # separate folders, so switching preset never reuses a cache
    assert configure("release")["binaryDir"] == "${sourceDir}/build"   # where the docs say


def test_root_project_builds_the_wrapper():
    # The presets live at the root, so the root CMakeLists.txt must pull in the wrapper project
    text = (ROOT / "CMakeLists.txt").read_text()
    assert "add_subdirectory(pythonfmu3/pythonfmu-export)" in text


def test_wrapper_output_does_not_depend_on_the_top_level_project():
    # Built from the root or from pythonfmu3/pythonfmu-export, the libraries must land in the same
    # resources/binaries folder: CMAKE_SOURCE_DIR would point at whichever project is on top.
    text = (ROOT / "pythonfmu3" / "pythonfmu-export" / "src" / "CMakeLists.txt").read_text()
    assert "${PROJECT_SOURCE_DIR}/../resources/binaries" in text and "CMAKE_SOURCE_DIR" not in text


def test_coverage_preset_matches_the_ci_coverage_job():
    flags = cache("coverage")
    text = WORKFLOW.read_text()
    assert flags["CMAKE_BUILD_TYPE"] == "Debug" and "-DCMAKE_BUILD_TYPE=Debug" in text
    assert f'-DCMAKE_CXX_FLAGS="{flags["CMAKE_CXX_FLAGS"]}"' in text
    assert f'-DCMAKE_SHARED_LINKER_FLAGS="{flags["CMAKE_SHARED_LINKER_FLAGS"]}"' in text
    assert configure("coverage")["binaryDir"].endswith("/build-cov")
