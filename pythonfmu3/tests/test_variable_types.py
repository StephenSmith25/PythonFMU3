"""Type definitions: EnumerationType, Float64Type and Enumeration variables."""
import enum
import zipfile
from pathlib import Path
from xml.etree.ElementTree import fromstring

import pytest

from pythonfmu3 import EnumerationType, Float64Type
from pythonfmu3.builder import FmuBuilder
from pythonfmu3.variable_types import Item

HERE = Path(__file__).parent
Colour = enum.Enum("Colour", {"Red": 1, "Green": 2, "Blue": 3})


def test_enumeration_type_items_and_xml():
    t = EnumerationType(name="Colour", values=Colour, quantity="Hue")
    assert [i.name for i in t.items] == ["Red", "Green", "Blue"]
    assert t.get_value("Green").value == "2"
    xml = t.to_xml()
    assert xml.tag == "EnumerationType"
    assert xml.attrib == {"name": "Colour", "quantity": "Hue"}
    assert [(e.tag, e.get("name"), e.get("value")) for e in xml] == [
        ("Item", "Red", "1"), ("Item", "Green", "2"), ("Item", "Blue", "3")]


def test_enumeration_type_without_values_and_added_items():
    t = EnumerationType(name="Empty")
    assert t.items == [] and len(t.to_xml()) == 0
    t.add_value("On", 1, description="switched on")
    item = t.get_value("On")
    assert (item.name, item.value, item.description) == ("On", "1", "switched on")
    assert t.to_xml()[0].get("description") == "switched on"


def test_item_repr_is_readable():
    assert repr(Item("Red", 1, "warm")) == "Item(name=Red, value=1, description=warm)"


def test_float64_type_xml_skips_none():
    xml = Float64Type(name="Power", unit="W", quantity=None).to_xml()
    assert xml.tag == "Float64Type"
    assert xml.attrib == {"name": "Power", "unit": "W"}


@pytest.mark.skipif(not FmuBuilder.has_binary(), reason="needs the compiled wrapper")
def test_type_definitions_in_model_description(tmp_path):
    fmu = FmuBuilder.build_FMU(HERE / "slaves" / "pythonslave_enum.py", dest=tmp_path)
    with zipfile.ZipFile(fmu) as z:
        md = fromstring(z.read("modelDescription.xml"))
    types = md.find("TypeDefinitions")
    assert types is not None
    enum_type = types.find("EnumerationType[@name='Mode']")
    assert [i.get("name") for i in enum_type.findall("Item")] == ["Off", "Heat", "Cool"]
    assert types.find("Float64Type[@name='Power']").get("unit") == "W"
    mode = md.find("ModelVariables/Enumeration[@name='mode']")
    assert mode is not None and mode.get("declaredType") == "Mode" and mode.get("start") == "1"
    power = md.find("ModelVariables/Float64[@name='power']")
    assert power.get("declaredType") == "Power"
