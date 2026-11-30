"""pythonfmu3 migrate: register_variable calls -> class-level declarations."""
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import pytest

from pythonfmu3.builder import FmuBuilder
from pythonfmu3.migrate import MigrationError, migrate_source

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
# examples/ is in the repository, not in the installed package (conda-forge tests that)
needs_examples = pytest.mark.skipif(not (ROOT / "examples").is_dir(), reason="examples/ is only in a source checkout")

# Every example and test model: the migration either leaves it alone or produces a model whose
# description matches (migrate_source raises MigrationError otherwise).
SCRIPTS = sorted(p for p in [*ROOT.glob("examples/*.py"), ROOT / "examples/pipe_cht/pipe1d.py",
                             *HERE.glob("slaves/*.py")]
                 if not p.name.endswith("_declared.py"))


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_every_example_migrates_or_is_left_alone(script, tmp_path):
    if not script.exists():
        pytest.skip("source checkout only")
    pytest.importorskip("numpy")
    result = migrate_source(script)
    if result.changed:
        compile(result.text, str(script), "exec")
        assert any("checked: same variables" in line for line in result.report), result.report
        # migrating again finds nothing to do
        again = tmp_path / script.name
        again.write_text(result.text)
        assert not migrate_source(again).changed


def _write(tmp_path, body, name="model.py"):
    path = tmp_path / name
    path.write_text(textwrap.dedent(body))
    return path


@needs_examples
def test_migrated_bouncing_ball(tmp_path):
    result = migrate_source(ROOT / "examples/bouncingBall_me.py")
    text = result.text
    assert "register_variable" not in text and "register_units" not in text and "Unit(" not in text
    assert "def __init__" not in text
    assert "h: float = State(1.0, unit='m', name='ball.h', event_indicator=True, " \
           "der_name='ball.derh', der_attr='derh')" in text
    assert "v_min: float = Constant(0.1)" in text
    assert "e: float = Parameter(0.7, tunable=True)" in text
    assert "author = '...'" in text and "description = 'Bouncing Ball'" in text


def test_what_stays(tmp_path):
    path = _write(tmp_path, """
        from pythonfmu3 import Fmi3Slave, Fmi3Causality, Float64, Int32

        class M(Fmi3Slave):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.a = 1.0
                self.b = 2.0
                self.c = self.a * 3
                self.register_variable(Float64("a", causality=Fmi3Causality.input))
                self.register_variable(Float64("b", causality=Fmi3Causality.output, getter=lambda: self.b))
                self.register_variable(Float64("c", causality=Fmi3Causality.output))
                for k in range(2):
                    setattr(self, f"q{k}", 0)
                    self.register_variable(Int32(f"q{k}", causality=Fmi3Causality.output))

            def do_step(self, t, dt):
                return True
        """)
    result = migrate_source(path)
    assert result.changed
    assert "a: float = Input(1.0)" in result.text
    kept = "\n".join(result.report)
    assert "kept b as register_variable: has its own getter or setter" in kept
    assert "kept c as register_variable: self.c is set from something only available in __init__" in kept
    assert "kept q0 as register_variable: registered in a loop" in kept
    assert "adds the variable time" in kept


def test_refuses_when_the_result_would_differ(tmp_path):
    # LATER is defined after the class: fine inside __init__, not in the class body
    path = _write(tmp_path, """
        from pythonfmu3 import Fmi3Slave, Fmi3Causality, Float64

        class M(Fmi3Slave):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.a = LATER
                self.register_variable(Float64("a", causality=Fmi3Causality.output))

            def do_step(self, t, dt):
                return True

        LATER = 4.0
        """)
    with pytest.raises(MigrationError, match="doesn't load"):
        migrate_source(path)


def test_cli(tmp_path):
    path = _write(tmp_path, """
        from pythonfmu3 import Fmi3Slave, Fmi3Causality, Float64

        class M(Fmi3Slave):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.time = 0.0
                self.y = 1.0
                self.register_variable(Float64("time", causality=Fmi3Causality.independent))
                self.register_variable(Float64("y", causality=Fmi3Causality.output))

            def do_step(self, t, dt):
                return True
        """)
    original = path.read_text()

    def run(*args):
        return subprocess.run([sys.executable, "-m", "pythonfmu3", "migrate", str(path), *args],
                              capture_output=True, text=True, cwd=ROOT)

    proc = run("--check")
    assert proc.returncode == 0 and "declared 1 variable" in proc.stderr
    assert path.read_text() == original and not (tmp_path / "model_declared.py").exists()
    proc = run()
    assert proc.returncode == 0
    assert "y: float = Output(1.0)" in (tmp_path / "model_declared.py").read_text()
    proc = run("--in-place")
    assert proc.returncode == 0 and "y: float = Output(1.0)" in path.read_text()
    proc = run()
    assert "already declares its variables" in proc.stderr


needs_wrapper = pytest.mark.skipif(
    not FmuBuilder.has_binary() or not sys.platform.startswith("linux"),
    reason="needs the compiled wrapper (ctypes driver is Linux-only)",
)


@needs_wrapper
@needs_examples
@pytest.mark.parametrize("example, scenario", [("bouncingBall.py", "bouncing_ball_cs"),
                                               ("bouncingBall_me.py", "bouncing_ball_me")])
def test_migrated_fmu_runs_identically(tmp_path, example, scenario):
    migrated = tmp_path / "migrated" / example
    migrated.parent.mkdir()
    migrated.write_text(migrate_source(ROOT / "examples" / example).text)
    rows = []
    for script, dest in ((ROOT / "examples" / example, tmp_path / "old"), (migrated, tmp_path / "new")):
        fmu = FmuBuilder.build_FMU(script, dest=dest)
        with zipfile.ZipFile(fmu) as z:
            z.extractall(dest / "x")
        proc = subprocess.run([sys.executable, str(HERE / "fmi3_ctypes_driver.py"), scenario, str(dest / "x")],
                              capture_output=True, text=True, timeout=300)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        rows.append([line for line in proc.stdout.splitlines() if line.startswith("ROW")])
    assert len(rows[0]) >= 300 and rows[0] == rows[1]


# --- the comparison that guards every migration -------------------------------------------------

def _describe(body):
    from pythonfmu3.migrate import describe
    namespace = {}
    exec("from pythonfmu3 import *\n" + textwrap.dedent(body), namespace)
    return describe(namespace["M"](instance_name="i"))


BASE = """
    class M(Fmi3Slave):
        author = "A"
        a: float = Input(1.0, unit="m")
        b: float = Output(0.0, event_indicator={event})
        def do_step(self, t, dt):
            return True
"""


@pytest.mark.parametrize("change, expected", [
    (BASE.replace("Input(1.0", "Input(2.0"), "a: start '1' -> '2'"),
    (BASE.replace('unit="m"', 'unit="mm"'), "a: unit 'm' -> 'mm'"),
    (BASE.replace("        b: float = Output(0.0, event_indicator={event})\n", ""), "b: missing from the new model"),
    (BASE.replace("a: float", "c: float = Local(0.0)\n        a: float"), "c: only in the new model"),
    (BASE.replace('author = "A"', 'author = "B"'), "author: 'A' -> 'B'"),
    (BASE.replace("class M(Fmi3Slave)", "class M(Fmi3SlaveBase, ModelExchange)")
         .replace("def do_step(self, t, dt)", "def get_continuous_state_derivatives(self)")
         .replace("return True", "return []"), "interfaces"),
    (BASE.replace("{event}", "True"), "ModelStructure EventIndicator"),
])
def test_differences_are_found(change, expected):
    from pythonfmu3.migrate import differences
    old = _describe(BASE.replace("{event}", "False"))
    new = _describe(change.replace("{event}", "False"))
    problems, _ = differences(old, new)
    assert any(expected in p for p in problems), problems
    assert differences(old, old) == ([], [])


def test_unit_definitions_are_compared():
    from pythonfmu3.migrate import differences
    old = _describe(BASE.replace("{event}", "False"))
    new = _describe(BASE.replace("{event}", "False").replace(
        "        def do_step", "        def __init__(self, **kw):\n"
                               "            super().__init__(**kw)\n"
                               "            self.register_units([Unit('m', factor=2.0, m=1)])\n"
                               "        def do_step"))
    problems, _ = differences(old, new)
    assert problems == ["unit m: definitions differ"]


def test_omitted_attributes_equal_the_fmi_defaults():
    """causality local, variability continuous/discrete and initial are FMI defaults when omitted."""
    from pythonfmu3.migrate import differences
    explicit = _describe("""
        class M(Fmi3Slave):
            def __init__(self, **kw):
                super().__init__(**kw)
                self.x, self.n, self.y = 1.0, 1, 0.0
                self.register_variable(Float64("x", causality=Fmi3Causality.local,
                                               variability=Fmi3Variability.continuous))
                self.register_variable(Int32("n", variability=Fmi3Variability.discrete))
                self.register_variable(Float64("y", causality=Fmi3Causality.output, initial=Fmi3Initial.calculated))
            def do_step(self, t, dt):
                return True
        """)
    implicit = _describe("""
        class M(Fmi3Slave):
            def __init__(self, **kw):
                super().__init__(**kw)
                self.x, self.n, self.y = 1.0, 1, 0.0
                self.register_variable(Float64("x"))
                self.register_variable(Int32("n"))
                self.register_variable(Float64("y", causality=Fmi3Causality.output))
            def do_step(self, t, dt):
                return True
        """)
    assert differences(explicit, implicit) == ([], [])


def test_more_cases_that_stay_or_move(tmp_path):
    path = _write(tmp_path, """
        from pythonfmu3 import (Fmi3SlaveBase, ModelExchange, Fmi3Causality, Fmi3Variability, Fmi3Initial,
                                Float64, Unit)

        class NoInit(Fmi3SlaveBase, ModelExchange):
            time = 0.0
            def get_continuous_state_derivatives(self):
                return []

        class M(Fmi3SlaveBase, ModelExchange):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.time = 0.0
                self.x = 1.0
                self.dx = 0.0
                self.s = 2.0
                self.ds = 0.0
                self.twice = 1.0
                self.twice = 2.0
                self.bumped = 1.0
                self.bumped += 1.0
                self.p = 0.5
                self.register_variable(Float64("time", causality=Fmi3Causality.independent,
                                               variability=Fmi3Variability.continuous))
                self.register_variable(Float64("x", causality=Fmi3Causality.local, unit="m",
                                               variability=Fmi3Variability.continuous, initial=Fmi3Initial.exact))
                self.register_variable(Float64("dx", variability=Fmi3Variability.continuous, unit="m/s",
                                               derivative=1))
                self.register_variable(Float64("s", causality=Fmi3Causality.output, unit="m",
                                               variability=Fmi3Variability.continuous, initial=Fmi3Initial.exact))
                self.register_variable(Float64("ds", variability=Fmi3Variability.continuous, unit="km/s",
                                               derivative=3))
                self.register_variable(Float64("twice", causality=Fmi3Causality.output))
                self.register_variable(Float64("bumped", causality=Fmi3Causality.output))
                self.register_variable(Float64("p", causality=Fmi3Causality.parameter,
                                               variability=Fmi3Variability.fixed, description="a parameter"))
                self._reset()
                self.late = 1.0
                self.register_variable(Float64("late", causality=Fmi3Causality.output))

            def _reset(self):
                self.late = 7.0

            def get_continuous_state_derivatives(self):
                self.dx = -self.x
                self.ds = 0.0
                return [self.dx, self.ds]
        """)
    result = migrate_source(path)
    report = "\n".join(result.report)
    assert "NoInit: no __init__ in the class; nothing to do" in report
    # a local state keeps its causality; its derivative keeps its name
    assert ("x: float = State(1.0, causality=Fmi3Causality.local, unit='m', der_name='dx', der_attr='dx')"
            in result.text)
    assert "kept s as register_variable: its derivative's unit 'km/s' isn't the automatic one" in report
    assert "kept ds as register_variable: the derivative of s, which stays" in report
    # ds refers to s by number; declared variables are numbered first, so the literal follows s
    assert "value reference 3 (s) is now" in report
    new_vr = int(report.split("value reference 3 (s) is now ")[1].split()[0])
    assert f"derivative={new_vr})" in result.text and "derivative=3)" not in result.text
    assert "adds the missing definition of the unit m" in report
    assert "kept twice as register_variable: self.twice is set from something only available" in report
    assert "kept bumped as register_variable: self.bumped is set from something only available" in report
    assert "p: float = Parameter(0.5, description='a parameter')" in result.text
    # _reset() sets self.late before __init__ assigns it: declared, _reset would win instead
    assert "kept late as register_variable: self.late is set from something only available" in report


def test_leading_underscores(tmp_path):
    """register_variable reads _x from self.x (it strips leading underscores); the migration keeps that."""
    path = _write(tmp_path, """
        from pythonfmu3 import Fmi3Slave, Fmi3Causality, Float64

        class M(Fmi3Slave):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.x = 2.0
                self.register_variable(Float64("_x", causality=Fmi3Causality.output))

            def do_step(self, t, dt):
                return True
        """)
    assert "x: float = Output(2.0, name='_x')" in migrate_source(path).text


def test_helper_locals_go_with_what_used_them(tmp_path):
    """A local only the moved registrations used (tunable = dict(...)) goes too, and so does an
    __init__ left with nothing else."""
    path = _write(tmp_path, """
        from pythonfmu3 import Fmi3Slave, Fmi3Causality, Fmi3Variability, Float64

        class M(Fmi3Slave):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                tunable = dict(causality=Fmi3Causality.parameter, variability=Fmi3Variability.tunable)
                self.a = 1.0
                self.b = 2.0
                self.register_variable(Float64("a", start=1.0, **tunable))
                self.register_variable(Float64("b", start=2.0, **tunable))

            def do_step(self, t, dt):
                return True
        """)
    text = migrate_source(path).text
    assert "tunable = dict" not in text and "def __init__" not in text
    assert "a: float = Parameter(1.0, tunable=True)" in text
