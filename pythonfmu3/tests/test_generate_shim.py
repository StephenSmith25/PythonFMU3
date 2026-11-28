"""The shim's forwarders are generated from the FMI headers; the committed file must match."""
import importlib.util
import re
from pathlib import Path

import pythonfmu3

EXPORT = Path(pythonfmu3.__file__).parent / "pythonfmu-export"


def load_generator():
    spec = importlib.util.spec_from_file_location("generate_shim", EXPORT / "generate_shim.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_forwarders_match_the_generator():
    gen = load_generator()
    assert gen.generate() == gen.OUTPUT.read_text(), (
        "src/shim/fmi3_forwarders.cpp is out of date: run `python generate_shim.py` in pythonfmu-export")


def test_every_fmi_function_is_forwarded_once():
    gen = load_generator()
    header = gen.TYPES_HEADER.read_text()
    declared = set(re.findall(r"\b(fmi3\w+)TYPE\s*\(", header))
    text = gen.generate()
    exported = re.findall(r"FMI3_Export [\w\s\*]+? (fmi3\w+)\(", text)
    assert sorted(exported) == sorted(declared)
    assert len(exported) == len(set(exported))
    # fmi3GetVersion answers directly, so it works before the backend is loaded
    assert "fmi3GetVersion" not in re.findall(r'"(fmi3\w+)",', text)


def test_param_names():
    gen = load_generator()
    assert gen.param_names("void") == []
    assert gen.param_names("") == []
    assert gen.param_names("fmi3Instance instance, const fmi3ValueReference valueReferences[], size_t n") == [
        "instance", "valueReferences", "n"]


def test_main_writes_the_file(tmp_path, monkeypatch, capsys):
    gen = load_generator()
    monkeypatch.setattr(gen, "OUTPUT", tmp_path / "shim" / "fmi3_forwarders.cpp")
    monkeypatch.setattr(gen, "HERE", tmp_path)
    gen.main()
    assert gen.OUTPUT.read_text() == gen.generate()
    assert "wrote shim" in capsys.readouterr().out
