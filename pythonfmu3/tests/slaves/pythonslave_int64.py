from pythonfmu3 import Fmi3Causality, Fmi3Slave, Fmi3Variability, Float64, Int64, UInt64


class Int64Slave(Fmi3Slave):
    """64-bit integer variables, for the native wrapper tests (test_wrapper_ctypes.py)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.time = 0.0
        self.i64 = -5
        self.u64 = 7
        self.doubled = 0
        self.register_variable(Float64("time", causality=Fmi3Causality.independent,
                                       variability=Fmi3Variability.continuous))
        self.register_variable(Int64("i64", causality=Fmi3Causality.parameter,
                                     variability=Fmi3Variability.tunable, start=-5))
        self.register_variable(UInt64("u64", causality=Fmi3Causality.parameter,
                                      variability=Fmi3Variability.tunable, start=7))
        self.register_variable(Int64("doubled", causality=Fmi3Causality.output))

    def do_step(self, current_time, step_size):
        self.doubled = 2 * self.i64
        self.time = current_time + step_size
        return True
