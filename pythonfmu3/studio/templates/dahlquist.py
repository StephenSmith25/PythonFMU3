"""Dahlquist's test problem dx/dt = -k x, for both Model Exchange and Co-Simulation."""
from typing import List

from pythonfmu3 import CoSimulation, Fmi3SlaveBase, ModelExchange, Parameter, State


class Dahlquist(Fmi3SlaveBase, ModelExchange, CoSimulation):
    author = "PythonFMU3 Studio template"
    description = "Dahlquist's test problem"

    x: float = State(1.0)            # also creates der(x), set as self.der_x
    k: float = Parameter(1.0)

    def get_continuous_state_derivatives(self) -> List[float]:
        self.der_x = -self.k * self.x
        return [self.der_x]

    def do_step(self, current_time, step_size):
        self.der_x = -self.k * self.x     # explicit Euler when used as Co-Simulation
        self.x += self.der_x * step_size
        return True
