from datetime import datetime
import json

from pydantic import BaseModel, Field, TypeAdapter

from examples.models import ExampleTable
from pydantic_table.logger import logg
from pydantic_table.table_model.enums import (
    _PydanticTableUndefinedType,
    PydanticTableUndefined,
)
from pydantic_table.table_model.exceptions import PydanticTableTypeError
from pydantic_table.table_model.field import ColumnField, ColumnFieldInfo
from pydantic_table.table_model.model import TableModel
from tests.conftest import PATH_TO_CONFIGS

filename = "test_model"
model_config_path = PATH_TO_CONFIGS / f"{filename}.json"


def test_model():
    with open(model_config_path) as f:
        model = ExampleTable(**json.load(f))

    logg.debug("Example table")
    logg.debug(model)


def test_bad_model():
    try:

        class BadTable(TableModel, table_name="examples"):
            id: int = ColumnField(description="ID", primary_key=True)
            name: str = Field(description="Name")  # not allowed
            value: float = ColumnField(description="Value")

    except PydanticTableTypeError as e:
        logg.debug(e)


def test_column_field():
    column_info = ExampleTable.column_fields()["id"]
    dct = column_info.as_dict()

    logg.debug("Serialized")
    logg.debug(dct)

    rev_info = ColumnFieldInfo(**dct)
    logg.debug("Re-Serialized")
    logg.debug(rev_info)


def test_row():
    # new_column -> extra column (not present in model)
    # mydatetime -> missisng column (value not given, no default, validation delayed in case of schema change)
    # value -> mismatched column (value of incompatible type, validation delayed in case of schema change)
    row = ExampleTable(id=42, name="Alice", value="what", new_column="foo")
    # all fields including hidden special internal ones
    logg.debug(row.model_dump())
    # all column fields that are not missing or mismatched
    logg.debug(row.column_dump())
    # all data including exta and mismatched
    logg.debug(row.data_dump())


def test_undefined_type():
    adapter = TypeAdapter(float | _PydanticTableUndefinedType)

    obj = _PydanticTableUndefinedType()
    logg.debug(f"Instantiated: {adapter.validate_python(obj)}")
    logg.debug(f"Imported instance: {adapter.validate_python(PydanticTableUndefined)}")


def test_inherit():
    class ParentModel(TableModel):
        id: int = ColumnField(description="ID", primary_key=True)

    class ChildModel(ParentModel, table_name="child_model"):
        name: str = ColumnField(description="Name")

    child = ChildModel(id=1, name="foo")
    logg.debug(child)


def test_nested():
    class NestedModel(BaseModel):
        table_model: ExampleTable | list[ExampleTable]

    timestamp_now = datetime.now()
    data = [
        {"id": 42, "name": "Alice", "value": None, "mydatetime": timestamp_now},
        {"id": 67, "name": "Bob", "value": 1.618, "mydatetime": timestamp_now},
    ]
    nested_model = NestedModel(**{"table_model": data})
    logg.debug(nested_model)
