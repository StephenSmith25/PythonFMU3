"""``pythonfmu3 migrate``: rewrite a model's ``register_variable`` calls as class-level declarations.

The model is loaded and instantiated, so every variable's type, causality, variability,
initial, unit and derivative come from what the model really registers; the source is only
used for where things are and for each variable's default expression. A variable is moved to
the class only when that is safe:

- its ``register_variable`` call is a statement of its own directly in ``__init__`` (not in a
  loop, an ``if`` or a helper function), with a literal name and no getter, setter or type;
- its attribute is set once directly in ``__init__`` from an expression that doesn't use
  ``self`` or ``__init__``'s local names, so it can move to the class body;
- it is a Float64, Int32, Int64, UInt64, Boolean or String with causality input, output,
  parameter or local.

Everything else stays as it is: mixing both styles is allowed. Before writing, the new model
is loaded and its model description compared with the old one, variable by variable (by
name); any difference stops the migration. Value references can change (``time`` comes first,
and a state's derivative follows it); importers read them from the model description.
"""
import ast
import inspect
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.etree.ElementTree import tostring

from .enums import Fmi3Causality, Fmi3Initial, Fmi3Variability
from .declarations import make_unit
from .fmi3slave import Fmi3SlaveBase
from .variables import Boolean, Float64, Int32, Int64, String, UInt64

_TYPES = {Float64: "float", Int32: "int", Int64: "int", UInt64: "int", Boolean: "bool", String: "str"}
_TYPE_NAMES = {"Float64", "Int32", "Int64", "UInt64", "Boolean", "String"}
_METADATA = ("author", "license", "version", "copyright", "description")


class MigrationError(Exception):
    pass


def _effective_initial(causality, variability, initial):
    """FMI 3.0's default for an omitted initial (the table in section 2.4.7.5)."""
    if initial is not None:
        return initial
    if variability == "constant":
        return "exact"
    if causality in ("parameter", "structuralParameter"):
        return "exact"
    if causality in ("output", "local", "calculatedParameter"):
        return "calculated"
    return None


# --- loading --------------------------------------------------------------------------------

def _load_module(path: Path):
    """Run the script from its current source (never stale bytecode; see studio.worker.load_source)."""
    from .studio.worker import load_source
    return load_source(Path(path), f"_pythonfmu3_migrate_{uuid.uuid4().hex}")


def _models(module) -> List[type]:
    return [obj for obj in vars(module).values()
            if inspect.isclass(obj) and issubclass(obj, Fmi3SlaveBase) and obj.__module__ == module.__name__
            and not inspect.isabstract(obj)]


def _instantiate(cls):
    return cls(instance_name="migrate", resources=None, visible=False)


# --- comparing model descriptions --------------------------------------------------------------

def describe(instance) -> Dict:
    """The model description as comparable data, with value references replaced by names."""
    root = instance.to_xml()
    names = {int(v.get("valueReference")): v.get("name") for v in root.find("ModelVariables")}
    variables = {}
    for v in root.find("ModelVariables"):
        attrib = {k: val for k, val in v.attrib.items() if k != "valueReference"}
        if "derivative" in attrib:
            attrib["derivative"] = names[int(attrib["derivative"])]
        attrib["_type"] = v.tag
        # FMI defaults, so that an omitted attribute equals the explicit default
        attrib.setdefault("causality", "local")
        attrib.setdefault("variability", "continuous" if v.tag in ("Float64", "Float32") else "discrete")
        initial = _effective_initial(attrib["causality"], attrib["variability"], attrib.get("initial"))
        if initial is not None:
            attrib["initial"] = initial
        attrib["_dimensions"] = tuple(
            tuple(sorted((k, names[int(val)] if k == "valueReference" else val) for k, val in d.attrib.items()))
            for d in v)
        variables[v.get("name")] = attrib
    structure = {}
    for e in root.find("ModelStructure"):
        structure.setdefault(e.tag, set()).add(names[int(e.get("valueReference"))])
    units = {}
    defs = root.find("UnitDefinitions")
    for u in (defs if defs is not None else []):
        units[u.get("name")] = tostring(u)
    meta = {k: v for k, v in root.attrib.items() if k not in ("instantiationToken", "generationDateAndTime")}
    interfaces = sorted(e.tag for e in root if e.tag in ("ModelExchange", "CoSimulation"))
    return dict(variables=variables, structure=structure, units=units, meta=meta, interfaces=interfaces)


def differences(old: Dict, new: Dict, cls=None) -> Tuple[List[str], List[str]]:
    """(problems, notes) between two describe() results. A ``time`` the old model lacked is a note."""
    problems, notes = [], []
    for name in sorted(set(old["variables"]) | set(new["variables"])):
        a, b = old["variables"].get(name), new["variables"].get(name)
        if a is None:
            if name == "time" and b.get("causality") == "independent":
                notes.append("adds the variable time (registered automatically for declared models)")
            else:
                problems.append(f"{name}: only in the new model")
        elif b is None:
            problems.append(f"{name}: missing from the new model")
        elif a != b:
            keys = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
            problems.append(f"{name}: " + ", ".join(f"{k} {a.get(k)!r} -> {b.get(k)!r}" for k in keys))
    for tag in sorted(set(old["structure"]) | set(new["structure"])):
        a, b = old["structure"].get(tag, set()), new["structure"].get(tag, set())
        if tag == "InitialUnknown" or a == b:
            continue
        problems.append(f"ModelStructure {tag}: {sorted(a)} -> {sorted(b)}")
    if old["structure"].get("InitialUnknown", set()) != new["structure"].get("InitialUnknown", set()) - {"time"}:
        problems.append("ModelStructure InitialUnknown differs")
    for name in sorted(set(old["units"]) | set(new["units"])):
        if name not in old["units"] and name in new["units"]:
            notes.append(f"adds the missing definition of the unit {name}")
        elif old["units"].get(name) != new["units"].get(name):
            problems.append(f"unit {name}: definitions differ")
    for key in sorted(set(old["meta"]) | set(new["meta"])):
        if key == "modelName" or old["meta"].get(key) == new["meta"].get(key):
            continue
        if (cls is not None and old["meta"].get(key) is None and key in _METADATA
                and getattr(cls, key, None) == new["meta"].get(key)):
            notes.append(f"{key}: now {new['meta'][key]!r}, from the class attribute the old model ignored")
        else:
            problems.append(f"{key}: {old['meta'].get(key)!r} -> {new['meta'].get(key)!r}")
    if old["interfaces"] != new["interfaces"]:
        problems.append(f"interfaces {old['interfaces']} -> {new['interfaces']}")
    return problems, notes


# --- reading the source ----------------------------------------------------------------------

def _is_self_attr(node, attr=None) -> bool:
    return (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self"
            and (attr is None or node.attr == attr))


def _is_super_init(stmt) -> bool:
    return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Attribute) and stmt.value.func.attr == "__init__")


def _self_call(stmt, method) -> Optional[ast.Call]:
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and _is_self_attr(stmt.value.func, method):
        return stmt.value
    return None


def _assigned_attrs(func: ast.FunctionDef) -> set:
    """Attributes a method sets: ``self.x = ...``, ``self.x[...] = ...`` or ``setattr(self, "x", ...)``."""
    out = set()
    for node in ast.walk(func):
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                while isinstance(t, ast.Subscript):
                    t = t.value
                for leaf in ast.walk(t):
                    if _is_self_attr(leaf):
                        out.add(leaf.attr)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "setattr"
                and len(node.args) >= 2 and isinstance(node.args[0], ast.Name) and node.args[0].id == "self"
                and isinstance(node.args[1], ast.Constant)):
            out.add(node.args[1].value)
    return out


class _Init:
    """The parts of ``__init__`` the migration needs, from its top-level statements."""

    def __init__(self, func: ast.FunctionDef, source: str, cls_node: Optional[ast.ClassDef] = None):
        self.func = func
        self.source = source
        self.locals = {a.arg for a in func.args.args + func.args.kwonlyargs}
        for extra in (func.args.vararg, func.args.kwarg):
            if extra:
                self.locals.add(extra.arg)
        for node in ast.walk(func):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                self.locals.add(node.id)
        self.assignments: Dict[str, List[ast.stmt]] = {}
        self.registrations: Dict[str, ast.stmt] = {}
        self.register_units: List[ast.stmt] = []
        self.metadata: Dict[str, ast.stmt] = {}
        for stmt in func.body:
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                if len(targets) == 1 and _is_self_attr(targets[0]):
                    self.assignments.setdefault(targets[0].attr, []).append(stmt)
            call = _self_call(stmt, "register_variable")
            if call is not None and call.args and isinstance(call.args[0], ast.Call):
                var = call.args[0]
                if (isinstance(var.func, ast.Name) and var.func.id in _TYPE_NAMES and var.args
                        and isinstance(var.args[0], ast.Constant) and isinstance(var.args[0].value, str)):
                    self.registrations.setdefault(var.args[0].value, stmt)
            if _self_call(stmt, "register_units") is not None:
                self.register_units.append(stmt)
        # everything else that mentions self.<attr> (other than one plain assignment) pins it
        self.pinned = set()
        for attr, stmts in self.assignments.items():
            if len(stmts) > 1:
                self.pinned.add(attr)
        for node in ast.walk(func):
            if isinstance(node, (ast.AugAssign,)) and _is_self_attr(node.target):
                self.pinned.add(node.target.attr)
        # a method called in __init__ before an attribute's assignment may set the attribute;
        # declared, the method would change the declared value instead of being overwritten
        methods = {n.name: _assigned_attrs(n) for n in (cls_node.body if cls_node else [])
                   if isinstance(n, ast.FunctionDef) and n.name != "__init__"}
        for attr, stmts in self.assignments.items():
            for stmt in func.body:
                if stmt is stmts[0]:
                    break
                for call in (n for n in ast.walk(stmt) if isinstance(n, ast.Call)):
                    if _is_self_attr(call.func) and attr in methods.get(call.func.attr, ()):
                        self.pinned.add(attr)

    def text(self, node) -> str:
        return ast.get_source_segment(self.source, node)

    def movable_value(self, attr) -> Optional[ast.expr]:
        """The expression assigned to self.<attr>, if it can move to the class body."""
        if attr in self.pinned or attr not in self.assignments:
            return None
        stmt = self.assignments[attr][0]
        value = stmt.value
        if value is None:
            return None
        for node in ast.walk(value):
            if isinstance(node, ast.Name) and (node.id == "self" or node.id in self.locals):
                return None
            if isinstance(node, (ast.Lambda, ast.NamedExpr, ast.Await, ast.Yield, ast.YieldFrom)):
                return None
        return value


# --- planning ----------------------------------------------------------------------------------

class _Plan:
    def __init__(self):
        self.declarations: List[str] = []
        self.helpers: set = set()
        self.extra_imports: set = set()
        self.remove: List[ast.stmt] = []
        self.class_attrs: List[str] = []
        self.moved: List[str] = []
        self.kept: List[Tuple[str, str]] = []


def _helper_for(var, is_state) -> Tuple[str, Dict]:
    """Which helper reproduces var, and the keyword arguments it needs beyond its defaults."""
    kw = {}
    c, v = var.causality, var.variability
    float_default = Fmi3Variability.continuous if isinstance(var, Float64) else Fmi3Variability.discrete
    if is_state:
        helper, default_var, default_initial = "State", Fmi3Variability.continuous, Fmi3Initial.exact
        if c != Fmi3Causality.output:
            kw["causality"] = f"Fmi3Causality.{c.name}"
    elif c == Fmi3Causality.input:
        helper, default_var, default_initial = "Input", float_default, None
    elif c == Fmi3Causality.output:
        helper, default_var, default_initial = "Output", float_default, None
    elif c == Fmi3Causality.parameter:
        helper, default_var, default_initial = "Parameter", Fmi3Variability.fixed, None
        if v == Fmi3Variability.tunable:
            kw["tunable"] = "True"
            default_var = Fmi3Variability.tunable
    elif c in (None, Fmi3Causality.local) and v == Fmi3Variability.constant:
        helper, default_var, default_initial = "Constant", Fmi3Variability.constant, None
    elif c in (None, Fmi3Causality.local):
        helper, default_var, default_initial = "Local", float_default, None
    else:
        raise MigrationError(f"causality {c.name}")
    if v is None:  # the FMI default
        v = float_default
    if v != default_var:
        kw["variability"] = f"Fmi3Variability.{v.name}"
    def effective(initial):
        return _effective_initial((c or Fmi3Causality.local).name, v.name, initial.name if initial else None)
    if effective(var.initial) != effective(default_initial):
        if var.initial is None:
            raise MigrationError("no initial (the declaration would set one)")
        kw["initial"] = f"Fmi3Initial.{var.initial.name}"
    return helper, kw


def _plan(cls, instance, init: _Init, module) -> _Plan:
    from .declarations import Declaration
    plan = _Plan()
    variables = list(instance.vars.values())
    by_vr = {v.value_reference: v for v in variables}
    derivative_of = {}  # state vr -> derivative variable
    for v in variables:
        if isinstance(v, Float64) and getattr(v, "derivative", None) is not None:
            derivative_of[int(v.derivative)] = v
    events = set(instance.event_indicators)

    # time
    time_var = next((v for v in variables if v.name == "time"), None)
    if time_var is not None:
        if (time_var.causality != Fmi3Causality.independent or "time" not in init.registrations
                or init.movable_value("time") is None and "time" in init.assignments):
            raise MigrationError("time is registered in a way the migration can't reproduce")
        plan.remove.append(init.registrations["time"])
        plan.remove.extend(init.assignments.get("time", []))

    handled_derivatives = set()
    for var in variables:
        name = var.name
        if name == "time" or (isinstance(var, Float64) and var.derivative is not None):
            continue  # derivatives move with their state
        reason = _why_not(var, init, events, derivative_of, by_vr)
        if reason:
            plan.kept.append((name, reason))
            continue
        attr = var.local_name  # the attribute the old getter reads
        value = init.movable_value(attr)
        is_state = var.value_reference in derivative_of
        try:
            helper, kw = _helper_for(var, is_state)
        except MigrationError as e:
            plan.kept.append((name, str(e)))
            continue
        default_src = init.text(value)
        annotation = _TYPES[type(var)]
        if var.unit if isinstance(var, Float64) else False:
            kw["unit"] = repr(var.unit)
        if var.description:
            kw["description"] = repr(var.description)
        if name != attr:
            kw["name"] = repr(name)
        if var.value_reference in events:
            kw["event_indicator"] = "True"
        # does the default + annotation give the right FMI type? if not, say it
        current = getattr(instance, attr)
        probe = Declaration(current)
        probe.attr = attr
        try:
            probe.resolve(annotation if not getattr(var, "dimensions", None) else None, cls.__name__)
            inferred = probe.fmi_type
        except TypeError:
            inferred = None
        if getattr(var, "dimensions", None):
            annotation = None
        if inferred is not type(var):
            kw["type"] = type(var).__name__
            plan.extra_imports.add(type(var).__name__)
        if is_state:
            der = derivative_of[var.value_reference]
            if der.name != f"der({name})":
                kw["der_name"] = repr(der.name)
            der_attr = der.local_name
            if der_attr != f"der_{attr}":
                kw["der_attr"] = repr(der_attr)
            plan.remove.append(init.registrations[der.name])
            plan.remove.extend(init.assignments.get(der_attr, []))
            handled_derivatives.add(der.value_reference)
        for k in ("variability", "initial", "causality"):
            if k in kw:
                plan.extra_imports.add(kw[k].split(".")[0])
        args = ", ".join([default_src] + [f"{k}={val}" for k, val in kw.items()])
        prefix = f"{attr}: {annotation}" if annotation else attr
        plan.declarations.append(f"{prefix} = {helper}({args})")
        plan.helpers.add(helper)
        plan.remove.append(init.registrations[name])
        plan.remove.extend(init.assignments[attr])
        plan.moved.append(name)

    for var in variables:
        if isinstance(var, Float64) and var.derivative is not None and var.value_reference not in handled_derivatives:
            plan.kept.append((var.name, f"the derivative of {by_vr[int(var.derivative)].name}, which stays"))

    # units: drop register_units when the moved variables use every unit it defines and the
    # automatic definitions are identical
    if init.register_units and plan.moved:
        moved = set(plan.moved)
        used_by_moved, used_by_kept = set(), set()
        for v in variables:
            unit = getattr(v, "unit", None)
            if unit:
                owner = by_vr[int(v.derivative)].name if isinstance(v, Float64) and v.derivative is not None else v.name
                (used_by_moved if owner in moved else used_by_kept).add(unit)
        standard = all(tostring(u.to_xml()) == tostring(make_unit(name).to_xml())
                       for name, u in instance.units.items())
        if standard and set(instance.units) == used_by_moved and not (used_by_kept & set(instance.units)):
            plan.remove.extend(init.register_units)

    # metadata
    if plan.moved:
        plan.remove.extend(_unused_locals(init, plan.remove))
        super_line = next((st.lineno for st in init.func.body if _is_super_init(st)), None)
        for key in _METADATA:
            stmts = init.assignments.get(key, [])
            if super_line is None or any(st.lineno < super_line for st in stmts):
                continue
            if len(stmts) != 1 or not isinstance(stmts[0].value, ast.Constant):
                continue
            value = stmts[0].value.value
            if value is None:
                plan.remove.append(stmts[0])
            elif isinstance(value, str):
                plan.class_attrs.append(f"{key} = {value!r}")
                plan.remove.append(stmts[0])
    return plan


def _unused_locals(init: _Init, removed) -> List[ast.stmt]:
    """Local assignments in __init__ (``unit1 = Unit(...)``, ``tunable = dict(...)``) that only the
    removed statements used."""
    out = []
    while True:
        gone = {id(s) for s in list(removed) + out}
        found = False
        for stmt in init.func.body:
            if id(stmt) in gone or not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                                        and isinstance(stmt.targets[0], ast.Name)):
                continue
            name = stmt.targets[0].id

            def uses(statements):
                return any(isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)
                           for st in statements for n in ast.walk(st))
            removed_stmts = [st for st in init.func.body if id(st) in gone]
            kept_stmts = [st for st in init.func.body if id(st) not in gone and st is not stmt]
            if uses(removed_stmts) and not uses(kept_stmts):
                out.append(stmt)
                found = True
        if not found:
            return out

def _why_not(var, init: _Init, events, derivative_of, by_vr) -> Optional[str]:
    name = var.name
    if type(var) not in _TYPES:
        return f"{type(var).__name__} variables aren't declared at class level"
    if name not in init.registrations:
        return "registered in a loop, a condition or a helper function"
    call = init.registrations[name].value
    keywords = {k.arg: k.value for k in call.keywords}
    var_kw = {k.arg for k in call.args[0].keywords}
    if "var_type" in keywords or len(call.args) > 1 or var.declared_type:
        return "uses a declared type"
    if {"getter", "setter"} & var_kw:
        return "has its own getter or setter"
    nested = keywords.get("nested")
    nested_false = isinstance(nested, ast.Constant) and nested.value is False
    if "." in name and not nested_false:
        return "its name follows an object hierarchy (nested=True)"
    if "dimensions" in var_kw and any(d.value_reference for d in var.dimensions):
        return "its size is another variable"
    attr = var.local_name  # the attribute the old getter reads
    if init.movable_value(attr) is None:
        return f"self.{attr} is set from something only available in __init__"
    if var.value_reference in derivative_of:
        der = derivative_of[var.value_reference]
        if type(var) is not Float64 or getattr(var, "dimensions", None):
            return "an array state"
        if der.name not in init.registrations or _why_not_derivative(der, init):
            return f"its derivative {der.name} can't move"
        if der.unit and var.unit is None:
            return "its derivative has a unit but the state hasn't"
        from .declarations import derivative_unit
        if (der.unit or None) != (derivative_unit(var.unit) if var.unit else None):
            return f"its derivative's unit {der.unit!r} isn't the automatic one"
        if der.description:
            return "its derivative has a description"
    return None


def _why_not_derivative(der, init: _Init) -> Optional[str]:
    call = init.registrations[der.name].value
    if {k.arg for k in call.args[0].keywords} & {"getter", "setter"}:
        return "getter"
    keywords = {k.arg: k.value for k in call.keywords}
    nested = keywords.get("nested")
    if "." in der.name and not (isinstance(nested, ast.Constant) and nested.value is False):
        return "nested"
    if der.causality not in (None, Fmi3Causality.local) or der.variability != Fmi3Variability.continuous \
            or der.initial is not None:
        return "kind"
    return None


# --- writing -----------------------------------------------------------------------------------

def _rewrite(source: str, cls_node: ast.ClassDef, init: _Init, plan: _Plan) -> str:
    lines = source.splitlines(keepends=True)
    drop = set()
    for stmt in plan.remove:
        drop.update(range(stmt.lineno - 1, stmt.end_lineno))
    # comment lines directly above a run of removed statements go with them
    for stmt in plan.remove:
        nxt = stmt.end_lineno
        while nxt < len(lines) and lines[nxt].strip() and (nxt in drop or lines[nxt].strip().startswith("#")):
            if not lines[nxt].strip().startswith("#") and nxt not in drop:
                break
            nxt += 1
        group_end_kept = nxt < len(lines) and lines[nxt].strip() and nxt not in drop
        i = stmt.lineno - 2
        while i >= 0 and lines[i].strip().startswith("#") and not group_end_kept:
            drop.add(i)
            i -= 1
    body_indent = " " * cls_node.body[0].col_offset
    remaining = [s for s in init.func.body if not any(s is r for r in plan.remove)]
    remove_init = all(_is_super_init(s) for s in remaining)
    if remove_init:
        start = init.func.lineno - 1 - len(init.func.decorator_list)
        drop.update(range(start, init.func.end_lineno))
        # and comment or blank lines inside it
    # where the declarations go: after the docstring, else after the class line
    first = cls_node.body[0]
    has_doc = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
    insert_at = first.end_lineno if has_doc else cls_node.body[0].lineno - 1
    new_block = []
    if plan.class_attrs:
        new_block += [f"{body_indent}{a}\n" for a in plan.class_attrs] + ["\n"]
    new_block += [f"{body_indent}{d}\n" for d in plan.declarations]
    new_block.append("\n")
    if has_doc:
        new_block.insert(0, "\n")
    out, seam = [], []   # seam[i]: a dropped line or the new block sits just before out[i]
    pending = False
    for i, line in enumerate(lines):
        if i == insert_at:
            out.extend(new_block)
            seam.extend([True] * len(new_block))
            pending = True
        if i in drop:
            pending = True
            continue
        out.append(line)
        seam.append(pending)
        pending = False
    # where something was removed, runs of blank lines shrink to one
    result = []
    for i, line in enumerate(out):
        blank = not line.strip()
        if blank and result and not result[-1].strip() and (seam[i] or (i and seam[i - 1]) or _near_seam(seam, out, i)):
            continue
        result.append("\n" if blank else line)
    return "".join(result)


def _near_seam(seam, out, i) -> bool:
    """True if the run of blank lines containing out[i] touches a removal."""
    j = i
    while j >= 0 and not out[j].strip():
        if seam[j]:
            return True
        j -= 1
    j = i
    while j < len(out) and not out[j].strip():
        if seam[j]:
            return True
        j += 1
    return j < len(out) and seam[j]


def _add_imports(text: str, names: set) -> str:
    if not names:
        return text
    tree = ast.parse(text)
    imports = [n for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "pythonfmu3"]
    present = {a.name for n in imports for a in n.names}
    missing = sorted(names - present)
    if not missing:
        return text
    lines = text.splitlines(keepends=True)
    last = imports[-1] if imports else None
    if last is not None and last.lineno == last.end_lineno and "(" not in lines[last.lineno - 1]:
        # extend the existing import line
        names_now = [a.name + (f" as {a.asname}" if a.asname else "") for a in last.names]
        merged = "from pythonfmu3 import " + ", ".join(names_now + missing)
        if len(merged) <= 99:
            indent = lines[last.lineno - 1][:last.col_offset]
            lines[last.lineno - 1] = indent + merged + "\n"
            return "".join(lines)
    line = f"from pythonfmu3 import {', '.join(missing)}\n"
    at = last.end_lineno if last is not None else 0
    lines.insert(at, line)
    return "".join(lines)


def _prune_imports(text: str) -> str:
    """Drop names from ``from pythonfmu3 import ...`` lines that are no longer used."""
    tree = ast.parse(text)
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    used |= {n.value.id for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    lines = text.splitlines(keepends=True)
    for node in sorted((n for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "pythonfmu3"),
                       key=lambda n: -n.lineno):
        keep = [a for a in node.names if (a.asname or a.name) in used or a.name == "*"]
        if len(keep) == len(node.names):
            continue
        replacement = [] if not keep else [
            "from pythonfmu3 import " + ", ".join(a.name + (f" as {a.asname}" if a.asname else "") for a in keep) + "\n"]
        lines[node.lineno - 1:node.end_lineno] = replacement
    return "".join(lines)


# --- entry points ------------------------------------------------------------------------------

class Result:
    def __init__(self, source: str, text: str, report: List[str], changed: bool):
        self.source, self.text, self.report, self.changed = source, text, report, changed


def migrate_source(path: Path) -> Result:
    """Migrate every model class in the script at ``path``; returns the new text and a report."""
    path = Path(path)
    source = path.read_text()
    module = _load_module(path)
    tree = ast.parse(source)
    report: List[str] = []
    text = source
    changed = False
    needed: set = set()
    for cls in _models(module):
        if vars(cls).get("_fmi_declarations"):
            report.append(f"{cls.__name__}: already declares its variables; nothing to do")
            continue
        tree = ast.parse(text)
        cls_node = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls.__name__), None)
        func = next((n for n in (cls_node.body if cls_node else []) if isinstance(n, ast.FunctionDef)
                     and n.name == "__init__"), None)
        if func is None:
            report.append(f"{cls.__name__}: no __init__ in the class; nothing to do")
            continue
        try:
            instance = _instantiate(cls)
        except Exception as e:  # the model needs something only an importer provides
            report.append(f"{cls.__name__}: couldn't be instantiated ({type(e).__name__}: {e}); left as it is")
            continue
        init = _Init(func, text, cls_node)
        try:
            plan = _plan(cls, instance, init, module)
        except MigrationError as e:
            report.append(f"{cls.__name__}: {e}; left as it is")
            continue
        if not plan.moved:
            report.append(f"{cls.__name__}: no variable can move; left as it is")
            report += [f"  kept {n}: {why}" for n, why in plan.kept]
            continue
        text = _rewrite(text, cls_node, init, plan)
        needed |= plan.helpers | plan.extra_imports
        changed = True
        report.append(f"{cls.__name__}: declared {len(plan.moved)} variable(s) at class level")
        report += [f"  kept {n} as register_variable: {why}" for n, why in plan.kept]
    if changed:
        text = _prune_imports(text)
        text = _add_imports(text, needed)
        text, renumbered = _renumber(path, module, text)
        report += renumbered
        report += _check(path, module, text)
    return Result(source, text, report, changed)


def _load_text(path: Path, text: str):
    with tempfile.TemporaryDirectory() as tmp:
        new_path = Path(tmp) / path.name
        new_path.write_text(text)
        sys.path.insert(0, str(path.parent))
        try:
            return _load_module(new_path)
        except Exception as e:
            raise MigrationError(f"the migrated script doesn't load ({type(e).__name__}: {e})") from e
        finally:
            sys.path.remove(str(path.parent))


def _renumber(path: Path, old_module, text: str) -> Tuple[str, List[str]]:
    """Variables that stay as register_variable may refer to others by value reference number
    (``derivative=3``, ``Dimension(valueReference="1")``). Declared variables are numbered first,
    so those numbers change: rewrite each literal to the new number of the same variable."""
    new_module = _load_text(path, text)
    tree = ast.parse(text)
    edits = []  # (start line, start col, end line, end col, new text)
    notes = []
    for cls in _models(old_module):
        new_cls = getattr(new_module, cls.__name__, None)
        node = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls.__name__), None)
        if new_cls is None or node is None:
            continue
        try:
            old_vars = _instantiate(cls).vars
            new_vars = _instantiate(new_cls).vars
        except Exception:
            continue
        old_name = {vr: v.name for vr, v in old_vars.items()}
        new_vr = {v.name: vr for vr, v in new_vars.items()}
        for call in (n for n in ast.walk(node) if isinstance(n, ast.Call)):
            literal = None
            if isinstance(call.func, ast.Name) and call.func.id in _TYPE_NAMES:
                literal = next((k.value for k in call.keywords if k.arg == "derivative"), None)
            elif isinstance(call.func, ast.Name) and call.func.id == "Dimension":
                literal = next((k.value for k in call.keywords if k.arg == "valueReference"), None)
            if not isinstance(literal, ast.Constant) or isinstance(literal.value, bool):
                continue
            try:
                old = int(literal.value)
            except (TypeError, ValueError):
                continue
            target = old_name.get(old)
            if target is None or target not in new_vr or new_vr[target] == old:
                continue
            value = new_vr[target] if isinstance(literal.value, int) else str(new_vr[target])
            edits.append((literal.lineno, literal.col_offset, literal.end_lineno, literal.end_col_offset, repr(value)))
            notes.append(f"{cls.__name__}: value reference {old} ({target}) is now {new_vr[target]} where a kept "
                         f"variable refers to it")
    if not edits:
        return text, []
    lines = text.splitlines(keepends=True)
    for l0, c0, l1, c1, new in sorted(edits, reverse=True):
        if l0 != l1:
            raise MigrationError("a value reference literal spans lines")
        line = lines[l0 - 1]
        b = line.encode()  # AST columns are UTF-8 byte offsets
        lines[l0 - 1] = (b[:c0] + new.encode() + b[c1:]).decode()
    return "".join(lines), notes


def _check(path: Path, old_module, text: str) -> List[str]:
    """Load the new text and compare every model's description with the old one."""
    new_module = _load_text(path, text)
    notes = []
    for cls in _models(old_module):
        new_cls = getattr(new_module, cls.__name__, None)
        try:
            old = describe(_instantiate(cls))
        except Exception:
            continue
        if new_cls is None:
            raise MigrationError(f"{cls.__name__} is missing after the migration")
        try:
            new = describe(_instantiate(new_cls))
        except Exception as e:
            raise MigrationError(f"{cls.__name__}: the migrated model fails ({type(e).__name__}: {e})") from e
        problems, extra = differences(old, new, cls)
        if problems:
            raise MigrationError(f"{cls.__name__}: the migrated model differs:\n  " + "\n  ".join(problems))
        notes += [f"{cls.__name__}: {n}" for n in extra]
        notes.append(f"{cls.__name__}: checked: same variables, types, start values, units and structure")
    return notes


def create_command_parser(parser):
    parser.add_argument("script", help="Python script with the model class(es)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-o", "--output", help="where to write the migrated script (default: <script>_declared.py)")
    group.add_argument("--in-place", action="store_true", help="overwrite the script")
    group.add_argument("--check", action="store_true", help="only report what would change")
    parser.set_defaults(execute=_execute)


def _execute(script, output=None, in_place=False, check=False):
    path = Path(script)
    try:
        result = migrate_source(path)
    except MigrationError as e:
        print(f"Not migrated: {e}", file=sys.stderr)
        raise SystemExit(1) from None
    for line in result.report:
        print(line, file=sys.stderr)
    if not result.changed or check:
        return None
    target = path if in_place else Path(output) if output else path.with_name(f"{path.stem}_declared.py")
    target.write_text(result.text)
    print(f"Wrote {target}", file=sys.stderr)
    return target
