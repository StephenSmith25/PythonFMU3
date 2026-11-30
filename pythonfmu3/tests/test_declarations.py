"""Variables declared at class level (Input, Output, Parameter, Local, Constant, State)."""
import importlib.util
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest

from pythonfmu3 import (Constant, Fmi3Causality, Fmi3Initial, Fmi3Slave, Fmi3SlaveBase, Fmi3Variability,
                        Float64, Input, Int32, Int64, Local, ModelExchange, Output, Parameter, State, String)
from pythonfmu3.builder import FmuBuilder
from pythonfmu3.declarations import derivative_unit, make_unit, parse_unit

HERE = Path(__file__).parent
EXAMPLES = HERE.parents[1] / "examples"
# examples/ is in the repository, not in the installed package (conda-forge tests that)
needs_examples = pytest.mark.skipif(not EXAMPLES.is_dir(), reason="examples/ is only in a source checkout")


def by_name(model):
    return {v.name: v for v in model.vars.values()}


def xml_of(model):
    from xml.etree.ElementTree import tostring
    return tostring(model.to_xml()).decode()


# --- what each helper registers --------------------------------------------------------------

class Everything(Fmi3Slave):
    """A model with one of each (the docstring is just a docstring)."""

    author = "Example Ltd"
    version = "2.1"
    description = "One of each"

    u: float = Input(1.5, unit="kg/s", description="mass flow")
    n: int = Input(3)
    flag: bool = Input(True)
    label: str = Input("hi")
    y: float = Output(0.0, unit="W")
    count: int = Output()
    k: float = Parameter(2.0)
    gain: float = Parameter(0.5, tunable=True)
    scratch: float = Local(4.0)
    pi: float = Constant(3.14)
    big: int = Output(7, type=Int64)

    def do_step(self, t, dt):
        self.y = self.k * self.u
        return True


def test_helpers_set_causality_variability_and_type():
    m = Everything(instance_name="i")
    v = by_name(m)
    expected = {
        "time": (Float64, Fmi3Causality.independent, Fmi3Variability.continuous),
        "u": (Float64, Fmi3Causality.input, Fmi3Variability.continuous),
        "n": (Int32, Fmi3Causality.input, Fmi3Variability.discrete),
        "label": (String, Fmi3Causality.input, Fmi3Variability.discrete),
        "y": (Float64, Fmi3Causality.output, Fmi3Variability.continuous),
        "count": (Int32, Fmi3Causality.output, Fmi3Variability.discrete),
        "k": (Float64, Fmi3Causality.parameter, Fmi3Variability.fixed),
        "gain": (Float64, Fmi3Causality.parameter, Fmi3Variability.tunable),
        "scratch": (Float64, Fmi3Causality.local, Fmi3Variability.continuous),
        "pi": (Float64, Fmi3Causality.local, Fmi3Variability.constant),
        "big": (Int64, Fmi3Causality.output, Fmi3Variability.discrete),
    }
    for name, (cls, causality, variability) in expected.items():
        assert type(v[name]) is cls, name
        assert (v[name].causality, v[name].variability) == (causality, variability), name
    assert v["flag"].__class__.__name__ == "Boolean"
    # declaration order, time first
    assert list(v) == ["time", "u", "n", "flag", "label", "y", "count", "k", "gain", "scratch", "pi", "big"]
    assert [x.value_reference for x in v.values()] == list(range(12))
    assert v["u"].unit == "kg/s" and v["u"].description == "mass flow"


def test_values_are_plain_attributes_and_reach_the_fmi_interface():
    m = Everything(instance_name="i")
    assert type(m.u) is float and m.u == 1.5
    assert m.count == 0 and m.label == "hi" and m.flag is True
    vr = {name: var.value_reference for name, var in by_name(m).items()}
    m.set_float64([vr["u"]], [4.0])
    m.do_step(0.0, 1.0)
    assert m.get_float64([vr["y"]]) == [8.0]
    m.set_int32([vr["n"]], [9])
    assert m.n == 9
    assert by_name(m)["pi"].setter is None  # constants can't be set


def test_metadata_from_the_class():
    m = Everything(instance_name="i")
    assert m.description == "One of each"
    assert (m.author, m.version, m.license) == ("Example Ltd", "2.1", None)
    x = xml_of(m)
    assert 'description="One of each"' in x and 'author="Example Ltd"' in x


def test_model_description_start_values_and_units():
    x = xml_of(Everything(instance_name="i"))
    assert '<Float64 name="u" valueReference="1" description="mass flow" causality="input" ' \
           'variability="continuous" start="1.5" unit="kg/s" />' in x
    assert 'name="y" valueReference="5" causality="output" variability="continuous" unit="W"' in x
    assert '<Unit name="kg/s"><BaseUnit kg="1" s="-1" /></Unit>' in x
    assert '<Unit name="W"><BaseUnit kg="1" m="2" s="-3" /></Unit>' in x


def test_annotation_decides_between_int_and_float():
    class M(Fmi3Slave):
        a: float = Output(1)          # an int default, but declared float
        b = Output(1)                 # no annotation: from the default
        c = Output(1.0)
        d = Output(True)              # bool, not int

        def do_step(self, t, dt):
            return True

    m = M(instance_name="i")
    v = by_name(m)
    assert type(v["a"]) is Float64 and type(m.a) is float
    assert type(v["b"]) is Int32 and type(v["c"]) is Float64
    assert v["d"].__class__.__name__ == "Boolean" and m.d is True


def test_string_annotations(tmp_path):
    """`from __future__ import annotations` turns annotations into strings."""
    module = tmp_path / "future_model.py"
    module.write_text(
        "from __future__ import annotations\n"
        "from pythonfmu3 import Fmi3Slave, Output\n"
        "class M(Fmi3Slave):\n"
        "    a: float = Output(1)\n"
        "    b: Undefined = Output(2)\n"     # never evaluated; the default decides
        "    def do_step(self, t, dt):\n"
        "        return True\n")
    spec = importlib.util.spec_from_file_location("future_model", module)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    v = by_name(mod.M(instance_name="i"))
    assert type(v["a"]) is Float64 and type(v["b"]) is Int32


# --- arrays -----------------------------------------------------------------------------------

class Arrays(Fmi3Slave):
    T_wall: np.ndarray = Input(np.full(4, 300.0), unit="K")
    htc: np.ndarray = Output(np.zeros((2, 3)))
    ids: np.ndarray = Output(np.arange(3, dtype=np.int32))
    listed = Input([1.0, 2.0])
    mask = Output(np.array([True, False]))
    big = Output(np.array([1, 2], dtype=np.uint64))

    def do_step(self, t, dt):
        self.htc[:] = self.T_wall.sum()
        return True


def test_arrays():
    a, b = Arrays(instance_name="a"), Arrays(instance_name="b")
    assert a.T_wall is not b.T_wall          # each instance has its own copy
    a.T_wall[0] = 0.0
    assert b.T_wall[0] == 300.0
    assert Arrays.T_wall.default[0] == 300.0  # and the declaration is untouched
    v = by_name(a)
    assert [d.start for d in v["htc"].dimensions] == ["2", "3"]
    assert type(v["ids"]) is Int32 and type(v["listed"]) is Float64
    assert (v["mask"].__class__.__name__, v["big"].__class__.__name__) == ("Boolean", "UInt64")
    # the Float64 array fast path applies
    assert v["T_wall"]._array_source == (a, "T_wall") and v["T_wall"]._array_target
    a.set_float64([v["T_wall"].value_reference], [1.0, 2.0, 3.0, 4.0])
    assert a.T_wall.shape == (4,) and a.T_wall.sum() == 10.0
    a.do_step(0.0, 1.0)
    assert a.get_float64([v["htc"].value_reference]) == [10.0] * 6


# --- model exchange ---------------------------------------------------------------------------

def test_state_creates_its_derivative():
    class Decay(Fmi3SlaveBase, ModelExchange):
        x: float = State(1.0, unit="m")
        k: float = Parameter(0.5, unit="1/s")

        def get_continuous_state_derivatives(self):
            self.der_x = -self.k * self.x
            return [self.der_x]

    m = Decay(instance_name="i")
    v = by_name(m)
    assert list(v) == ["time", "x", "der(x)", "k"]
    assert v["x"].initial == Fmi3Initial.exact and v["x"].causality == Fmi3Causality.output
    assert v["der(x)"].derivative == v["x"].value_reference and v["der(x)"].unit == "m/s"
    assert m.get_continuous_states() == [1.0]
    m.set_continuous_states([4.0])
    assert m.x == 4.0 and m.get_continuous_state_derivatives() == [-2.0]
    assert m.get_float64([v["der(x)"].value_reference]) == [-2.0]
    assert m.get_number_of_continuous_states() == 1


@needs_examples
def test_bouncing_ball_model_description_matches_the_old_style():
    def load(name):
        spec = importlib.util.spec_from_file_location(name, EXAMPLES / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.BouncingBall(instance_name="i")

    old, new = load("bouncingBall_me"), load("bouncingBall_me_declared")
    rename = {"ball.derh": "der(ball.h)", "ball.derv": "der(ball.v)"}
    assert len(old.vars) == len(new.vars)
    for (vr_o, o), (vr_n, n) in zip(old.vars.items(), new.vars.items()):
        assert vr_o == vr_n and rename.get(o.name, o.name) == n.name
        assert (type(o), o.variability, o.initial, getattr(o, "derivative", None), getattr(o, "unit", None)) == \
               (type(n), n.variability, n.initial, getattr(n, "derivative", None), getattr(n, "unit", None))
    assert old.event_indicators == new.event_indicators == [1]
    assert old.units.keys() == new.units.keys()


# --- inheritance and mixing with register_variable ---------------------------------------------

class Base(Fmi3Slave):
    a: float = Input(1.0)
    b: float = Output(2.0)

    def do_step(self, t, dt):
        return True


class Child(Base):
    c: float = Output(3.0)
    a: float = Input(10.0)          # redeclared: keeps its place, takes the new default


def test_inheritance():
    m = Child(instance_name="i")
    assert list(by_name(m)) == ["time", "a", "b", "c"]
    assert m.a == 10.0
    assert list(by_name(Base(instance_name="j"))) == ["time", "a", "b"]


def test_mixing_with_register_variable():
    class Mixed(Fmi3Slave):
        n_layers: int = Parameter(3)

        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            for k in range(self.n_layers):
                setattr(self, f"q{k}", float(k))
                self.register_variable(Float64(f"q{k}", causality=Fmi3Causality.output))

        def do_step(self, t, dt):
            return True

    m = Mixed(instance_name="i")
    assert list(by_name(m)) == ["time", "n_layers", "q0", "q1", "q2"]
    assert m.get_float64([4]) == [2.0]


def test_registering_a_declared_name_again_is_an_error():
    class Twice(Fmi3Slave):
        y: float = Output(0.0)

        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.register_variable(Float64("y", causality=Fmi3Causality.output))

        def do_step(self, t, dt):
            return True

    with pytest.raises(ValueError, match="'y' is already declared"):
        Twice(instance_name="i")

    class TimeAgain(Fmi3Slave):
        y: float = Output(0.0)

        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.register_variable(Float64("time", causality=Fmi3Causality.independent))

        def do_step(self, t, dt):
            return True

    with pytest.raises(ValueError, match="time is registered automatically"):
        TimeAgain(instance_name="i")


def test_old_style_models_are_unchanged():
    class Old(Fmi3Slave):
        """Docstring that must not become the description."""

        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.y = 1.0
            self.register_variable(Float64("y", causality=Fmi3Causality.output))
            self.register_variable(Float64("y", causality=Fmi3Causality.output))  # duplicates: as before

        def do_step(self, t, dt):
            return True

    m = Old(instance_name="i")
    assert list(m.vars) == [0, 1] and not hasattr(m, "time")
    assert m.description is None


# --- mistakes caught when the class is defined -------------------------------------------------

def _define(body: str):
    namespace = dict(Fmi3Slave=Fmi3Slave, Fmi3SlaveBase=Fmi3SlaveBase, ModelExchange=ModelExchange,
                     Input=Input, Output=Output, State=State, Local=Local, np=np, String=String)
    exec(f"class M(Fmi3Slave):\n{body}\n    def do_step(self, t, dt):\n        return True\n", namespace)


@pytest.mark.parametrize("body, message", [
    ("    description: str = Output('x')", "used by Fmi3SlaveBase"),
    ("    time: float = Output(0.0)", "time is registered automatically"),
    ("    units: float = Output(0.0)", "used by Fmi3SlaveBase"),
    ("    a = b = Output(0.0)", "already a"),
    ("    a: float = Output(0.0, name='z')\n    b: float = Output(0.0, name='z')", "two variables are named 'z'"),
    ("    x: int = State(1)", "must be a scalar float"),
    ("    x: float = State(1.0)\n    der_x: float = Local(0.0)", "State creates self.der_x"),
    ("    x: float = State(1.0, der_attr='d')\n    y: float = State(1.0, der_attr='d')", "State creates self.d"),
    ("    n: int = Output(1, unit='m')", "only Float64 variables have a unit"),
    ("    w = Output()", "can't tell the FMI type"),
    ("    s = Output(np.array(['a', 'b']))", "no FMI type for numpy dtype"),
    ("    e = Output(np.zeros(0))", "at least one element"),
    ("    t = Output(1.0, type=list)", "type must be one of"),
])
def test_definition_errors(body, message):
    with pytest.raises((TypeError, RuntimeError)) as caught:
        _define(body)
    # Python 3.11 wraps an error raised in __set_name__ in a RuntimeError ("Error calling
    # __set_name__ ..."), with ours as its cause; 3.12 and later raise ours directly
    error = caught.value
    messages = [str(error)] + ([str(error.__cause__)] if isinstance(error, RuntimeError) and error.__cause__ else [])
    assert any(re.search(message, m) for m in messages), messages


def test_string_arrays_and_repr():
    with pytest.raises(TypeError, match="String arrays"):
        _define("    s = Output(np.array(['a']), type=String)")
    assert repr(Output(1.0)) == "Declaration(None, default=1.0)"


def test_overriding_a_helper_default():
    class M(Fmi3Slave):
        a: float = Output(0.0, causality=Fmi3Causality.local, initial=Fmi3Initial.exact)
        b: float = Input(0.0, variability=Fmi3Variability.discrete, description="sampled")

        def do_step(self, t, dt):
            return True

    v = by_name(M(instance_name="i"))
    assert (v["a"].causality, v["a"].initial) == (Fmi3Causality.local, Fmi3Initial.exact)
    assert (v["b"].variability, v["b"].description) == (Fmi3Variability.discrete, "sampled")


# --- units ------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, factor, offset, dims", [
    ("m", 1.0, 0.0, {"m": 1}),
    ("m/s2", 1.0, 0.0, {"m": 1, "s": -2}),
    ("W/(m2.K)", 1.0, 0.0, {"kg": 1, "s": -3, "K": -1}),
    ("kg/s", 1.0, 0.0, {"kg": 1, "s": -1}),
    ("kPa", 1e3, 0.0, {"kg": 1, "m": -1, "s": -2}),
    ("mm", 1e-3, 0.0, {"m": 1}),
    ("L/min", 1e-3 / 60, 0.0, {"m": 3, "s": -1}),
    ("1/s", 1.0, 0.0, {"s": -1}),
    ("N.m", 1.0, 0.0, {"kg": 1, "m": 2, "s": -2}),
    ("m^2*s^-1", 1.0, 0.0, {"m": 2, "s": -1}),
    ("degC", 1.0, 273.15, {"K": 1}),
    ("J/(kg.K)", 1.0, 0.0, {"m": 2, "s": -2, "K": -1}),
])
def test_parse_unit(text, factor, offset, dims):
    f, o, d = parse_unit(text)
    assert f == pytest.approx(factor) and o == offset and d == dims


@pytest.mark.parametrize("text", ["furlong", "m/", "(m", "degC/s", "m)"])
def test_unknown_units_are_named_only(text):
    assert parse_unit(text) is None
    unit = make_unit(text)
    assert unit.name == text and unit._base_unit.units == {}


@pytest.mark.parametrize("unit, der", [("m", "m/s"), ("m/s", "m/s2"), ("m/s2", "m/s3"), ("K", "K/s"),
                                       ("W/(m2.K)", "(W/(m2.K))/s"), ("kg/m3", "(kg/m3)/s")])
def test_derivative_unit(unit, der):
    assert derivative_unit(unit) == der
    assert parse_unit(der) is not None


# --- built FMUs: the declared bouncing balls behave exactly like the old ones ----------------------

needs_wrapper = pytest.mark.skipif(
    not FmuBuilder.has_binary() or not sys.platform.startswith("linux"),
    reason="needs the compiled wrapper (ctypes driver is Linux-only)",
)


def _trajectory(script: Path, scenario: str, dest: Path):
    fmu = FmuBuilder.build_FMU(script, dest=dest)
    with zipfile.ZipFile(fmu) as z:
        z.extractall(dest / "x")
    proc = subprocess.run([sys.executable, str(HERE / "fmi3_ctypes_driver.py"), scenario, str(dest / "x")],
                          capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0 and f"OK {scenario}" in proc.stdout, proc.stdout + proc.stderr
    return [line for line in proc.stdout.splitlines() if line.startswith("ROW")]


@needs_wrapper
@needs_examples
@pytest.mark.parametrize("old, new, scenario", [
    ("bouncingBall", "bouncingBall_declared", "bouncing_ball_cs"),
    ("bouncingBall_me", "bouncingBall_me_declared", "bouncing_ball_me"),
])
def test_declared_bouncing_ball_fmu_matches_the_old_one(tmp_path, old, new, scenario):
    rows_old = _trajectory(EXAMPLES / f"{old}.py", scenario, tmp_path / "old")
    rows_new = _trajectory(EXAMPLES / f"{new}.py", scenario, tmp_path / "new")
    assert len(rows_new) >= 300
    assert rows_new == rows_old          # bit for bit
