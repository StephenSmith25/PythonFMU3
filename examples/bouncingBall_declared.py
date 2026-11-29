"""The bouncing ball of bouncingBall.py, with its variables declared at class level."""
from pythonfmu3 import Constant, Fmi3Slave, Output, Parameter


class BouncingBall(Fmi3Slave):
    author = "..."
    description = "Bouncing Ball"

    h: float = Output(1.0, unit="m", name="ball.h")
    v: float = Output(0.0, unit="m/s", name="ball.v")
    g: float = Parameter(-9.81, unit="m/s2")
    e: float = Parameter(0.7, tunable=True)
    v_min: float = Constant(0.1)

    def do_step(self, current_time, step_size):
        self.h += self.v * step_size
        self.v += self.g * step_size
        if self.h <= 0 and self.v < 0:
            self.h = 1e-12
            self.v = -self.v * self.e
            if self.v < self.v_min:
                self.v = 0.0
                self.g = 0.0
        return True
