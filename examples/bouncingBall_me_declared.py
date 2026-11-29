"""The bouncing ball of bouncingBall_me.py, with its variables declared at class level."""
import sys

from pythonfmu3 import Constant, Fmi3SlaveBase, Fmi3UpdateDiscreteStatesResult, ModelExchange, Parameter, State

EVENT_EPS = 1e-12


class BouncingBall(Fmi3SlaveBase, ModelExchange):
    author = "..."
    description = "Bouncing Ball"

    h: float = State(1.0, unit="m", name="ball.h", event_indicator=True)
    v: float = State(0.0, unit="m/s", name="ball.v")
    g: float = Parameter(-9.81, unit="m/s2")
    e: float = Parameter(0.7, tunable=True)
    v_min: float = Constant(0.1)

    def get_continuous_state_derivatives(self):
        self.der_h = self.v
        self.der_v = self.g
        return [self.der_h, self.der_v]

    def get_event_indicators(self):
        if -EVENT_EPS < self.h <= 0 and self.v > 0:
            return [-EVENT_EPS]
        return [self.h]

    def update_discrete_states(self):
        result = Fmi3UpdateDiscreteStatesResult()
        if self.h <= 0 and self.v < 0:
            self.h = sys.float_info.min
            self.v = -self.v * self.e
            if self.v < self.v_min:
                self.v = 0.0
                self.g = 0.0
            result.valuesOfContinuousStatesChanged = True
        return result
