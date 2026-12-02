import enum
from typing import Any, Self

from pydantic_core import core_schema


class InternalAttr(str, enum.Enum):
    table_name = "table_name__"
    missing = "missing_columns__"
    extra = "extra_columns__"
    mismatch = "mismatch_columns__"

    @classmethod
    def values(cls) -> list[str]:
        return [c.value for c in cls]


class AttrDescription(str, enum.Enum):
    table_name = "Table name"
    missing = "Missing columns"
    extra = "Extra columns"
    mismatch = "Mismatched columns"

    @classmethod
    def from_attr(cls, attr: InternalAttr) -> str:
        return cls[attr.name].value


class _PydanticTableUndefinedType:
    """A type used as a sentinel for undefined column values."""

    def __copy__(self) -> Self: ...
    def __deepcopy__(self, memo: Any) -> Self: ...

    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        return core_schema.is_instance_schema(
            cls,
            serialization=core_schema.plain_serializer_function_ser_schema(
                lambda v: None, when_used="json"
            ),
        )

PydanticTableUndefined = _PydanticTableUndefinedType()