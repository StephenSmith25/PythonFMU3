from ._version import __version__
from .builder import FmuBuilder
from .cosimulation import CoSimulation
from .modelexchange import ModelExchange, Fmi3UpdateDiscreteStatesResult
from .enums import Fmi3Causality, Fmi3Initial, Fmi3Status, Fmi3Variability
from .fmi3slave import Fmi3Slave, Fmi3SlaveBase, Fmi3StepResult
from .declarations import Constant, Input, Local, Output, Parameter, State
from .variables import Boolean, Enumeration, Int32, Int64, UInt64, Float64, String, Dimension
from .default_experiment import DefaultExperiment
from .variable_types import Float64Type, EnumerationType
from .unit import BaseUnit, Unit


def load_ipython_extension(ipython):
    """``%load_ext pythonfmu3`` in Jupyter: adds the ``%%fmu`` cell magic (see pythonfmu3.notebook)."""
    from .notebook import load_ipython_extension as load
    load(ipython)
