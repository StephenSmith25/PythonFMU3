"""The Van der Pol oscillator, a nonlinear system with two continuous states (Model Exchange)."""
from typing import List

from pythonfmu3 import Fmi3SlaveBase, ModelExchange, Parameter, State


class VanDerPol(Fmi3SlaveBase, ModelExchange):
    author = "PythonFMU3 Studio template"
    description = "Van der Pol oscillator problem for model exchange FMUs"

    x0: float = State(2.0)
    x1: float = State(0.0)
    mu: float = Parameter(1.0)

    def get_continuous_state_derivatives(self) -> List[float]:
        self.der_x0 = self.x1
        self.der_x1 = self.mu * ((1 - self.x0**2) * self.x1) - self.x0
        return [self.der_x0, self.der_x1]

    def get_nominals_of_continuous_states(self, size: int) -> List[float]:
        return [1.0, 1.0]
