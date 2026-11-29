# Declaring variables

Declare a model's variables in the class body, the way you would write a dataclass:

```python
from pythonfmu3 import Fmi3Slave, Input, Output, Parameter


class Heater(Fmi3Slave):
    author = "Example Ltd"
    description = "A heater with a first-order lag"

    power: float = Input(0.0, unit="W", description="heater power")
    T: float = Output(293.15, unit="K")
    C: float = Parameter(1000.0, unit="J/K")
    G: float = Parameter(5.0, unit="W/K", tunable=True)

    def do_step(self, current_time, step_size):
        T_ambient = 293.15
        self.T += step_size * (self.power - self.G * (self.T - T_ambient)) / self.C
        return True
```

Each line is one FMU variable. `power`, `T`, `C` and `G` are ordinary attributes in your
methods (`self.T` is a `float`), and your editor and type checker see them that way. There's no
`__init__`, no `register_variable` call, no `Unit` definition and no `time` variable to write:

- **`time`** is registered for you, as the first variable (value reference 0). In Model
  Exchange the importer sets it. Co-Simulation importers keep their own clock, so updating it
  is optional: set `self.time = current_time + step_size` in `do_step` if you want the
  variable to show the current time.
- **Units** written as strings (`"W"`, `"kg/s"`, `"W/(m2.K)"`) get their `UnitDefinitions` entry
  automatically.
- **Metadata** comes from the class attributes `author`, `description`, `version`, `license`
  and `copyright`.

The older style, `register_variable` in `__init__`, still works and can be mixed with
declarations; see [Mixing with register_variable](#mixing-with-register_variable). To move an
existing model over, run [`pythonfmu3 migrate`](#migrating-an-existing-model).

## The helpers

| Helper | Causality | Variability | Start value | Use it for |
| --- | --- | --- | --- | --- |
| `Input(default)` | input | continuous for `float`, discrete otherwise | written | values the importer sets every step |
| `Output(default)` | output | continuous for `float`, discrete otherwise | calculated | results the importer reads |
| `Parameter(default)` | parameter | fixed; `tunable=True` for tunable | written | settings, set before the simulation |
| `Local(default)` | local | continuous for `float`, discrete otherwise | calculated | internal values worth plotting |
| `Constant(default)` | local | constant | written | values that never change |
| `State(default)` | output | continuous | exact | Model Exchange states (see [below](#model-exchange-states)) |

Every helper also takes:

| Argument | Meaning |
| --- | --- |
| `unit="m/s"` | the unit (Float64 only) |
| `description="..."` | the variable's description |
| `name="pipe.T_out"` | the FMI name, when it differs from the attribute name |
| `type=Int64` | the FMI type, when the annotation and default can't tell (`Int64`, `UInt64`) |
| `variability=`, `initial=`, `causality=` | override a default from the table |
| `event_indicator=True` | Model Exchange: this variable is an event indicator |

## Types

The annotation picks the FMI type: `float` is `Float64`, `int` is `Int32`, `bool` is `Boolean`
and `str` is `String`. Without an annotation the default value decides. Annotations matter when
the default could mislead, such as `x: float = Output(0)`, which is a `Float64` even though `0`
is an `int`. For 64-bit integers, pass `type=Int64` or `type=UInt64`.

```python
from pythonfmu3 import Fmi3Slave, Input, Int64, Output


class Counter(Fmi3Slave):
    enabled: bool = Input(True)
    label: str = Input("counter")
    count: int = Output(0)
    total: int = Output(0, type=Int64)

    def do_step(self, current_time, step_size):
        if self.enabled:
            self.count += 1
            self.total += 1
        return True
```

## Arrays

A numpy array as the default makes an array variable; its shape gives the dimensions and its
dtype the type (`float` arrays are `Float64`, `int32` arrays `Int32`, `int64` arrays `Int64`,
`bool` arrays `Boolean`). Each instance gets its own copy of the array, so two instances of the
FMU never share data. Float64 arrays use the fast block transfer to and from the importer.

```python
import numpy as np

from pythonfmu3 import Fmi3Slave, Input, Output


class Segments(Fmi3Slave):
    T_wall: np.ndarray = Input(np.full(100, 300.0), unit="K")
    q: np.ndarray = Output(np.zeros(100), unit="W/m2")
    h: float = Input(500.0, unit="W/(m2.K)")

    def do_step(self, current_time, step_size):
        self.q[:] = self.h * (self.T_wall - 293.15)
        return True
```

An array whose size is set by another variable (a structural parameter) still needs
`register_variable`.

## Model Exchange states

`State` declares a continuous state and its derivative together. For `x`, the derivative is
the variable `der(x)`, available in your methods as `self.der_x`:

```python
from typing import List

from pythonfmu3 import Fmi3SlaveBase, ModelExchange, Parameter, State


class Oscillator(Fmi3SlaveBase, ModelExchange):
    description = "Van der Pol oscillator"

    x0: float = State(2.0)
    x1: float = State(0.0)
    mu: float = Parameter(1.0)

    def get_continuous_state_derivatives(self) -> List[float]:
        self.der_x0 = self.x1
        self.der_x1 = self.mu * ((1 - self.x0**2) * self.x1) - self.x0
        return [self.der_x0, self.der_x1]
```

The derivative's unit follows from the state's: a state in `m` has a derivative in `m/s`, one in
`m/s` a derivative in `m/s2`. `der_name=` and `der_attr=` choose other names for the derivative,
which `pythonfmu3 migrate` uses to keep an existing model's names.

## Units

Unit strings are parsed into their SI base units for the model description:

- products with `.` or `*`: `N.m`, `kg*m2`
- a `/` divides by what follows it: `kg/s`, `W/m2`, `W/(m2.K)`
- integer exponents: `m2`, `s-1`, `m^2`
- SI prefixes: `kPa`, `mm`, `MW`
- named units: `N`, `Pa`, `J`, `W`, `Hz`, `V`, `C`, `Ohm`, `bar`, `L`, `min`, `h`, `deg`, `degC`

A unit it doesn't recognise is still written, by name only. To give a unit a factor or offset
of your own, call `self.register_units([...])` in `__init__` as before: your definition
replaces the automatic one.

## Mixing with register_variable

Both styles work together. Declarations are registered first, in the order they appear (a
subclass's own declarations after its parents'), then your `__init__` runs and can register
more. That is the way to handle variables whose number or names are only known at run time:

```python
from pythonfmu3 import Fmi3Causality, Fmi3Slave, Float64, Output, Parameter


class Layers(Fmi3Slave):
    n_layers: int = Parameter(3)
    Q_total: float = Output(0.0, unit="W")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)   # registers time, n_layers and Q_total
        for k in range(1, self.n_layers + 1):
            setattr(self, f"Q{k}", 0.0)
            self.register_variable(Float64(f"Q{k}", causality=Fmi3Causality.output, unit="W"))

    def do_step(self, current_time, step_size):
        return True
```

Registering a name that is already declared raises an error, and so does registering `time` in
a model that declares variables (it is already registered).

Keep `register_variable` for:

- variables whose number or names depend on data (the loop above);
- `Enumeration` variables and variables with a declared type;
- arrays sized by a structural parameter, and calculated or structural parameters;
- variables with their own `getter` and `setter`, such as values held by another object.

## How it works

A helper returns a declaration object. When Python creates the class, it tells each
declaration its attribute name (`__set_name__`), and `Fmi3SlaveBase.__init_subclass__`
collects them with their annotations; mistakes such as two variables with the same name are
reported then, when the class is defined. `Fmi3SlaveBase.__init__` copies each default onto
the new instance and registers it with the ordinary `register_variable`, so the model
description, getters and setters are exactly what the explicit style produces. Declarations
define no `__get__`, so at run time `self.T` is a plain instance attribute with no overhead.

## Migrating an existing model

`pythonfmu3 migrate` rewrites a model's `register_variable` calls as declarations:

```
pythonfmu3 migrate my_model.py              # writes my_model_declared.py
pythonfmu3 migrate my_model.py --check      # only report
pythonfmu3 migrate my_model.py --in-place   # overwrite my_model.py
```

It loads the model, so every variable's type, causality, variability, start value, unit and
derivative come from what the model really registers, and moves each variable whose
`register_variable` call and attribute assignment sit directly in `__init__`. Units it can
define automatically, `time` and metadata assignments move too, and an `__init__` left with
nothing else in it is removed. Variables it can't move safely stay as they are, with the
reason in its report:

```
Pipe1D: declared 13 variable(s) at class level
  kept T_wall as register_variable: its size is another variable
  kept T_out as register_variable: self.T_out is set from something only available in __init__
Pipe1D: checked: same variables, types, start values, units and structure
```

Before writing anything it loads the new script and compares its model description with the
old one, variable by variable. If anything differs, it stops and writes nothing. Variable names
are kept (a state's derivative keeps its old name through `der_name=` and `der_attr=`), but
value references can change, because `time` comes first and each state's derivative follows
it; importers read value references from the model description, so only tools that hard-code
them notice. Where a variable that stays refers to another by number, such as `derivative=3`
or `Dimension(valueReference="1")`, the number is rewritten to the other variable's new value
reference. A unit a model used without defining it gets its definition, which the report
mentions.
