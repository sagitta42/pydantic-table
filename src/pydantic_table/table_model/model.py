from typing import Any, Self, Type, TypeVar

from pydantic import BaseModel, TypeAdapter, model_validator

from pydantic_table.logger import logg
from pydantic_table.table_model.exceptions import PydanticTableColumnError
from pydantic_table.table_model.enums import InternalAttr, PydanticTableUndefined
from pydantic_table.table_model.field import ColumnFieldInfo
from pydantic_table.table_model.meta import TableMeta
from pydantic_table.utils import dict_as_str


class TableModel(BaseModel, metaclass=TableMeta):
    """
    Table model.

    Defines table columns, their type and description.
    Class itself is used to manipulate tables (create, drop).
    Class instance is used to manupulate rows (insert, delete).

    The field table_name is reserved for table name and must have a default at definition.
    It is used by the class (table) to determine name without an instance (row) present.
    """

    @property
    def table(self) -> Type[Self]:
        return self.__class__

    @property
    def extra_data(self) -> dict[str, Any]:
        ret = self.__dict__[InternalAttr.extra] | self.__dict__[InternalAttr.mismatch]
        return ret

    def column_dump(self, **kwargs) -> dict[str, Any]:
        """
        Data stored in model columns.

        Model dump of column present in row:
            - exclude internal attributes (non-columns)
            - exclude missing columns
            - exclude mismatched columns

        Columns can be further excluded via exclude={name: True} in **kwargs.
        Missing or mismatched columns cannot be re-included with exclude={name:False}.
        """
        exclude_args = {key: True for key in InternalAttr}
        exclude_args |= {
            col_name: True for col_name in self.missing_columns + self.mismatch_columns
        }

        if not "exclude" in kwargs:
            kwargs["exclude"] = {}

        kwargs["exclude"] |= exclude_args

        return self.model_dump(**kwargs)

    def data_dump(self, **kwargs) -> dict[str, Any]:
        """
        Actual data stored in row including extra and mismatched columns.
        """
        ret = self.column_dump(**kwargs) | self.extra_data
        return ret

    @property
    def missing_columns(self) -> list[str]:
        ret = self.__dict__[InternalAttr.missing]
        return ret

    @property
    def mismatch_columns(self) -> list[str]:
        ret = list(self.__dict__[InternalAttr.mismatch].keys())
        return ret

    def get(self, column: str) -> Any:
        """
        Get value of column.

        Looks among existing, extra, and mismatched columns to recover the value.
        """
        if column not in self.data_dump():
            raise PydanticTableColumnError(
                f"Column {column} does not exist in data of {self.table_info()}!"
                f" Schema columns: {dict_as_str(self.column_dump())}"
                f" Extra and mismatched columns: {dict_as_str(self.extra_data)}"
            )
        ret = self.data_dump()[column]
        return ret

    @classmethod
    def table_name(cls) -> str:
        """
        Table name.

        Is defined as (obligatory) default value of table name column.
        """
        ret = cls.model_fields[InternalAttr.table_name].default
        return ret

    @classmethod
    def table_info(cls) -> str:
        ret = f"'{cls.table_name()}' ({cls.__name__})"
        return ret

    # TODO: property like model_fields
    @classmethod
    def column_fields(cls) -> dict[str, ColumnFieldInfo]:
        """
        Model info that represent table columns.

        Hidden excluded columns are skipped.
        TODO: look if in internal fields, not if exclude True (?)
        """
        ret = {
            field_name: field_info
            for field_name, field_info in cls.model_fields.items()
            if not field_name in InternalAttr
        }

        return ret

    @classmethod
    def primary_keys(cls) -> list[str] | None:
        ret = [
            col_name
            for col_name, col_info in cls.column_fields().items()
            if col_info.primary_key
        ]
        return ret

    @model_validator(mode="before")
    def check_hidden(self) -> Self:
        # TODO: check that hidden fields have not been given in input; raise error that they are reserved
        # raise ValueError("Provide table_name in your TableModel class definition!")
        return self

    @model_validator(mode="before")
    def check_field_info(self) -> Self:
        # TODO: mode-before model validator that all fields have a description and annotation
        return self

    @model_validator(mode="before")
    def catch_missing(cls, data):
        """
        Catch missing columns and set dummy or default values.

        Check if a missing column was removed due to being a mismatched column.
        Register missing columns to be ignored in column dump.
        """
        if not isinstance(data, dict):
            return data
                
        ret = data.copy()
        ret[InternalAttr.missing] = []

        columns = cls.column_fields()

        for column_name, column_info in columns.items():
            if (
                column_name not in data
                and column_name not in data.get(InternalAttr.mismatch, {})
                and column_info.is_required()
            ):
                logg.debug(
                    f"- column '{column_name}' missing in given data and has no default"
                )

                ret[column_name] = PydanticTableUndefined
                ret[InternalAttr.missing].append(column_name)

        logg.debug(f"--> Catch missing columns: {ret}")
        return ret

    @model_validator(mode="before")
    def catch_extra(cls, data):
        """
        Catch extra columns and store their values.

        Register extra column values to be used at insert when needed.
        """
        if not isinstance(data, dict):
            return data

        ret = data.copy()
        ret[InternalAttr.extra] = {}

        columns = cls.column_fields()

        for column_name in data:
            if column_name in InternalAttr:
                continue

            if not column_name in columns:
                logg.debug(f"- extra column '{column_name}' not in table")
                ret[InternalAttr.extra][column_name] = ret.pop(column_name)

        logg.debug(f"--> Catch extra columns: {ret}")
        return ret

    @model_validator(mode="before")
    def catch_mismatch(cls, data):
        """
        Catch mismatching columns and store their values.

        Register columns mismatching their type to be used at insert when needed.
        Effectively delays validation of mismatching fields.
        """
        if not isinstance(data, dict):
            return data
        
        ret = data.copy()
        ret[InternalAttr.mismatch] = {}

        columns = cls.column_fields()
        for column_name, column_info in columns.items():
            if column_name in data:
                try:
                    TypeAdapter(column_info.annotation).validate_python(
                        data[column_name]
                    )
                except:
                    ret[InternalAttr.mismatch][column_name] = ret.pop(column_name)
                    ret[column_name] = PydanticTableUndefined

        logg.debug(f"--> Catch mismatch columns: {ret}")
        return ret


T_TableModel = TypeVar("T_TableModel", bound=TableModel)
