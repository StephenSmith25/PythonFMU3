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
