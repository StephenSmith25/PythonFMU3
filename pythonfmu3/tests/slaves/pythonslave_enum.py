import enum

from pythonfmu3 import (EnumerationType, Enumeration, Fmi3Causality, Fmi3Initial, Fmi3Slave,
                        Fmi3Variability, Float64, Float64Type)

Mode = enum.Enum("Mode", {"Off": 1, "Heat": 2, "Cool": 3})


class EnumSlave(Fmi3Slave):
    """An Enumeration input and a declared Float64 type, for the wrapper and XML tests."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.time = 0.0
        self.mode = Mode.Off
        self.power = 0.0
        self.register_variable(Float64("time", causality=Fmi3Causality.independent,
                                       variability=Fmi3Variability.continuous))
        self.register_variable(
            Enumeration("mode", start=1, causality=Fmi3Causality.input,
                        getter=lambda: self.mode.value,
                        setter=lambda v: setattr(self, "mode", Mode(v))),
            var_type=EnumerationType(name="Mode", values=Mode))
        self.register_variable(
            Float64("power", causality=Fmi3Causality.output, initial=Fmi3Initial.calculated),
            var_type=Float64Type(name="Power", unit="W", quantity="Power"))

    def do_step(self, current_time, step_size):
        self.power = {Mode.Off: 0.0, Mode.Heat: 1000.0, Mode.Cool: -500.0}[self.mode]
        self.time = current_time + step_size
        return True
