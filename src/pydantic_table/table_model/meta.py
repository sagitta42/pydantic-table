import sys

if sys.version_info >= (3, 14):
    import annotationlib

from typing import Any, Type, Union, dataclass_transform

from pydantic import Field
from pydantic._internal._model_construction import ModelMetaclass, NoInitField
from pydantic.fields import PrivateAttr

from pydantic_table.logger import logg
from pydantic_table.table_model.exceptions import PydanticTableTypeError
from pydantic_table.table_model.field import ColumnFieldInfo, ColumnField
from pydantic_table.table_model.enums import (
    AttrDescription,
    InternalAttr,
    _PydanticTableUndefinedType,
)


def nested_merge(first: dict, second: dict) -> dict:
    for key, b_val in second.items():
        if key in first and isinstance(first[key], dict) and isinstance(b_val, dict):
            nested_merge(first[key], b_val)
        else:
            first[key] = b_val
    return first


@dataclass_transform(
    kw_only_default=True,
    field_specifiers=(ColumnField, Field, PrivateAttr, NoInitField),
)
class TableMeta(ModelMetaclass):
    """
    Metaclass for TableModel creation.

    Takes care of fields hidden to user (extra, missing, and mismatched columns due to schema changes).
    Widens annotation of each field to include PydanticTableUndefined to account for missing or mismatched columns.
    Requires model fields to be defined via ColumnField rather than standard Field.
    """

    def __new__(
        mcs,
        name: str,
        bases: tuple[Type, ...],
        namespace: dict[str, Any],
        /,
        table_name: str = "",
        **kwds: Any,
    ):
        if sys.version_info >= (3, 14):
            # python3.14 bugfix: do not set namespace annotations default to empty dict
            # produces a bug in python3.14 due to PEP 649 - Deferred Evaluation Of Annotations Using Descriptors
            if "__annotations__" not in namespace:
                annotate = namespace.get("__annotate_func__")

                if annotate is not None:
                    namespace["__annotations__"] = annotate(annotationlib.Format.VALUE)

        # TODO: figure out if better to use private attributes and how
        #  cls.__dict__.keys()
        # dict_keys(
        #     [
        #         "__private_attributes__",
        #         "__pydantic_fields__",
        #         "__pydantic_core_schema__",
        #     ]
        # )

        final_annotations = {}

        for base in bases:
            base_annotations = base.__dict__.get("__annotations__", {})
            final_annotations |= mcs._extend_annotations(base_annotations)

        annotations = namespace.get("__annotations__", {})
        final_annotations |= mcs._extend_annotations(annotations)

        namespace["__annotations__"] = final_annotations

        mcs._add_field_namespace_info(namespace, InternalAttr.table_name, table_name)
        mcs._add_field_namespace_info(namespace, InternalAttr.missing, [])
        mcs._add_field_namespace_info(namespace, InternalAttr.extra, {})
        mcs._add_field_namespace_info(namespace, InternalAttr.mismatch, {})

        logg.debug(namespace)
        cls = super().__new__(mcs, name, bases, namespace, **kwds)

        for field_name, field_info in getattr(cls, "__pydantic_fields__", {}).items():
            if field_name in InternalAttr.values():
                continue

            if not isinstance(field_info, ColumnFieldInfo):
                raise PydanticTableTypeError(
                    f"{cls.__name__}.{field_name} must be declared with {ColumnField.__name__}(...), "
                    f"not Field() or a bare default (got {type(field_info).__name__})"
                )
        return cls

    @classmethod
    def _add_field_namespace_info(
        mcs, namespace: dict, field_name: InternalAttr, parameter: Any
    ):
        nested_merge(namespace, mcs._get_field_namespace_info(field_name, parameter))

    @classmethod
    def _get_field_namespace_info(
        mcs, field_name: InternalAttr, parameter: Any
    ) -> dict:
        """
        Create information to add to namespace to create field.

        parameter: parameter to be added - defines annotation and default value.
        name: field name

        The default value is crucial to set fixed table model parameters once during
            child class definition (e.g. table name).
        """
        ret = {
            "__annotations__": {field_name.value: type(parameter)},
            field_name: Field(
                default=parameter, description=AttrDescription.from_attr(field_name)
            ),
        }
        return ret

    @classmethod
    def _extend_annotations(mcs, annotations: dict[str, Any]) -> dict[str, Any]:
        """
        Extend column field annotations to include PydanticTableUndefined.
        """
        ret = annotations.copy()

        for field_name, ann in ret.items():
            if field_name in InternalAttr.values():
                continue

            if field_name.startswith("_"):
                continue

            ret[field_name] = Union[ann, _PydanticTableUndefinedType]

        return ret