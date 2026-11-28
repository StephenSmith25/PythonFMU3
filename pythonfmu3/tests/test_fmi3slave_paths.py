"""Fmi3SlaveBase paths the FMU-level tests don't reach: model metadata and the default
experiment in the model description, array-valued integer and boolean variables, array
continuous states, FMU state round trips, type errors and logging."""
from xml.etree.ElementTree import tostring

import numpy as np
import pytest

from pythonfmu3 import (Boolean, CoSimulation, DefaultExperiment, Dimension, Fmi3Causality,
                        Fmi3Initial, Fmi3Slave, Fmi3SlaveBase, Fmi3Status, Fmi3Variability,
                        Float64, Int32, Int64, ModelExchange, UInt64)
from pythonfmu3.logmsg import LogMsg


def time_var():
    return Float64("time", causality=Fmi3Causality.independent, variability=Fmi3Variability.continuous)


class Arrays(Fmi3Slave):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.time = 0.0
        self.i32 = np.array([1, 2, 3], dtype=np.int32)
        self.i64 = np.array([4, 5], dtype=np.int64)
        self.u64 = np.array([6, 7], dtype=np.uint64)
        self.flags = np.array([True, False])
        self.scalar = 9
        self.register_variable(time_var())
        for cls, name, n in [(Int32, "i32", 3), (Int64, "i64", 2), (UInt64, "u64", 2), (Boolean, "flags", 2)]:
            self.register_variable(cls(name, causality=Fmi3Causality.parameter,
                                       variability=Fmi3Variability.tunable, dimensions=[Dimension(start=str(n))]))
        self.register_variable(Int64("scalar", causality=Fmi3Causality.parameter,
                                     variability=Fmi3Variability.tunable))

    def do_step(self, t, dt):
        return True


def vr(slave, name):
    return next(v.value_reference for v in slave.vars.values() if v.name == name)


def test_metadata_and_default_experiment_in_model_description():
    class Meta(Fmi3Slave):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.license = "MIT"
            self.version = "2.1"
            self.copyright = "Stephen Smith"
            self.default_experiment = DefaultExperiment(start_time=0.0, stop_time=10.0,
                                                        step_size=0.01, tolerance=1e-6)
            self.time = 0.0
            self.register_variable(time_var())

        def do_step(self, t, dt):
            return True

    xml = Meta(instance_name="m").to_xml()
    assert {k: xml.get(k) for k in ("license", "version", "copyright")} == {
        "license": "MIT", "version": "2.1", "copyright": "Stephen Smith"}
    exp = xml.find("DefaultExperiment")
    assert exp.attrib == {"startTime": "0.0", "stopTime": "10.0", "stepSize": "0.01", "tolerance": "1e-06"}


def test_partial_default_experiment_writes_only_what_is_set():
    class Partial(Fmi3Slave):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.default_experiment = DefaultExperiment(stop_time=5)
            self.time = 0.0
            self.register_variable(time_var())

        def do_step(self, t, dt):
            return True

    xml = Partial(instance_name="p").to_xml()
    assert xml.find("DefaultExperiment").attrib == {"stopTime": "5"}
    assert xml.get("license") is None


def test_array_integer_and_boolean_round_trips():
    s = Arrays(instance_name="a")
    assert s.get_int32([vr(s, "i32")]) == [1, 2, 3]
    assert s.get_int64([vr(s, "i64"), vr(s, "scalar")]) == [4, 5, 9]
    assert [v.value for v in s.get_uint64([vr(s, "u64")])] == [6, 7]
    assert s.get_boolean([vr(s, "flags")]) == [True, False]

    s.set_int32([vr(s, "i32")], [10, 20, 30])
    s.set_int64([vr(s, "i64"), vr(s, "scalar")], [-1, -2, 2 ** 40])
    s.set_uint64([vr(s, "u64")], [2 ** 63, 1])
    s.set_boolean([vr(s, "flags")], [False, True])
    assert s.i32.tolist() == [10, 20, 30] and s.i32.shape == (3,)
    assert s.i64.tolist() == [-1, -2] and s.scalar == 2 ** 40
    assert s.u64.tolist() == [2 ** 63, 1]
    assert s.flags.tolist() == [False, True]


@pytest.mark.parametrize("method, args", [
    ("get_int64", ()), ("set_int64", ([1],)),
])
def test_int64_access_to_a_float_variable_is_a_type_error(method, args):
    s = Arrays(instance_name="a")
    with pytest.raises(TypeError, match="not of type Int64"):
        getattr(s, method)([vr(s, "time")], *args)


def test_fmu_state_round_trip_includes_plain_attributes():
    s = Arrays(instance_name="a")
    state = s._get_fmu_state()
    state["extra"] = 42                     # not a model variable: restored as an attribute
    data = Fmi3SlaveBase._fmu_state_to_bytes({k: (v.tolist() if hasattr(v, "tolist") else v)
                                              for k, v in state.items()})
    s.set_int64([vr(s, "scalar")], [0])
    s._set_fmu_state(Fmi3SlaveBase._fmu_state_from_bytes(data))
    assert s.scalar == 9 and s.extra == 42


class ArrayState(Fmi3SlaveBase, ModelExchange, CoSimulation):
    """Three temperatures as one array state, like the pipe model's segments."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.time = 0.0
        self.T = np.array([300.0, 310.0, 320.0])
        self.dT = np.zeros(3)
        self.h = 1.0
        self.register_variable(time_var())
        self.register_variable(Float64("T", causality=Fmi3Causality.output, variability=Fmi3Variability.continuous,
                                       initial=Fmi3Initial.exact, dimensions=[Dimension(start="3")]))
        self.register_variable(Float64("dT", causality=Fmi3Causality.local, variability=Fmi3Variability.continuous,
                                       derivative=vr(self, "T"), dimensions=[Dimension(start="3")]))
        self.register_variable(Float64("h", causality=Fmi3Causality.output, variability=Fmi3Variability.continuous,
                                       initial=Fmi3Initial.exact))
        self.register_variable(Float64("dh", causality=Fmi3Causality.local, variability=Fmi3Variability.continuous,
                                       derivative=vr(self, "h")), )
        self.dh = 0.0

    def get_continuous_state_derivatives(self):
        self.dT = 290.0 - self.T
        self.dh = -self.h
        return self.dT.tolist() + [self.dh]

    def do_step(self, t, dt):
        return True


def test_array_continuous_states():
    s = ArrayState(instance_name="me")
    assert s.get_number_of_continuous_states() == 2           # two state variables ...
    assert s.get_continuous_states() == [300.0, 310.0, 320.0, 1.0]   # ... four values
    s.set_continuous_states([295.0, 296.0, 297.0, 0.5])
    assert s.T.tolist() == [295.0, 296.0, 297.0] and s.h == 0.5
    assert s.get_continuous_state_derivatives() == [-5.0, -6.0, -7.0, -0.5]
    s.set_time(1.5)
    assert s.time == 1.5
    assert s.get_nominals_of_continuous_states(4) == [1.0] * 4


def test_model_exchange_requires_time():
    class NoTime(Fmi3SlaveBase, ModelExchange):
        def get_continuous_state_derivatives(self):
            return []

    with pytest.raises(AttributeError, match="must define 'self.time'"):
        NoTime(instance_name="x")


def test_log_queue_and_message_text():
    s = Arrays(instance_name="a")
    s.log("plain")                                    # no logStatusOk category: logAll
    s.log("careful", status=Fmi3Status.warning)
    s.log("odd", status=Fmi3Status.discard)
    s.log("mine", category="logCustom", debug=True)
    msgs = s._get_log_queue()
    assert [(m.category, m.debug) for m in msgs] == [
        ("logAll", False), ("logStatusWarning", False), ("logStatusDiscard", False), ("logCustom", True)]
    assert repr(msgs[1]) == "LogMsg(status=1, category=logStatusWarning, msg=careful, debug=False)"
    assert str(LogMsg(0, "c", "m", True)).endswith("debug=True)")


def test_model_description_lists_event_indicators_and_units():
    from pythonfmu3 import BaseUnit, Unit

    class Events(Fmi3Slave):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.time = 0.0
            self.z = 0.0
            self.register_units([Unit(name="K", baseUnit=BaseUnit(K=1))])
            self.register_variable(time_var())
            self.register_variable(Float64("z", causality=Fmi3Causality.output, unit="K"),
                                   has_event_indicator=True)

        def do_step(self, t, dt):
            return True

    s = Events(instance_name="e")
    assert s.get_number_of_event_indicators() == 1
    xml = s.to_xml()
    assert xml.find("ModelStructure/EventIndicator").get("valueReference") == str(vr(s, "z"))
    assert xml.find("UnitDefinitions/Unit").get("name") == "K"
    assert b"<BaseUnit" in tostring(xml)
