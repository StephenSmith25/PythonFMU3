"""PID controller with output limits and anti-windup (Co-Simulation)."""
from pythonfmu3 import Fmi3Slave, Input, Output, Parameter


class PIDController(Fmi3Slave):
    author = "PythonFMU3 Studio template"
    description = "PID controller with output limits and anti-windup"

    setpoint: float = Input(1.0)
    measurement: float = Input(0.0)
    output: float = Output(0.0)
    Kp: float = Parameter(2.0, tunable=True)
    Ki: float = Parameter(1.0, tunable=True)
    Kd: float = Parameter(0.1, tunable=True)
    u_min: float = Parameter(-10.0, tunable=True)
    u_max: float = Parameter(10.0, tunable=True)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._integral = 0.0               # internal state, not an FMU variable
        self._previous_error = None

    def do_step(self, current_time, step_size):
        error = self.setpoint - self.measurement
        derivative = 0.0 if self._previous_error is None else (error - self._previous_error) / step_size
        candidate = self._integral + error * step_size
        u = self.Kp * error + self.Ki * candidate + self.Kd * derivative
        if self.u_min < u < self.u_max:          # anti-windup: integrate only when not saturated
            self._integral = candidate
        self.output = min(max(u, self.u_min), self.u_max)
        self._previous_error = error
        return True
