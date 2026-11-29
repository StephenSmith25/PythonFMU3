"""A heated room with an on/off thermostat and hysteresis (Co-Simulation)."""
from pythonfmu3 import Fmi3Slave, Input, Output, Parameter


class Thermostat(Fmi3Slave):
    author = "PythonFMU3 Studio template"
    description = "Room temperature with an on/off heater and hysteresis"

    T_outside: float = Input(5.0, unit="degC")
    T_room: float = Output(15.0, unit="degC")
    heater_on: bool = Output(False)
    switches: int = Output(0)
    T_set: float = Parameter(20.0, tunable=True, unit="degC")
    hysteresis: float = Parameter(1.0, tunable=True)
    heater_power: float = Parameter(2000.0, tunable=True, unit="W")
    UA: float = Parameter(50.0, tunable=True, unit="W/K")
    C: float = Parameter(5e5, tunable=True, unit="J/K")

    def do_step(self, current_time, step_size):
        if self.heater_on and self.T_room > self.T_set + self.hysteresis / 2:
            self.heater_on, self.switches = False, self.switches + 1
        elif not self.heater_on and self.T_room < self.T_set - self.hysteresis / 2:
            self.heater_on, self.switches = True, self.switches + 1
        q = (self.heater_power if self.heater_on else 0.0) - self.UA * (self.T_room - self.T_outside)
        self.T_room += q * step_size / self.C
        self.time = current_time + step_size
        return True
