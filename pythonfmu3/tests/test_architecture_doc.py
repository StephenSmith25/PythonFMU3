"""docs/dev/architecture.md links to code by name; check every name still exists.

A reference is a backticked name linking to a file on master, for example
[`get_model_description`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pythonfmu3/builder.py).
A name that is the end of the path (a link to the whole file) only needs the file to exist.
Otherwise, in a Python file each dotted part must be defined (``def`` or ``class``); in any
other file the name must appear followed by ``(``, as a C++ definition or declaration does.
"""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "dev" / "architecture.md"
LINK = re.compile(r"\[`([^`]+)`\]\(https://github\.com/StephenSmith25/PythonFMU3/blob/master/([^)#\s]+)\)")


def references(text):
    return LINK.findall(text)


def missing(name, path, repo=REPO):
    """Why the reference doesn't resolve, or None if it does."""
    source = repo / path
    if not source.is_file():
        return f"{path} does not exist"
    if path.endswith(name):                 # a link to the file itself, e.g. [`builder.py`](...)
        return None
    code = source.read_text(encoding="utf-8")
    if source.suffix == ".py":
        for part in name.split("."):
            if not re.search(rf"^\s*(?:async\s+)?(?:def|class)\s+{re.escape(part)}\b", code, re.MULTILINE):
                return f"{path} defines no {part!r}"
    elif not re.search(rf"{re.escape(name)}\s*\(", code):
        return f"{path} has no {name}("
    return None


@pytest.mark.skipif(not DOC.is_file(), reason="needs the repository checkout (docs/ is not in the wheel)")
def test_architecture_references_exist():
    refs = references(DOC.read_text(encoding="utf-8"))
    assert len(refs) >= 20, f"expected the doc's code references, found {len(refs)}"
    problems = [f"`{name}` -> {why}" for name, path in refs if (why := missing(name, path))]
    assert not problems, "docs/dev/architecture.md points at code that has moved:\n" + "\n".join(problems)


def test_missing_reference_is_reported(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("class A:\n    def run(self):\n        pass\n")
    (tmp_path / "pkg" / "lib.cpp").write_text("int Thing::go(int x) { return x; }\n")
    assert missing("A.run", "pkg/mod.py", tmp_path) is None
    assert missing("Thing::go", "pkg/lib.cpp", tmp_path) is None
    assert missing("A.stop", "pkg/mod.py", tmp_path) == "pkg/mod.py defines no 'stop'"
    assert missing("Thing::stop", "pkg/lib.cpp", tmp_path) == "pkg/lib.cpp has no Thing::stop("
    assert missing("A", "pkg/gone.py", tmp_path) == "pkg/gone.py does not exist"
    assert missing("pkg/mod.py", "pkg/mod.py", tmp_path) is None      # link to a whole file
    assert missing("pkg/gone.py", "pkg/gone.py", tmp_path) == "pkg/gone.py does not exist"
    text = "[`A.run`](https://github.com/StephenSmith25/PythonFMU3/blob/master/pkg/mod.py)"
    assert references(text) == [("A.run", "pkg/mod.py")]
