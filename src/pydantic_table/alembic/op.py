"""
op adaptors
"""

from alembic import op
import sqlalchemy as sa
from typing import Any, Iterable, Type

from pydantic_table.alembic.archive import Archive
from pydantic_table.alembic.exceptions import (
    ArchiveException,
    PydanticTableAlembicException,
)
from pydantic_table.logger import logg
import pydantic_table.sqlalchemy as sap

from pydantic_table.table_model.model import T_TableModel, TableModel
from pydantic_table.utils import ProgressBar, dict_as_str, handle_data_uuid


def create_table(
    table: Type[TableModel],
    foreign_keys: dict[str, str] = {},
):
    """
    Create table based on given TableModel.

    Args:
        primary_keys (list[str]): list of primary key column names
        foreign_keys (dict[str, str]): dictionary mapping {"column_name": "foreign_table.column"}

    Invoke alembic create table based on provided TableModel schema.
    Column names must correspond to TableModel field names.
    Archive table schema after creation to be used at create calls after downgrades.
    """
    archive = Archive()
    if archive.file_exists:
        try:
            # TODO: table rename
            column_fields = archive.read_column_fields(table.table_name())
        except ArchiveException:
            raise PydanticTableAlembicException(
                f"Table {table.table_info()} schema has changed relative to this revision but archive file not found! Cannot create table."
            )
    else:
        column_fields = table.column_fields()

    sa_columns = [
        sap.Column(name, column_info, foreign_key=foreign_keys.get(name, None))
        for name, column_info in column_fields.items()
    ]

    sa_table = op.create_table(table.table_name(), *sa_columns)
    logg.debug(sa_table)
    archive.archive_sa_table_schema(sa_table)


def drop_table(table: Type[TableModel]):
    """
    Drop table corresponding to given TableModel.

    Invoke alembic drop table based on provided TableModel schema.
    Archive table schema to be used at next table create.
    """
    sa_table = sap.Table(table, autoload_with=op.get_bind())
    Archive().archive_sa_table_schema(sa_table)
    op.drop_table(table.table_name())


def update_where(table: Type[TableModel], values: dict[str, Any], **kwargs):
    """
    Update table with given values {column: value}.

    kwargs in format column=value for the where condition
    """
    tb = sap.Table(table, autoload_with=op.get_bind())
    condition = _get_condition(tb, **kwargs)
    logg.debug(f"Values: {dict_as_str(values)}")
    op.execute(tb.update().where(condition).values(values))


def add_column(
    table: Type[TableModel],
    name: str,
    column_type: type | None = None,
    data: list[TableModel] | TableModel | list[dict] | dict = [],
    foreign_key: str | None = None,
):
    """
    Add column to table.

    Given name must be present in table column fields or in archive.
    Otherwise column type must be provided separately.
    Fill column with given data if any; otherwise initialize to column default (must be present).

    In case column is not nullable, no default, and data is given:
        - create column first as nullable to prevent crash
        - add given column data (use primary keys or other columns in data for condition)
        - set column back to nullable
    """

    if column_type is not None and name in table.column_fields():
        schema_type = table.column_fields()[name].get_type()
        logg.warning(
            f"Column {name} present in schema of {table.table_info()} with type {schema_type} but column type was given as {column_type}; overwriting schema type"
        )

    if name not in table.column_fields() and column_type is None:
        raise PydanticTableAlembicException(
            f"Column {name} not present in schema of {table.table_info()}! Provide column_type explicitly to add column"
        )

    archive = Archive()
    if archive.file_exists:
        try:
            column_info = archive.read_column_info(name, table_name=table.table_name())
        except ArchiveException:
            raise PydanticTableAlembicException(
                f"Column {name} not present in table {table.table_info()} or in archive! Cannot add."
            )
    else:
        column_info = table.column_fields()[name]

    conn = op.get_bind()
    sa_column = sap.Column(
        name,
        column_info,
        foreign_key=foreign_key,
        dialect=conn.dialect.name,
        column_type=column_type,
    )

    logg.debug(
        f"Adding column - column info: {column_info} - extra column type {column_type}"
    )
    logg.debug(
        f"default={column_info.default} default factory={column_info.default_factory} required={column_info.is_required()}"
    )

    data_list = data if isinstance(data, list) else [data]
    # is required = neither default nor default factory are defined
    if not column_info.nullable and column_info.is_required():
        if len(data_list) == 0:
            raise PydanticTableAlembicException(
                f"Column {name} in {table.table_info()} is not nullable and no default was given. You provided no data."
                f"Either provide data to add, or a default; or make column nullable"
            )

        logg.info(
            f"Adding new non-nullable column {name}: add as nullable -> add data -> set as non-nullable",
            header=True,
        )

        logg.info("...setting column to nullable=true temporarily")
        sa_column.nullable = True
        # op.alter_column(table.table_name(), name, nullable=False) - error

    logg.info("...adding column")
    with op.batch_alter_table(table.table_name()) as batch_op:
        batch_op.add_column(sa_column)

    if len(data_list) > 0:
        logg.info("...adding data")
        data0 = data_list[0]
        if isinstance(data0, TableModel):
            condition_cols = data0.primary_keys() or data0.column_fields().keys()
        else:
            condition_cols = list(data0.keys())
            condition_cols.remove(name)

        logg.debug(f"Condition columns: {condition_cols}")

        # TODO: optimize performance
        logg.info("......collecting update parameters")
        progress_bar = ProgressBar(total=len(data_list), unit="entry")
        update_info = []
        for row in data_list:
            logg.debug(f"Data row - {row}")
            row_data = row.data_dump() if isinstance(row, TableModel) else row
            row_data = handle_data_uuid(row_data, conn)
            logg.debug(f"Data dump - {row_data}")
            condition_data = {col: row_data[col] for col in condition_cols}
            update_info.append({name: row_data[name]} | condition_data)
            progress_bar.update()
        progress_bar.close()

        sa_table = sap.Table(table, autoload_with=conn)
        update_statement = (
            sa_table.update()
            .where(
                *[sa_table.c[col] == sa.bindparam(f"b_{col}") for col in condition_cols]
            )
            .values({name: sa.bindparam("b_value")})
        )
        update_params = []
        for update_data in update_info:
            update_item = {f"b_{col}": update_data[col] for col in condition_cols}
            update_item["b_value"] = update_data[name]
            update_params.append(update_item)

        conn.execute(update_statement, update_params)

    if not column_info.nullable and column_info.is_required():
        logg.info("...changing column back to nullable=false")
        with op.batch_alter_table(table.table_name()) as batch_op:
            batch_op.alter_column(name, nullable=False, existing_type=sa_column.type)


def drop_column(table: Type[TableModel], name: str, archive: bool = True):
    """
    Drop column.

    Drop column from the table.
    By default, archive column if not present in TableModel anymore
        (schema update removes column)
    Provide archive=False to not archive (e.g. temporary column)
    """
    if archive and name not in table.column_fields():
        Archive().archive_column_info(table, name)

    op.drop_column(table.table_name(), name)


def insert(
    rows: T_TableModel | list[T_TableModel] | dict | list[dict],
    table_model: Type[TableModel] | None = None,
):
    """
    Insert given row(s) to the table corresponding to its schema.

    Read table based on table model.
    Invoke alembic execute() of table insert() with model dump.
    Convert UUID type data into string if SQLite driver is used.

    Account for backwards compatibility with added columns or dropped columns.

    Check existing columns in input that were not given (missing columns):
        - if not present in table, ignore (past/future schema change dropped/added this column)
        - if present in table, raise error (must be given but was not)

    Ignore columns that are not present in table.

    Check hidden extra columns in input (extra columns):
        - if present in table, include (past/future schema change added/dropped this column)
        - if not present in table, raise error (non-existing columns were given)
    """
    engine = op.get_bind()

    row_list = rows if isinstance(rows, list) else [rows]
    row0 = row_list[0]
    rows_are_model = isinstance(row0, TableModel)
    if rows_are_model:
        if table_model is not None and type(row0) is not table_model:
            raise PydanticTableAlembicException(
                f"Rows of model {row0.__class__.table_info()} were given but table model {table_model.table_info()} was provided! Cannot insert due to inconsistency."
            )
        schema_model = row0.__class__
    else:
        if table_model is None:
            raise PydanticTableAlembicException(
                f"Provide table model info if using dict row(s) to insert!"
            )
        schema_model = table_model

    table = sap.Table(schema_model, autoload_with=engine)

    if rows_are_model:
        data_to_insert = []

        for row in row_list:
            for col_name in row.missing_columns:
                if col_name in table.c:
                    raise PydanticTableAlembicException(
                        f"Row given for table {row.table_name()} is missing column {col_name}!"
                    )

            data = row.data_dump()
            data = handle_data_uuid(data, engine)

            logg.debug(f"Inserting data - column dump: {data}")
            data = {col: val for col, val in data.items() if col in table.c}
            logg.debug(f"Inserting data - only columns in table: {data}")

            for col_name, col_value in row.extra_data.items():
                if col_name not in table.c:
                    raise PydanticTableAlembicException(
                        f"Row given for table {row.table_info()} has extra column {col_name}!"
                    )
                data[col_name] = col_value

            data_to_insert.append(data)
    else:
        data_to_insert = [handle_data_uuid(data, engine) for data in row_list]

    op.execute(table.insert().values(data_to_insert))


def delete_where(table: Type[TableModel], **kwargs):
    """
    Delete rows from table where columns have given values.

    kwargs in format column=value for the where condition.
    """
    tb = sap.Table(table, autoload_with=op.get_bind())
    condition = _get_condition(tb, **kwargs)
    op.execute(tb.delete().where(condition))


def deep_delete(rows: T_TableModel | list[T_TableModel]):
    """
    Delete given row(s) from the table corresponding to its schema.

    Read table based on table name.
    Invoke alembic execute() with table delete() matching all fields in where().

    Note that this operation takes a lot of time, but is the most secure as it deletes exactly the row.
    """
    row_list = rows if isinstance(rows, list) else [rows]
    table = row_list[0].table

    for row in row_list:
        delete_where(table, **row.data_dump())


def _get_condition(tb: sa.Table, **kwargs) -> sa.ColumnElement[bool]:
    """
    Get condition based on kwargs.

    Kwargs format: key=value or key=list[values]
    And condition on all kwargs.
    """
    logg.debug(f"Condition: {dict_as_str(kwargs)}")
    condition = sa.and_(
        *[
            (
                tb.c[column].in_(value)
                if isinstance(value, Iterable) and not isinstance(value, str)
                else tb.c[column] == value
            )
            for column, value in kwargs.items()
        ]
    )
    return condition
