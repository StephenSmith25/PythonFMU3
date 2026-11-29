"""Test-bench signal source: sine, square or ramp, selected by an integer mode."""
import math

from pythonfmu3 import Fmi3Slave, Output, Parameter


class SignalGenerator(Fmi3Slave):
    author = "PythonFMU3 Studio template"
    description = "Sine (mode 0), square (1) or ramp (2) signal"

    mode: int = Parameter(0, tunable=True)
    amplitude: float = Parameter(1.0, tunable=True)
    frequency: float = Parameter(0.5, tunable=True)
    offset: float = Parameter(0.0, tunable=True)
    y: float = Output(0.0)

    def do_step(self, current_time, step_size):
        t = current_time + step_size
        phase = (t * self.frequency) % 1.0
        if self.mode == 1:
            wave = 1.0 if phase < 0.5 else -1.0
        elif self.mode == 2:
            wave = 2.0 * phase - 1.0
        else:
            wave = math.sin(2 * math.pi * phase)
        self.y = self.offset + self.amplitude * wave
        self.time = t
        return True
