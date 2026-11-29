"""Declare FMU variables at class level instead of calling ``register_variable``.

    class BouncingBall(Fmi3Slave):
        h: float = Output(1.0, unit="m")
        g: float = Parameter(-9.81, unit="m/s2")

The helpers return a declaration object, typed ``Any`` so that ``h: float = Output(...)``
type-checks and editors see ``self.h`` as a float. Each declaration learns its attribute name
through ``__set_name__``; ``Fmi3SlaveBase.__init_subclass__`` collects them in declaration
order (inherited ones first); ``Fmi3SlaveBase.__init__`` copies each default onto the
instance and registers the variable with the ordinary ``register_variable``. A declaration
defines no ``__get__``, so at run time ``self.h`` is a plain instance attribute.
"""
import copy
import re
from typing import Any, Dict, List, Optional, Tuple

from .enums import Fmi3Causality, Fmi3Initial, Fmi3Variability
from .unit import Unit
from .variables import Boolean, Dimension, Float64, Int32, Int64, ModelVariable, String, UInt64

__all__ = ["Input", "Output", "Parameter", "Local", "Constant", "State"]

_FMI_TYPES = (Float64, Int32, Int64, UInt64, Boolean, String)
_SCALAR_TYPES = {float: Float64, int: Int32, bool: Boolean, str: String}
_ANNOTATION_NAMES = {"float": float, "int": int, "bool": bool, "str": str}
_ZERO = {Float64: 0.0, Int32: 0, Int64: 0, UInt64: 0, Boolean: False, String: ""}


class Declaration:
    """One declared variable. Create it with Input, Output, Parameter, Local, Constant or State."""

    kind = "variable"

    def __init__(self, default: Any = None, *, causality: Optional[Fmi3Causality] = None,
                 variability: Optional[Fmi3Variability] = None, initial: Optional[Fmi3Initial] = None,
                 unit: Optional[str] = None, description: Optional[str] = None, name: Optional[str] = None,
                 type: Optional[type] = None, event_indicator: bool = False, **extra: Any):
        if type is not None and type not in _FMI_TYPES:
            raise TypeError(f"type must be one of {', '.join(t.__name__ for t in _FMI_TYPES)}, not {type!r}")
        self.default = default
        self.causality = causality
        self.variability = variability
        self.initial = initial
        self.unit = unit
        self.description = description
        self.name = name
        self.fmi_type = type
        self.event_indicator = event_indicator
        self.extra = extra
        self.attr: Optional[str] = None
        self.annotation: Any = None

    def __set_name__(self, owner, attr):
        if self.attr is not None:
            raise TypeError(f"{owner.__name__}.{attr}: this declaration is already {self.attr}; "
                            f"declare each variable with its own Input(...), Output(...), ...")
        self.attr = attr
        if self.name is None:
            self.name = attr

    def __repr__(self):
        return f"{type(self).__name__}({self.attr!r}, default={self.default!r})"

    # --- resolved at class creation (Fmi3SlaveBase.__init_subclass__) ------------------------

    def resolve(self, annotation: Any, model: str):
        """Work out the FMI type, shape and variability; raise TypeError for anything unusable."""
        self.annotation = annotation
        where = f"{model}.{self.attr}"
        np = _numpy()
        default = self.default
        if isinstance(default, (list, tuple)):
            if np is None:
                raise TypeError(f"{where}: array variables need numpy")
            default = self.default = np.asarray(default)
        self.shape: Tuple[int, ...] = ()
        if np is not None and isinstance(default, np.ndarray):
            if default.ndim == 0 or default.size == 0:
                raise TypeError(f"{where}: an array variable needs at least one element")
            self.shape = default.shape
            fmi_type = self.fmi_type or _array_type(default, where)
        else:
            fmi_type = self.fmi_type or _scalar_type(annotation, default, where)
        self.fmi_type = fmi_type
        if default is None:
            self.default = _ZERO[fmi_type]
        if self.shape and fmi_type is String:
            raise TypeError(f"{where}: String arrays are not supported")
        if self.variability is None:
            self.variability = self._default_variability(fmi_type)
        if self.unit is not None and fmi_type is not Float64:
            raise TypeError(f"{where}: only Float64 variables have a unit")

    def _default_variability(self, fmi_type):
        return Fmi3Variability.continuous if fmi_type is Float64 else Fmi3Variability.discrete

    # --- per instance (Fmi3SlaveBase.__init__) ---------------------------------------------

    def fresh_default(self):
        """The starting value for one instance: arrays and other mutable values are copied."""
        value = self.default
        np = _numpy()
        if np is not None and isinstance(value, np.ndarray):
            return value.astype(float if self.fmi_type is Float64 else value.dtype, copy=True)
        if self.fmi_type is Float64:
            return float(value)
        if self.fmi_type in (Int32, Int64, UInt64):
            return int(value)
        if self.fmi_type is Boolean:
            return bool(value)
        return copy.deepcopy(value)

    def variable(self, **more) -> ModelVariable:
        kwargs = dict(causality=self.causality, variability=self.variability, initial=self.initial,
                      description=self.description, **self.extra, **more)
        if self.shape:
            kwargs["dimensions"] = [Dimension(start=str(n)) for n in self.shape]
        if self.fmi_type is Float64 and self.unit is not None:
            kwargs["unit"] = self.unit
        return self.fmi_type(self.name, **kwargs)


class _State(Declaration):
    kind = "state"

    def __init__(self, default, *, der_name: Optional[str] = None, der_attr: Optional[str] = None, **kwargs):
        super().__init__(default, **kwargs)
        self.der_name, self.der_attr = der_name, der_attr

    def resolve(self, annotation, model):
        super().resolve(annotation, model)
        if self.fmi_type is not Float64 or self.shape:
            raise TypeError(f"{model}.{self.attr}: a State must be a scalar float")
        self.derivative_attr = self.der_attr or f"der_{self.attr}"
        self.derivative_name = self.der_name or f"der({self.name})"
        self.derivative_unit = derivative_unit(self.unit) if self.unit else None


def _numpy():
    try:
        import numpy
        return numpy
    except ImportError:  # numpy is optional; only arrays need it
        return None


def _scalar_type(annotation, default, where):
    if isinstance(annotation, str):
        annotation = _ANNOTATION_NAMES.get(annotation.strip(), annotation)
    if annotation in _SCALAR_TYPES:
        return _SCALAR_TYPES[annotation]
    if default is not None:
        for py_type in (bool, int, float, str):  # bool before int: True is an int
            if isinstance(default, py_type):
                return _SCALAR_TYPES[py_type]
    raise TypeError(f"{where}: can't tell the FMI type; annotate it (float, int, bool, str), "
                    f"give a default value or pass type=Float64/Int32/...")


def _array_type(array, where):
    kind = array.dtype.kind
    if kind == "f":
        return Float64
    if kind == "b":
        return Boolean
    if kind == "i":
        return Int32 if array.dtype.itemsize <= 4 else Int64
    if kind == "u":
        return UInt64
    raise TypeError(f"{where}: no FMI type for numpy dtype {array.dtype}")


def collect(cls) -> List[Declaration]:
    """The class's own declarations, resolved, in definition order."""
    own = [(attr, value) for attr, value in vars(cls).items() if isinstance(value, Declaration)]
    if not own:
        return []
    annotations = _annotations(cls)
    for attr, decl in own:
        decl.resolve(annotations.get(attr), cls.__name__)
    return [decl for _, decl in own]


def _annotations(cls) -> Dict[str, Any]:
    """The class's own annotations, without evaluating them if that fails (forward references,
    ``from __future__ import annotations``): strings are good enough for float/int/bool/str."""
    try:
        import annotationlib  # Python 3.14+: annotations are evaluated lazily
        try:
            return annotationlib.get_annotations(cls, format=annotationlib.Format.VALUE)
        except Exception:
            return annotationlib.get_annotations(cls, format=annotationlib.Format.STRING)
    except ImportError:
        return dict(vars(cls).get("__annotations__", {}))


# --- the helpers -------------------------------------------------------------------------------

def Input(default: Any = None, **kwargs) -> Any:
    """An input: set by the importer. Float64 inputs are continuous, others discrete."""
    kwargs.setdefault("causality", Fmi3Causality.input)
    return Declaration(default, **kwargs)


def Output(default: Any = None, **kwargs) -> Any:
    """An output: computed by the model. Float64 outputs are continuous, others discrete."""
    kwargs.setdefault("causality", Fmi3Causality.output)
    return Declaration(default, **kwargs)


def Parameter(default: Any = None, *, tunable: bool = False, **kwargs) -> Any:
    """A parameter: fixed after initialisation, or ``tunable=True`` to allow changes between steps."""
    kwargs.setdefault("variability", Fmi3Variability.tunable if tunable else Fmi3Variability.fixed)
    kwargs.setdefault("causality", Fmi3Causality.parameter)
    return Declaration(default, **kwargs)


def Local(default: Any = None, **kwargs) -> Any:
    """A local variable, visible to the importer but not an input or output."""
    kwargs.setdefault("causality", Fmi3Causality.local)
    return Declaration(default, **kwargs)


def Constant(default: Any = None, **kwargs) -> Any:
    """A constant: its value never changes."""
    kwargs.setdefault("variability", Fmi3Variability.constant)
    kwargs.setdefault("causality", Fmi3Causality.local)
    return Declaration(default, **kwargs)


def State(default: Any = 0.0, *, der_name: Optional[str] = None, der_attr: Optional[str] = None, **kwargs) -> Any:
    """A continuous state for model exchange: an output with an exact start value, plus its
    derivative ``der(<name>)``, available as ``self.der_<attribute>``. ``der_name`` and
    ``der_attr`` choose other names for the derivative (``pythonfmu3 migrate`` uses them to keep
    an existing model's names)."""
    kwargs.setdefault("initial", Fmi3Initial.exact)
    kwargs.setdefault("causality", Fmi3Causality.output)
    kwargs.setdefault("variability", Fmi3Variability.continuous)
    return _State(default, der_name=der_name, der_attr=der_attr, **kwargs)


# --- units -----------------------------------------------------------------------------------

_BASE = ("kg", "m", "s", "A", "K", "mol", "cd", "rad")
# name: (factor, offset, exponents)
_UNITS = {
    "kg": (1.0, 0.0, {"kg": 1}), "g": (1e-3, 0.0, {"kg": 1}), "t": (1e3, 0.0, {"kg": 1}),
    "m": (1.0, 0.0, {"m": 1}), "s": (1.0, 0.0, {"s": 1}), "A": (1.0, 0.0, {"A": 1}),
    "K": (1.0, 0.0, {"K": 1}), "mol": (1.0, 0.0, {"mol": 1}), "cd": (1.0, 0.0, {"cd": 1}),
    "rad": (1.0, 0.0, {"rad": 1}), "deg": (3.141592653589793 / 180.0, 0.0, {"rad": 1}),
    "min": (60.0, 0.0, {"s": 1}), "h": (3600.0, 0.0, {"s": 1}), "d": (86400.0, 0.0, {"s": 1}),
    "Hz": (1.0, 0.0, {"s": -1}), "N": (1.0, 0.0, {"kg": 1, "m": 1, "s": -2}),
    "Pa": (1.0, 0.0, {"kg": 1, "m": -1, "s": -2}), "bar": (1e5, 0.0, {"kg": 1, "m": -1, "s": -2}),
    "J": (1.0, 0.0, {"kg": 1, "m": 2, "s": -2}), "W": (1.0, 0.0, {"kg": 1, "m": 2, "s": -3}),
    "C": (1.0, 0.0, {"A": 1, "s": 1}), "V": (1.0, 0.0, {"kg": 1, "m": 2, "s": -3, "A": -1}),
    "Ohm": (1.0, 0.0, {"kg": 1, "m": 2, "s": -3, "A": -2}), "L": (1e-3, 0.0, {"m": 3}),
    "l": (1e-3, 0.0, {"m": 3}), "degC": (1.0, 273.15, {"K": 1}),
}
_PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "c": 1e-2, "d": 1e-1,
           "k": 1e3, "M": 1e6, "G": 1e9}
_TOKEN = re.compile(r"\s*(?:(?P<name>[A-Za-zµ]+)(?:\^?(?P<exp>-?\d+))?|(?P<op>[./*()])|(?P<num>1)(?=$|[/)\s]))")


def parse_unit(text: str) -> Optional[Tuple[float, float, Dict[str, int]]]:
    """``"W/(m2.K)"`` -> (factor, offset, {"kg": 1, "s": -3, "K": -1}); None if it isn't understood.

    Grammar (Modelica style): products with ``.`` or ``*``, ``/`` dividing by the next product,
    parentheses, integer exponents written ``m2``, ``s-1`` or ``m^2``, SI prefixes (``kPa``, ``mm``).
    An offset (``degC``) is only allowed on its own.
    """
    tokens, pos = [], 0
    text = text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            return None
        tokens.append(m)
        pos = m.end()

    def unit(m):
        name, exp = m.group("name"), int(m.group("exp") or 1)
        if name in _UNITS:
            factor, offset, dims = _UNITS[name]
        elif len(name) > 1 and name[0] in _PREFIX and name[1:] in _UNITS and _UNITS[name[1:]][1] == 0.0:
            factor, offset, dims = _UNITS[name[1:]]
            factor *= _PREFIX[name[0]]
        else:
            raise ValueError(name)
        return factor ** exp, offset, {k: v * exp for k, v in dims.items()}

    def combine(a, b, sign):
        dims = dict(a[2])
        for k, v in b[2].items():
            dims[k] = dims.get(k, 0) + sign * v
        return a[0] * b[0] ** sign, a[1] + b[1], dims

    def atom(i):
        m = tokens[i]
        if m.group("op") == "(":
            value, i = expr(i + 1)
            if i >= len(tokens) or tokens[i].group("op") != ")":
                raise ValueError("(")
            return value, i + 1
        if m.group("num"):
            return (1.0, 0.0, {}), i + 1
        if m.group("name"):
            return unit(m), i + 1
        raise ValueError(m.group(0))

    def product(i):
        value, i = atom(i)
        while i < len(tokens) and (tokens[i].group("op") in (".", "*") or tokens[i].group("name")
                                   or tokens[i].group("op") == "("):
            if tokens[i].group("op") in (".", "*"):
                i += 1
            nxt, i = atom(i)
            value = combine(value, nxt, 1)
        return value, i

    def expr(i):
        value, i = product(i)
        while i < len(tokens) and tokens[i].group("op") == "/":
            nxt, i = product(i + 1)
            value = combine(value, nxt, -1)
        return value, i

    try:
        (factor, offset, dims), end = expr(0)
    except (ValueError, IndexError):
        return None
    if end != len(tokens):
        return None
    if offset and (len(tokens) != 1):
        return None
    return factor, offset, {k: v for k, v in dims.items() if v}


def make_unit(text: str) -> Unit:
    """A UnitDefinitions entry for ``text``; a name-only unit if the text isn't understood."""
    parsed = parse_unit(text)
    if parsed is None:
        return Unit(name=text)
    factor, offset, dims = parsed
    return Unit(name=text, factor=factor, offset=offset, **dims)


def derivative_unit(text: str) -> str:
    """The unit of d(x)/dt for x in ``text``: ``m`` -> ``m/s``, ``m/s`` -> ``m/s2``."""
    m = re.fullmatch(r"(.*)/s(\d*)", text)
    if m and "(" not in m.group(1) and "/" not in m.group(1):
        return f"{m.group(1)}/s{int(m.group(2) or 1) + 1}"
    if re.fullmatch(r"[A-Za-zµ0-9.^*-]+", text) and "/" not in text:
        return f"{text}/s"
    return f"({text})/s"
