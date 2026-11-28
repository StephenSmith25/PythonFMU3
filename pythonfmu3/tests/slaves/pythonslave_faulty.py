"""A model whose callbacks fail on demand, for the native wrapper's error-path tests.

The ctypes driver runs in the same process as the model, so it picks the failure through
the PYTHONFMU3_FAULT environment variable:

- a method name (e.g. "get_float64", "do_step"): that method raises RuntimeError
- "bad_list": get_event_indicators returns an int instead of a list
- "step_warning" / "step_bad_status": do_step returns a result whose status is a
  warning / not a number
- "next_event" / "bad_next_event": update_discrete_states reports a next event time
  that is valid / not a number
- "not_bytes": _fmu_state_to_bytes returns a str
- "log": every callback logs messages in several categories and statuses
"""
import os
from types import SimpleNamespace

from pythonfmu3 import (Boolean, CoSimulation, Fmi3Causality, Fmi3Initial, Fmi3SlaveBase,
                        Fmi3Status, Fmi3StepResult, Fmi3Variability, Float64, Int32, Int64,
                        ModelExchange, String, UInt64)
from pythonfmu3.modelexchange import Fmi3UpdateDiscreteStatesResult


def fault():
    return os.environ.get("PYTHONFMU3_FAULT", "")


def failing(name):
    """Wrap the base class method `name` so it raises when PYTHONFMU3_FAULT == name."""
    def method(self, *args):
        if fault() == name:
            raise RuntimeError(f"injected failure in {name}")
        return getattr(super(Faulty, self), name)(*args)
    method.__name__ = name
    return method


class Faulty(Fmi3SlaveBase, ModelExchange, CoSimulation):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.time = 0.0
        self.x = 1.0
        self.derx = -1.0
        self.i = 1
        self.i64 = 2
        self.u64 = 3
        self.b = False
        self.s = "s"
        self.register_variable(Float64("time", causality=Fmi3Causality.independent,
                                       variability=Fmi3Variability.continuous))
        self.register_variable(Float64("x", causality=Fmi3Causality.output, start=1.0,
                                       variability=Fmi3Variability.continuous, initial=Fmi3Initial.exact))
        self.register_variable(Float64("derx", causality=Fmi3Causality.local,
                                       variability=Fmi3Variability.continuous, derivative=1))
        for var in (Int32("i", causality=Fmi3Causality.parameter, variability=Fmi3Variability.tunable),
                    Int64("i64", causality=Fmi3Causality.parameter, variability=Fmi3Variability.tunable),
                    UInt64("u64", causality=Fmi3Causality.parameter, variability=Fmi3Variability.tunable),
                    Boolean("b", causality=Fmi3Causality.parameter, variability=Fmi3Variability.tunable),
                    String("s", causality=Fmi3Causality.parameter, variability=Fmi3Variability.tunable)):
            self.register_variable(var)
        self._log("constructed")

    def _log(self, where):
        if fault() == "log":
            self.log(f"{where}: info")
            self.log(f"{where}: warning", status=Fmi3Status.warning)
            self.log(f"{where}: custom", category="logCustom")
            self.log(f"{where}: debug", debug=True)
            self.log(f"{where}: non-ascii °C ✓")


    def get_continuous_state_derivatives(self):
        if fault() == "get_continuous_state_derivatives":
            raise RuntimeError("injected failure in get_continuous_state_derivatives")
        self.derx = -self.x
        return [self.derx]

    def get_event_indicators(self):
        if fault() == "get_event_indicators":
            raise RuntimeError("injected failure in get_event_indicators")
        if fault() == "bad_list":
            return 5
        return []

    def update_discrete_states(self):
        f = fault()
        if f == "update_discrete_states":
            raise RuntimeError("injected failure in update_discrete_states")
        if f == "next_event":
            return Fmi3UpdateDiscreteStatesResult(nextEventTimeDefined=True, nextEventTime=2.5)
        if f == "bad_next_event":
            return SimpleNamespace(discreteStatesNeedUpdate=False, terminateSimulation=False,
                                   nominalContinuousStatesChanged=False, valuesOfContinuousStatesChanged=False,
                                   nextEventTimeDefined=True, nextEventTime="soon")
        return Fmi3UpdateDiscreteStatesResult()

    def do_step(self, current_time, step_size):
        f = fault()
        self._log("do_step")
        if f == "do_step":
            raise RuntimeError("injected failure in do_step")
        self.time = current_time + step_size
        if f == "step_warning":
            return Fmi3StepResult(status=Fmi3Status.warning)
        if f == "step_bad_status":
            return SimpleNamespace(status="not a status")
        return True

    @staticmethod
    def _fmu_state_to_bytes(state):
        if fault() == "_fmu_state_to_bytes":
            raise RuntimeError("injected failure in _fmu_state_to_bytes")
        if fault() == "not_bytes":
            return "a str, not bytes"
        return Fmi3SlaveBase._fmu_state_to_bytes(state)

    @staticmethod
    def _fmu_state_from_bytes(data):
        if fault() == "_fmu_state_from_bytes":
            raise RuntimeError("injected failure in _fmu_state_from_bytes")
        return Fmi3SlaveBase._fmu_state_from_bytes(data)


# Methods the wrapper calls; each can be made to fail
for _name in ("enter_initialization_mode", "exit_initialization_mode", "terminate",
              "get_float64", "get_int32", "get_int64", "get_uint64", "get_boolean", "get_string",
              "set_float64", "set_int32", "set_int64", "set_uint64", "set_boolean", "set_string",
              "_get_fmu_state", "_set_fmu_state", "get_continuous_states", "set_continuous_states",
              "get_number_of_continuous_states", "get_number_of_event_indicators", "set_time",
              "get_nominals_of_continuous_states"):
    setattr(Faulty, _name, failing(_name))
