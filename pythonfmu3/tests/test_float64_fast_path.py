"""The Float64 array fast path (_get_float64_values / _set_float64_values) gives exactly what
get_float64 / set_float64 give, and falls back to them whenever it doesn't apply."""
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

from pythonfmu3 import Dimension, Fmi3Causality, Fmi3Slave, Fmi3Variability, Float64
from pythonfmu3 import fmi3slave

sys.path.insert(0, str(Path(__file__).parent / "slaves"))
from pythonslave_float64_arrays import Float64Arrays  # noqa: E402

A, S, C_, FLAG, M = 1, 2, 3, 4, 5


def as_bytes(values):
    return struct.pack(f"<{len(values)}d", *values)


@pytest.fixture
def model():
    m = Float64Arrays(instance_name="m")
    m.a = np.array([1.0, float("nan"), -0.0, 4.0])
    m.s = 2.5
    m._c = [7.0, 8.0, 9.0]
    m.m = np.arange(6.0).reshape(2, 3)
    return m


@pytest.mark.parametrize("vrs", [[A], [M], [S, A], [M, C_, S, A], [C_, M], [A, A]])
def test_get_matches_get_float64_bit_for_bit(model, vrs):
    fast = model._get_float64_values(vrs)
    assert isinstance(fast, bytes)
    assert fast == as_bytes(model.get_float64(vrs))


def test_get_without_arrays_returns_the_plain_list(model):
    assert model._get_float64_values([S]) == [2.5]
    assert model._get_float64_values([C_]) == [7.0, 8.0, 9.0]     # custom getter only


@pytest.mark.parametrize("vrs, values", [
    ([A], [1.0, 2.0, 3.0, 4.0]),
    ([S, A, C_], [0.5, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]),
    ([M, S], [6.0, 5.0, 4.0, 3.0, 2.0, 1.0, 9.5]),
])
def test_set_matches_set_float64(vrs, values):
    fast, slow = Float64Arrays(instance_name="f"), Float64Arrays(instance_name="s")
    fast._set_float64_values(vrs, as_bytes(values))
    slow.set_float64(vrs, values)
    for name in ("a", "s", "_c", "m"):
        assert np.array_equal(np.asarray(getattr(fast, name)), np.asarray(getattr(slow, name))), name
    assert fast.m.shape == (2, 3) and fast.a.dtype == np.float64
    assert type(fast.s) is float


def test_set_copies_out_of_the_wrapper_buffer(model):
    data = as_bytes([1.0, 2.0, 3.0, 4.0])
    model._set_float64_values([A], data)
    model.a[0] = 99.0                     # raises if it were a view of the read-only bytes
    assert data == as_bytes([1.0, 2.0, 3.0, 4.0]) and model.a.tolist() == [99.0, 2.0, 3.0, 4.0]


def test_custom_setter_still_gets_a_list(model):
    model._set_float64_values([A, C_], as_bytes([0.0] * 4 + [1.0, 2.0, 3.0]))
    assert model.c_was_list and model._c == [1.0, 2.0, 3.0]


def test_falls_back_without_numpy(model, monkeypatch):
    monkeypatch.setattr(fmi3slave, "_NUMPY", [None])
    assert model._get_float64_values([S, C_]) == model.get_float64([S, C_])
    model._set_float64_values([S, C_], as_bytes([3.0, 4.0, 5.0, 6.0]))
    assert model.s == 3.0 and model._c == [4.0, 5.0, 6.0]


def test_subclass_overriding_get_and_set_float64_is_still_called():
    calls = []

    class Custom(Fmi3Slave):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.time = 0.0
            self.x = np.zeros(3)
            self.register_variable(Float64("time", causality=Fmi3Causality.independent,
                                           variability=Fmi3Variability.continuous))
            self.register_variable(Float64("x", causality=Fmi3Causality.parameter,
                                           variability=Fmi3Variability.tunable, dimensions=[Dimension(start="3")]))

        def get_float64(self, vrs):
            calls.append("get")
            return super().get_float64(vrs)

        def set_float64(self, vrs, values):
            calls.append("set")
            return super().set_float64(vrs, values)

        def do_step(self, t, dt):
            return True

    m = Custom(instance_name="c")
    m._set_float64_values([1], as_bytes([1.0, 2.0, 3.0]))
    assert m._get_float64_values([1]) == [1.0, 2.0, 3.0]
    assert calls == ["set", "get"]


def test_non_float64_variable_raises_the_usual_type_error(model):
    with pytest.raises(TypeError, match="not of type Float64"):
        model._get_float64_values([A, FLAG])
    with pytest.raises(TypeError, match="not of type Float64"):
        model._set_float64_values([A, FLAG], as_bytes([0.0] * 5))
