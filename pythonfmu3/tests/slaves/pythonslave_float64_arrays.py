"""Float64 arrays with default and custom accessors next to a scalar, for the wrapper's
array fast path (test_wrapper_ctypes.py). VRs: time 0, a 1 (4 values), s 2, c 3 (3 values),
c_was_list 4, m 5 (a 2x3 matrix)."""
import numpy as np

from pythonfmu3 import Boolean, Dimension, Fmi3Causality, Fmi3Slave, Fmi3Variability, Float64

tunable = dict(causality=Fmi3Causality.parameter, variability=Fmi3Variability.tunable)


class Float64Arrays(Fmi3Slave):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.time = 0.0
        self.a = np.zeros(4)                # default getter and setter: the fast path
        self.s = 0.0
        self._c = [0.0, 0.0, 0.0]           # custom getter and setter: the list path
        self.c_was_list = False
        self.m = np.zeros((2, 3))           # 2-D: values are flattened in C order
        self.register_variable(Float64("time", causality=Fmi3Causality.independent,
                                       variability=Fmi3Variability.continuous))
        self.register_variable(Float64("a", dimensions=[Dimension(start="4")], **tunable))
        self.register_variable(Float64("s", **tunable))
        self.register_variable(Float64("c", dimensions=[Dimension(start="3")],
                                       getter=lambda: list(self._c), setter=self._set_c, **tunable))
        self.register_variable(Boolean("c_was_list", causality=Fmi3Causality.output,
                                       variability=Fmi3Variability.discrete))
        self.register_variable(Float64("m", dimensions=[Dimension(start="2"), Dimension(start="3")], **tunable))

    def _set_c(self, values):
        self.c_was_list = type(values) is list
        self._c = list(values)

    def do_step(self, current_time, step_size):
        self.time = current_time + step_size
        return True
