# Model Exchange Examples

Model Exchange FMUs are used for continuous-time simulation where an external solver integrates the system of differential equations. The FMU provides the derivative function and state information, while the importer's solver handles time stepping and numerical integration.

## Key Concepts

### Model Exchange vs Co-Simulation
- **Model Exchange**: External solver calls your derivative function at each integration step
- **Co-Simulation**: Your FMU manages its own time stepping with `do_step()`

### Required Methods
Model Exchange FMUs inherit from `Fmi3SlaveBase` and the `ModelExchange` mixin (add
`CoSimulation` too for an FMU that supports both interfaces). You must:
- have a `time` variable: declared models get it automatically; with `register_variable`
  only, define `self.time` in `__init__` and register it (the importer sets it through
  `fmi3SetTime`)
- implement `get_continuous_state_derivatives()`: return the derivatives of the
  continuous states, in the order the states are declared (or their derivative variables
  registered)

Optional:
- `get_nominals_of_continuous_states(n)`: nominal values for scaling (default: all `1.0`)
- `get_event_indicators()`: one value per variable declared with `event_indicator=True` (or
  registered with `has_event_indicator=True`)
- `update_discrete_states()`: return an `Fmi3UpdateDiscreteStatesResult` (see below)

The continuous states are the variables referenced by each derivative's `derivative=`
value reference: the importer reads and writes them through `fmi3GetContinuousStates` and
`fmi3SetContinuousStates`.



## Key Implementation Details

### Variable Registration
Model Exchange FMUs need `time`, each continuous state with an exact start value, and each
state's derivative linked to its state. Declared at class level, `State` does all of it:

```python
from typing import List

from pythonfmu3 import Fmi3SlaveBase, ModelExchange, Parameter, State


class Decay(Fmi3SlaveBase, ModelExchange):
    x0: float = State(2.0, unit="m")   # the state x0 and its derivative der(x0), in m/s
    k: float = Parameter(0.5, unit="1/s")

    def get_continuous_state_derivatives(self) -> List[float]:
        self.der_x0 = -self.k * self.x0
        return [self.der_x0]
```

`time` is registered automatically; see [Declaring variables](variables.md). With
`register_variable` in `__init__`, the same declarations are:

<!-- skip-test -->
```python
# Independent variable (time)
self.register_variable(Float64("time", 
                              causality=Fmi3Causality.independent, 
                              variability=Fmi3Variability.continuous))

# States with initial values
self.register_variable(Float64("x0", 
                              causality=Fmi3Causality.output,
                              start=2.0,                    # Initial value
                              variability=Fmi3Variability.continuous,
                              initial=Fmi3Initial.exact))   # Must be exact

# Derivatives (local variables)
self.register_variable(Float64("derx0", 
                              causality=Fmi3Causality.local,
                              variability=Fmi3Variability.continuous,
                              derivative=1))                # value reference of x0

# Value references are assigned in registration order, starting at 0:
# here time = 0, x0 = 1, derx0 = 2
```
<!-- /skip-test -->

### Derivative Function
The core of Model Exchange is the derivative function:

```python
def get_continuous_state_derivatives(self):
    """Calculate derivatives of continuous states"""
    # Van der Pol oscillator equations:
    # dx0/dt = x1
    # dx1/dt = μ(1-x0²)x1 - x0
    
    self.derx0 = self.x1
    self.derx1 = self.mu * ((1 - self.x0**2) * self.x1) - self.x0
    
    return [self.derx0, self.derx1]
```

## Example

```python

from pythonfmu3 import Fmi3Causality, ModelExchange, Fmi3Variability, Fmi3SlaveBase, Fmi3Status, Float64, Fmi3Initial, Unit, Float64Type, Fmi3StepResult

from typing import List

class VanDerPol(Fmi3SlaveBase, ModelExchange):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.author = ""
        self.description = "Van Der Pol oscillator problem for model exchange FMUs"

        self.time = 0.0
        self.mu = 1.0
        self.x0 = 2
        self.x1 = 0
        self.derx0 = 0.0
        self.derx1 = 0.0

        self.register_variable(Float64("time", causality=Fmi3Causality.independent, variability=Fmi3Variability.continuous))
        self.register_variable(Float64("x0", causality=Fmi3Causality.output, start=2, variability=Fmi3Variability.continuous, initial=Fmi3Initial.exact))
        self.register_variable(Float64("x1", causality=Fmi3Causality.output, start=0, variability=Fmi3Variability.continuous, initial=Fmi3Initial.exact))
        self.register_variable(Float64("derx0", causality=Fmi3Causality.local, variability=Fmi3Variability.continuous, derivative=1))
        self.register_variable(Float64("derx1", causality=Fmi3Causality.local, variability=Fmi3Variability.continuous, derivative=2))
        self.register_variable(Float64("mu", causality=Fmi3Causality.parameter, variability=Fmi3Variability.fixed))


    def get_continuous_state_derivatives(self) -> List[float]:
        self.derx0 = self.x1
        self.derx1 = self.mu * ((1 - self.x0**2) * self.x1) - self.x0
        return [self.derx0, self.derx1]
       
    def get_nominals_of_continuous_states(self, nStates: int) -> List[float]:
        return [1.0, 1.0]

```


## Build the FMU

Once your Python script is ready, build the FMU:

```bash
# Using the CLI
pythonfmu3 build -f van_der_pol.py
```

## Usage Example

The generated FMU can be used with any FMI 3.0 Model Exchange importer:

<!-- skip-test -->
```python
# Example with FMPy
import fmpy

# Load and simulate the FMU
fmu_filename = "VanDerPol.fmu"
result = fmpy.simulate_fmu(
    fmu_filename,
    stop_time=20.0,
    step_size=0.01,
    start_values={'mu': 1.0, 'x0': 2.0, 'x1': 0.0}
)

# Plot results
import matplotlib.pyplot as plt
plt.plot(result['time'], result['x0'], label='x0')
plt.plot(result['time'], result['x1'], label='x1')
plt.xlabel('Time')
plt.ylabel('State Values')
plt.legend()
plt.grid(True)
plt.show()
```
<!-- /skip-test -->

## Advanced Features

### Event Handling
For systems with discrete events. Firstly, mark the event indicators in register variable with `has_event_indicator`,

<!-- skip-test -->
```python
self.register_variable(Float64("h", causality=Fmi3Causality.output, start=1, variability=Fmi3Variability.continuous, initial=Fmi3Initial.exact), has_event_indicator=True)
```
<!-- /skip-test -->

Then define the event methods, `get_event_indicators()` and `update_discrete_states`.
An event is triggered when an indicator changes sign.

<!-- skip-test -->
```python
def get_event_indicators(self):
    return [self.h]          # one value per registered event indicator

def update_discrete_states(self):
    """Handle discrete state updates after events"""
    result = Fmi3UpdateDiscreteStatesResult()
    result.valuesOfContinuousStatesChanged = True
    return result
```
<!-- /skip-test -->

`Fmi3UpdateDiscreteStatesResult` has the fields of `fmi3UpdateDiscreteStates`, all
defaulting to `False` (and `nextEventTime` to `0.0`): `discreteStatesNeedUpdate`,
`terminateSimulation`, `nominalContinuousStatesChanged`, `valuesOfContinuousStatesChanged`,
`nextEventTimeDefined` and `nextEventTime`.


### Example

```python
from pythonfmu3 import Fmi3Causality, Fmi3Variability, Fmi3SlaveBase, ModelExchange, Float64, Fmi3Initial, Fmi3UpdateDiscreteStatesResult

from typing import List

import sys

EVENT_EPS = 1e-12

class BouncingBall(Fmi3SlaveBase, ModelExchange):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.author = "..."
        self.description = "Bouncing Ball"

        self.time = 0.0
        self.h = 1.0
        self.v = 0.0
        self.derh = 0.0
        self.derv = 0.0
        self.g = -9.81
        self.e = 0.7
        self.v_min = 0.1

        self.register_variable(Float64("time", causality=Fmi3Causality.independent, variability=Fmi3Variability.continuous))

        self.register_variable(Float64("h", causality=Fmi3Causality.output, start=1, variability=Fmi3Variability.continuous, initial=Fmi3Initial.exact),
                                has_event_indicator=True)
        self.register_variable(Float64("derh", causality=Fmi3Causality.local, variability=Fmi3Variability.continuous, derivative=1))
        self.register_variable(Float64("v", causality=Fmi3Causality.output, start=0, variability=Fmi3Variability.continuous, initial=Fmi3Initial.exact))
        self.register_variable(Float64("derv", causality=Fmi3Causality.local, variability=Fmi3Variability.continuous, derivative=3))

        self.register_variable(Float64("g", causality=Fmi3Causality.parameter, variability=Fmi3Variability.fixed))
        self.register_variable(Float64("e", causality=Fmi3Causality.parameter, variability=Fmi3Variability.tunable))
        self.register_variable(Float64("v_min", variability=Fmi3Variability.constant, start=0.1))
        


    def get_continuous_state_derivatives(self) -> List[float]:
        self.derh = self.v
        self.derv = self.g
        return [self.derh, self.derv]
        
    def get_event_indicators(self) -> List[float]:
        z = [self.h]
        if self.h > -EVENT_EPS and self.h <=0 and self.v > 0:
            z[0] = -EVENT_EPS

        return z
    
    def update_discrete_states(self):
        fdsr = Fmi3UpdateDiscreteStatesResult()

        if self.h <= 0 and self.v < 0:
            self.h = sys.float_info.min
            self.v = -self.v * self.e
            
            if self.v < self.v_min:
                self.v = 0.0;
                self.g = 0.0;
            
            fdsr.valuesOfContinuousStatesChanged = True

        return fdsr




```

## Build the FMU

Once your Python script is ready, build the FMU:

```bash
# Using the CLI
pythonfmu3 build -f bouncing_ball.py
```