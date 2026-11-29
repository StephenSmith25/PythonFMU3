"""A data-driven surrogate: a NumPy polynomial fitted to samples, exposed as an FMU.

Replace the fit with your own model (scikit-learn, PyTorch, ...): load it in __init__
(put the file next to this script and pass it as a project file when building) and call
it in do_step.
"""
import numpy as np

from pythonfmu3 import Fmi3Slave, Output, Parameter


class Surrogate(Fmi3Slave):
    author = "PythonFMU3 Studio template"
    description = "Polynomial surrogate of y = sin(x) * exp(-x / 5) on [0, 10]"

    x: float = Output(0.0)
    y: float = Output(0.0)
    speed: float = Parameter(1.0, tunable=True)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        x = np.linspace(0.0, 10.0, 200)                       # "training data"
        self._coeffs = np.polyfit(x, np.sin(x) * np.exp(-x / 5.0), deg=9)
        self.y = float(np.polyval(self._coeffs, self.x))      # the output at the start

    def do_step(self, current_time, step_size):
        self.time = current_time + step_size
        self.x = (self.speed * self.time) % 10.0              # sweep the input range
        self.y = float(np.polyval(self._coeffs, self.x))
        return True
