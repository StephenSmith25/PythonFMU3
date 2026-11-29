"""Define the abstract facade class."""
import json
import ctypes
import datetime
from abc import ABC, abstractmethod
from collections import OrderedDict, namedtuple
from pathlib import Path
from typing import Any, ClassVar, Dict, List, NamedTuple, Optional
from uuid import uuid1
from xml.etree.ElementTree import Element, SubElement

from .logmsg import LogMsg
from .default_experiment import DefaultExperiment
from .cosimulation import CoSimulation
from .modelexchange import ModelExchange
from ._version import __version__ as VERSION
from .enums import Fmi3Type, Fmi3Status, Fmi3Causality, Fmi3Initial, Fmi3Variability
from .variables import Boolean, Enumeration, Int32, Int64, UInt64, Float64, ModelVariable, String
from .variable_types import VariableType
from .unit import Unit
from . import declarations as _decl


_NUMPY = []


def _numpy():
    """numpy if installed (it is optional), else None. Imported once."""
    if not _NUMPY:
        try:
            import numpy
        except ImportError:
            numpy = None
        _NUMPY.append(numpy)
    return _NUMPY[0]

def _reserved_names() -> set:
    """Attribute names a declared variable can't use: Fmi3SlaveBase's own attributes and methods."""
    instance = {"vars", "event_indicators", "instance_name", "resources", "visible", "log_queue", "guid",
                "author", "license", "version", "copyright", "modelName", "description",
                "default_experiment", "type_definitions", "units", "time"}
    return instance | set(dir(Fmi3SlaveBase)) | set(dir(ModelExchange)) | set(dir(CoSimulation))


ModelOptions = namedtuple("ModelOptions", ["name", "value", "cli"])

FMI3_MODEL_OPTIONS_COMMON: List[ModelOptions] = [
    ModelOptions("needsExecutionTool", True, "no-external-tool"),
    ModelOptions("canBeInstantiatedOnlyOncePerProcess", False, "only-one-per-process"),
    ModelOptions("canGetAndSetFMUState", False, "handle-state"),
    ModelOptions("canSerializeFMUState", False, "serialize-state")
]

FMI3_MODEL_OPTIONS_COSIM: List[ModelOptions] = [
    ModelOptions("canHandleVariableCommunicationStepSize", True, "no-variable-step"),
]

FMI3_MODEL_OPTIONS_MX: List[ModelOptions] = [
    ModelOptions("needsCompletedIntegratorStep", False, "needs-completed-step"),
]


class Fmi3StepResult(NamedTuple):
    status: Fmi3Status = Fmi3Status.ok
    eventHandlingNeeded: bool = False
    terminateSimulation: bool = False
    earlyReturn: bool = False


class Fmi3SlaveBase(object):
    """Abstract facade class to execute Python through FMI standard."""

    # Dictionary of (category, description) entries
    log_categories: Dict[str, str] = {
        "logStatusWarning": "Log messages with fmi3Warning status.",
        "logStatusDiscard": "Log messages with fmi3Discard status.",
        "logStatusError": "Log messages with fmi3Error status.",
        "logStatusFatal": "Log messages with fmi3Fatal status.",
        "logAll": "Log all messages."
    }

    def __init__(self, **kwargs):
        self.vars = OrderedDict()
        self.event_indicators: List[int] = []
        self.instance_name = kwargs["instance_name"]
        self.resources = kwargs.get("resources", None)
        self.visible = kwargs.get("visible", False)
        self.log_queue = []

        self.guid = uuid1()
        self.author: Optional[str] = None
        self.license: Optional[str] = None
        self.version: Optional[str] = None
        self.copyright: Optional[str] = None
        self.modelName: Optional[str] = self.__class__.__name__
        self.description: Optional[str] = None
        self.default_experiment: Optional[DefaultExperiment] = None

        self.type_definitions: Dict[str, VariableType] = {}
        self.units: Dict[str, Unit] = {}

        self._declared_names: set = set()
        if type(self)._fmi_declarations:
            self._register_declarations()

    # Variables declared at class level (see declarations.py), inherited ones first
    _fmi_declarations: ClassVar[List[Any]] = []

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        merged: Dict[str, Any] = {}
        for klass in reversed(cls.__mro__[1:]):
            for decl in vars(klass).get("_fmi_declarations", []):
                merged[decl.attr] = decl
        own = _decl.collect(cls)
        for decl in own:
            merged[decl.attr] = decl
        if not own:
            if merged:
                cls._fmi_declarations = list(merged.values())
            return
        reserved = _reserved_names()
        names: Dict[str, str] = {"time": "time (registered automatically)"}
        attrs = set(merged)
        derivative_attrs: Dict[str, str] = {}
        for decl in merged.values():
            if decl.attr == "time":
                raise TypeError(f"{cls.__name__}.time: time is registered automatically; don't declare it")
            if decl.attr in reserved:
                raise TypeError(f"{cls.__name__}.{decl.attr}: the name is used by Fmi3SlaveBase; pick another "
                                f"attribute name (name=... can still set the FMI name)")
            fmi_names = [decl.name] + ([decl.derivative_name] if decl.kind == "state" else [])
            for n in fmi_names:
                if n in names:
                    raise TypeError(f"{cls.__name__}: two variables are named {n!r} ({names[n]} and {decl.attr})")
                names[n] = decl.attr
            if decl.kind == "state":
                der = decl.derivative_attr
                if der in attrs or der in reserved or der in derivative_attrs:
                    raise TypeError(f"{cls.__name__}.{decl.attr}: State creates self.{der}, which is already used")
                derivative_attrs[der] = decl.attr
        cls._fmi_declarations = list(merged.values())

    def _register_declarations(self):
        """Register the class-level declarations: time first, then each in declaration order."""
        cls = type(self)
        for key in ("author", "license", "version", "copyright", "description"):
            value = getattr(cls, key, None)
            if isinstance(value, str):
                setattr(self, key, value)

        self._registering_declared = True
        try:
            self.time = 0.0
            self.register_variable(Float64("time", causality=Fmi3Causality.independent,
                                           variability=Fmi3Variability.continuous))
            self._declared_names.add("time")
            for decl in cls._fmi_declarations:
                self._register_declaration(decl)
        finally:
            self._registering_declared = False

    def _register_declaration(self, decl):
        attr = decl.attr
        setattr(self, attr, decl.fresh_default())
        var = decl.variable()
        if decl.shape:
            np = _numpy()
            var.getter = lambda a=attr: getattr(self, a).flatten().tolist()
            var._array_source = (self, attr)
            if var.variability != Fmi3Variability.constant:
                var.setter = lambda v, a=attr: setattr(self, a, np.reshape(v, getattr(self, a).shape))
                var._array_target = True
        else:
            var.getter = lambda a=attr: getattr(self, a)
            if var.variability != Fmi3Variability.constant:
                var.setter = lambda v, a=attr: setattr(self, a, v)
        self._register_unit(decl.unit)
        self.register_variable(var, has_event_indicator=decl.event_indicator)
        self._declared_names.add(decl.name)
        if decl.kind == "state":
            der = decl.derivative_attr
            setattr(self, der, 0.0)
            self._register_unit(decl.derivative_unit)
            dvar = Float64(decl.derivative_name, causality=Fmi3Causality.local,
                           variability=Fmi3Variability.continuous, derivative=var.value_reference,
                           unit=decl.derivative_unit,
                           getter=lambda a=der: getattr(self, a), setter=lambda v, a=der: setattr(self, a, v))
            self.register_variable(dvar)
            self._declared_names.add(decl.derivative_name)

    def _register_unit(self, text):
        if text and text not in self.units:
            self.units[text] = _decl.make_unit(text)

    def to_xml(self, model_options: Optional[Dict[str, Any]] = None) -> Element:
        """Build the XML representation of the model.
        
        Args:
            model_options (Dict[str, str]) : FMU model options
        
        Returns:
            (xml.etree.TreeElement.Element) XML description of the FMU
        """

        t = datetime.datetime.now(datetime.timezone.utc)
        date_str = t.isoformat(timespec="seconds")

        attrib = dict(
            fmiVersion="3.0",
            modelName=self.modelName,
            instantiationToken=f"{self.guid!s}",
            generationTool=f"PythonFMU3 {VERSION}",
            generationDateAndTime=date_str,
            variableNamingConvention="structured"
        )
        if self.description is not None:
            attrib["description"] = self.description
        if self.author is not None:
            attrib["author"] = self.author
        if self.license is not None:
            attrib["license"] = self.license
        if self.version is not None:
            attrib["version"] = self.version
        if self.copyright is not None:
            attrib["copyright"] = self.copyright

        root = Element("fmiModelDescription", attrib)

        model_options = model_options or {}

        def _resolve(option: ModelOptions) -> str:
            return str(model_options.get(option.name, option.value)).lower()

        options = dict()
        for option in FMI3_MODEL_OPTIONS_COMMON:
            options[option.name] = _resolve(option)
        
        options["modelIdentifier"] = self.modelName

        options_cs = options.copy()
        for option in FMI3_MODEL_OPTIONS_COSIM:
            options_cs[option.name] = _resolve(option)
        
        options_me = options.copy()
        for option in FMI3_MODEL_OPTIONS_MX:
            options_me[option.name] = _resolve(option)

        # check if we have cosim mixin or model exchange mixin
        if isinstance(self, ModelExchange):
            SubElement(root, "ModelExchange", attrib=options_me)
        
        if isinstance(self, CoSimulation):
            SubElement(root, "CoSimulation", attrib=options_cs)

        if self.units:
            unit_defs = SubElement(root, "UnitDefinitions")
            for _, unit in self.units.items():
                unit_defs.append(unit.to_xml())

        if self.type_definitions:
            type_defs = SubElement(root, "TypeDefinitions")
            for _, val in self.type_definitions.items():
                type_defs.append(val.to_xml())

        if len(self.log_categories) > 0:
            categories = SubElement(root, "LogCategories")
            for category, description in self.log_categories.items():
                categories.append(
                    Element(
                        "Category",
                        attrib={"name": category, "description": description},
                    )
                )

        if self.default_experiment is not None:
            attrib = dict()
            if self.default_experiment.start_time is not None:
                attrib["startTime"] = str(self.default_experiment.start_time)
            if self.default_experiment.stop_time is not None:
                attrib["stopTime"] = str(self.default_experiment.stop_time)
            if self.default_experiment.step_size is not None:
                attrib["stepSize"] = str(self.default_experiment.step_size)
            if self.default_experiment.tolerance is not None:
                attrib["tolerance"] = str(self.default_experiment.tolerance)
            SubElement(root, "DefaultExperiment", attrib)
            
        variables = SubElement(root, "ModelVariables")
        for v in self.vars.values():
            if ModelVariable.requires_start(v):
                self.__apply_start_value(v)
            variables.append(v.to_xml())

        structure = SubElement(root, "ModelStructure")
        outputs = list(
            filter(lambda v: v.causality == Fmi3Causality.output, self.vars.values())
        )

        continuous_state_derivatives = self._continuous_state_derivatives()

        allowed_variability = [None, Fmi3Initial.approx, Fmi3Initial.calculated]
        initial_unknown = list(
            filter(lambda v: (v.causality == Fmi3Causality.output and (v.initial in allowed_variability))
                              or v.causality == Fmi3Causality.calculatedParameter
                              or v in continuous_state_derivatives and v.initial in allowed_variability, self.vars.values())
        )

        for v in outputs:
            SubElement(structure, "Output", attrib=dict(valueReference=str(v.value_reference)))

        for v in continuous_state_derivatives:
            SubElement(structure, "ContinuousStateDerivative", attrib=dict(valueReference=str(v.value_reference)))

        for v in initial_unknown:
            SubElement(structure, "InitialUnknown", attrib=dict(valueReference=str(v.value_reference)))
        
        for v in self.event_indicators:
            SubElement(structure, "EventIndicator", attrib=dict(valueReference=str(v)))

        return root

    def _continuous_state_derivatives(self) -> List[Float64]:
        """Return the registered derivative variables (one per continuous state), in registration order."""
        return [
            v for v in self.vars.values()
            if isinstance(v, Float64)
            and v.variability == Fmi3Variability.continuous
            and v.derivative is not None
        ]

    def __apply_start_value(self, var: ModelVariable):
        vrs = [var.value_reference]
        if isinstance(var, Int32):
            refs = self.get_int32(vrs)
        elif isinstance(var, (Enumeration, Int64)):
            refs = self.get_int64(vrs)
        elif isinstance(var, UInt64):
            refs = [val.value for val in self.get_uint64(vrs)]
        elif isinstance(var, Float64):
            refs = self.get_float64(vrs)
        elif isinstance(var, Boolean):
            refs = self.get_boolean(vrs)
        elif isinstance(var, String):
            refs = self.get_string(vrs)
        else:
            raise Exception(f"Unsupported type {type(var)}!")
        var.start = refs if len(getattr(var, "dimensions", [])) > 0 else refs[0]

    def register_variable(self, var: ModelVariable, nested: bool = True, var_type: Any = None, has_event_indicator: bool = False):
        """Register a variable as FMU interface.
        
        Args:
            var (ModelVariable): The variable to be registered
            nested (bool): Optional, does the "." in the variable name reflect an object hierarchy to access it? Default True
        """
        if var.name in getattr(self, "_declared_names", ()) and not getattr(self, "_registering_declared", False):
            raise ValueError(f"{var.name!r} is already declared at class level"
                             + (" (time is registered automatically for models that declare variables)"
                                if var.name == "time" else "") + "; register it only once")
        variable_reference = len(self.vars)
        self.vars[variable_reference] = var
        # Set the unique value reference
        var.value_reference = variable_reference
        owner = self
        if var.getter is None and nested and "." in var.name:
            split = var.name.split(".")
            split.pop(-1)
            for s in split:
                owner = getattr(owner, s)
        if var.getter is None:
            if hasattr(var, "dimensions") and len(var.dimensions) > 0:
                var.getter = lambda: getattr(owner, var.local_name).flatten().tolist()
                var._array_source = (owner, var.local_name)  # lets the wrapper skip the list
            else:
                var.getter = lambda: getattr(owner, var.local_name)
        if var.setter is None and hasattr(owner, var.local_name) and var.variability != Fmi3Variability.constant:
            if hasattr(var, "dimensions") and len(var.dimensions) > 0:
                import numpy as np
                var.setter = lambda v: setattr(owner, var.local_name, np.reshape(v, getattr(owner, var.local_name).shape))
                var._array_target = True  # the default setter accepts a numpy array
            else:
                var.setter = lambda v: setattr(owner, var.local_name, v)
        
        if var_type:
            self.type_definitions[var_type.name] = var_type
            var.declared_type = var_type.name
            
        if has_event_indicator:
            self.register_event_indicator(var.value_reference)

    def register_event_indicator(self, vr):
        self.event_indicators.append(vr)

    def setup_experiment(self, start_time: float):
        pass

    def register_units(self, units: List[Unit]):
        for unit in units:
            self.units[unit.name] = unit

    def enter_initialization_mode(self):
        pass

    def exit_initialization_mode(self):
        pass

    def do_step(self, current_time: float, step_size: float) -> Fmi3StepResult:
        pass

    def terminate(self):
        pass

    def get_int32(self, vrs: List[int]) -> List[int]:
        refs = list()
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, Int32):
                if len(var.dimensions) == 0:
                    refs.append(int(var.getter()))
                else:
                    refs.extend(map(int, var.getter()))
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type Int32!"
                )
        return refs
    
    def get_int64(self, vrs: List[int]) -> List[int]:
        refs = list()
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, (Enumeration, Int64)):
                if len(var.dimensions) == 0:
                    refs.append(int(var.getter()))
                else:
                    refs.extend(map(int, var.getter()))
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type Int64!"
                )
        return refs

    def get_uint64(self, vrs: List[int]) -> List[ctypes.c_uint64]:
        refs = list()
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, UInt64):
                if len(var.dimensions) == 0:
                    val = var.getter()
                    refs.append(ctypes.c_uint64(val) if not isinstance(val, ctypes.c_uint64) else val)
                else:
                    refs.extend(map(ctypes.c_uint64, var.getter()))
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type Uint64!"
                )
        return refs

    def get_float64(self, vrs: List[int]) -> List[float]:
        refs = list()
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, Float64):
                if len(var.dimensions) == 0:
                    refs.append(float(var.getter()))
                else:
                    refs.extend(var.getter())
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type Float64!"
                )
        return refs

    # Fast path for the native wrapper: Float64 arrays cross the FMI boundary as one block of
    # memory instead of one Python float per element. It is used only when a requested
    # variable is an array with the default accessor; everything else (scalars, custom
    # getters/setters, a subclass overriding get_float64/set_float64, no numpy) goes through
    # get_float64/set_float64 exactly as before.

    def _get_float64_values(self, vrs: List[int]):
        """get_float64 for the wrapper: the values as native float64 bytes when that is faster,
        else the list from get_float64."""
        np = _numpy()
        if len(vrs) == 1 and np is not None and type(self).get_float64 is Fmi3SlaveBase.get_float64:
            var = self.vars[vrs[0]]            # the common case: one array variable
            source = getattr(var, "_array_source", None)
            if source is not None and isinstance(var, Float64):
                return np.asarray(getattr(*source), dtype=np.float64).tobytes()
        if (np is None or type(self).get_float64 is not Fmi3SlaveBase.get_float64
                or not any(isinstance(self.vars[vr], Float64) and hasattr(self.vars[vr], "_array_source")
                           for vr in vrs)):
            return self.get_float64(vrs)
        parts = []
        for vr in vrs:
            var = self.vars[vr]
            if not isinstance(var, Float64):
                return self.get_float64(vrs)    # raises the usual TypeError
            if len(var.dimensions) == 0:
                parts.append(np.array([float(var.getter())]))
            elif hasattr(var, "_array_source"):
                owner, name = var._array_source
                parts.append(np.asarray(getattr(owner, name), dtype=np.float64).ravel())
            else:
                parts.append(np.asarray(var.getter(), dtype=np.float64).ravel())
        return np.concatenate(parts).astype(np.float64, copy=False).tobytes()

    def _set_float64_values(self, vrs: List[int], data: bytes):
        """set_float64 for the wrapper; `data` holds the values as native float64."""
        np = _numpy()
        if (np is None or type(self).set_float64 is not Fmi3SlaveBase.set_float64
                or not all(isinstance(self.vars[vr], Float64) for vr in vrs)
                or not any(getattr(self.vars[vr], "_array_target", False) for vr in vrs)):
            return self.set_float64(vrs, memoryview(data).cast("d").tolist())
        values = np.frombuffer(data, dtype=np.float64)
        offset = 0
        for vr in vrs:
            var = self.vars[vr]
            size = var.size(self.vars)
            if size > 1:
                chunk = values[offset:offset + size]
                # copy: the buffer belongs to the wrapper and is read-only
                var.setter(chunk.copy() if getattr(var, "_array_target", False) else chunk.tolist())
            else:
                var.setter(float(values[offset]))
            offset += size

    def get_boolean(self, vrs: List[int]) -> List[bool]:
        refs = list()
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, Boolean):
                if len(var.dimensions) == 0:
                    refs.append(bool(var.getter()))
                else:
                    refs.extend(var.getter())
            
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type Boolean!"
                )
        return refs

    def get_string(self, vrs: List[int]) -> List[str]:
        refs = list()
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, String):
                refs.append(str(var.getter()))
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type String!"
                )
        return refs

    def set_int32(self, vrs: List[int], values: List[int]):
        offset = 0
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, Int32):
                size = var.size(self.vars)
                if size > 1:
                    var.setter(values[offset:offset+size])
                else:
                    var.setter(values[offset])
                offset += size
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type Int32!"
                )
                
    def set_int64(self, vrs: List[int], values: List[int]):
        offset = 0
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, (Enumeration, Int64)):
                size = var.size(self.vars)
                if size > 1:
                    var.setter(values[offset:offset+size])
                else:
                    var.setter(values[offset])
                offset += size
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type Int64!"
                )

    def set_uint64(self, vrs: List[int], values: List[int]):
        offset = 0
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, UInt64):
                size = var.size(self.vars)
                if size > 1:
                    var.setter(values[offset:offset+size])
                else:
                    var.setter(values[offset])
                offset += size
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type UInt64!"
                )

    def set_float64(self, vrs: List[int], values: List[float]):
        offset = 0
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, Float64):
                size = var.size(self.vars)
                if size > 1:
                    var.setter(values[offset:offset+size])
                else:
                    var.setter(values[offset])
                offset += size
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type Float64!"
                )

    def set_boolean(self, vrs: List[int], values: List[bool]):
        offset = 0
        for vr in vrs:
            var = self.vars[vr]
            if isinstance(var, Boolean):
                size = var.size(self.vars)
                if size > 1:
                    var.setter(values[offset:offset+size])
                else:
                    var.setter(values[offset])
                offset += size
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type Boolean!"
                )

    def set_string(self, vrs: List[int], values: List[str]):
        for vr, value in zip(vrs, values):
            var = self.vars[vr]
            if isinstance(var, String):
                var.setter(value)
            else:
                raise TypeError(
                    f"Variable with valueReference={vr} is not of type String!"
                )

    def _get_fmu_state(self) -> Dict[str, Any]:
        state = dict()
        for var in self.vars.values():
            state[var.name] = var.getter()
        return state

    def _set_fmu_state(self, state: Dict[str, Any]):
        vars_by_name = dict([(v.name, v) for v in self.vars.values()])
        for name, value in state.items():
            if name not in vars_by_name:
                setattr(self, name, value)
            else:
                v = vars_by_name[name]
                if v.setter is not None:
                    v.setter(value)

    def get_number_of_event_indicators(self) -> int:
        return len(self.event_indicators)

    def set_continuous_states(self, values: List[float]):
        offset = 0
        continuous_state_derivatives = self._continuous_state_derivatives()

        vrs = [v.derivative for v in continuous_state_derivatives]
        
        for vr in vrs:
            var = self.vars[vr]
            size = var.size(self.vars)
            if size > 1:
                var.setter(values[offset:offset+size])
            else:
                var.setter(values[offset])
            offset += size
        
    def get_continuous_states(self) -> List[float]:
        continuous_state_derivatives = self._continuous_state_derivatives()

        vrs = [v.derivative for v in continuous_state_derivatives]
        
        refs = list()
        for vr in vrs:
            var = self.vars[vr]
            if len(var.dimensions) == 0:
                refs.append(float(var.getter()))
            else:
                refs.extend(var.getter())
                
        return refs
    
    def get_number_of_continuous_states(self) -> int:
        continuous_state_derivatives = self._continuous_state_derivatives()
        return len(continuous_state_derivatives)
    
    def set_time(self, time: float):
        self.time = time

    @staticmethod
    def _fmu_state_to_bytes(state: Dict[str, Any]) -> bytes:
        return json.dumps(state).encode("utf-8")

    @staticmethod
    def _fmu_state_from_bytes(state: bytes) -> Dict[str, Any]:
        return json.loads(state.decode("utf-8"))

    def _get_log_queue(self):
        return self.log_queue

    def log(
        self,
        msg: str,
        status: Fmi3Status = Fmi3Status.ok,
        category: Optional[str] = None,
        debug: bool = False
    ):
        """Log a message to the FMU logger.
        
        Args:
            msg (str) : Log message
            status (Fmi3Status) : Optional, message status (default ok)
            category (str or None) : Optional, message category (default derived from status)
            debug (bool) : Optional, is this a debug message (default False)
        """
        if category is None:
            category = f"logStatus{status.name.capitalize()}"
            if category not in self.log_categories:
                category = "logAll"
        log_msg = LogMsg(status, category, msg, debug)
        self.log_queue.append(log_msg)

class Fmi3Slave(Fmi3SlaveBase, CoSimulation):
    pass