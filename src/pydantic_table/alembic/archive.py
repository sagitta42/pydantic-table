import json
import os
from pathlib import Path

# NOTE: Optional import needed for annotation eval
from typing import Any, Type, Optional

import inspect

from alembic import op

from pydantic_table.alembic.exceptions import ArchiveException
from pydantic_table.logger import logg
from pydantic_table.table_model.field import ColumnFieldInfo
from pydantic_table.table_model.model import TableModel

import sqlalchemy as sa
import pydantic_table.sqlalchemy as sap

SAVE_DATA = False


class Archive:
    def __init__(
        self, filepath: Path | None = None, archive_filename: str | None = None
    ) -> None:
        # FIXME: improve
        if filepath is None:
            self._revision_filepath = self._get_revision_filepath()
            versions = self._revision_filepath.parent
            path_to_archive = versions
        else:
            self._revision_filepath = None
            path_to_archive = filepath

        self._dir = path_to_archive / ".archive"

        if not self._dir.exists():
            os.makedirs(self._dir)

        if self._revision_filepath is None:
            if archive_filename is None:
                raise ArchiveException(
                    "If using manual path to archive, provide archive filename!"
                )
            revision_filename = archive_filename
        else:
            revision_filename = Path(self._revision_filepath).stem

        self._archive_file = self._dir / f"{revision_filename}.json"
        logg.debug(f"archive file: {self._archive_file}")

    @property
    def file_exists(self) -> bool:
        return self._archive_file.exists()

    def archive_sa_table_schema(self, sa_table: sa.Table):
        """
        Archive table schema.
        """
        # TODO: check if content exists, not if file exists
        if self.file_exists:
            logg.debug("-> already exists")
            return

        table_dict = {}
        for name, column in sa_table.c.items():
            table_dict[name] = self._build_column_info_dict(column)

        archive_dict = {sa_table.name: table_dict}
        self._save_archive_dict(archive_dict)

    def archive_table_model_schema(self, table_model: Type[TableModel]):
        """
        Archive table schema.
        """
        sa_table = sap.Table(table_model)
        self.archive_sa_table_schema(sa_table)

    def read_column_fields(self, table_name: str) -> dict[str, ColumnFieldInfo]:
        """
        Read table model from archive.

        Return map of column field infos for each column name (i.e. TableModel.column_fields() content)
        """
        column_fields = self._check_and_load_file_content(content=table_name)
        ret = {
            column_name: self._build_column_info(column_info)
            for column_name, column_info in column_fields.items()
        }
        return ret

    # TODO: multiple columns
    def archive_column_info(self, table: Type[TableModel], column_name: str):
        """
        Archive column information.

        Extract column field information from table (not table model, which does not have it anymore).
        Extract path to the migration file (assumes drop_column is called from a migration)
        Create archive directory if does not exist.
        Serialize field information to be saved in archive JSON.
        Get dict data from sa.Table to archive.
        """

        # TODO: check if content exists, not if file exists
        if self.file_exists:
            logg.debug("-> already exists")
            return

        engine = op.get_bind()

        tb = sap.Table(table, autoload_with=engine)
        sa_column = tb.c[column_name]
        archive_dict: dict[str, dict[str, Any]] = {
            column_name: {"info": self._build_column_info_dict(sa_column)}
        }

        if SAVE_DATA:
            result = engine.execute(tb.select())
            data_dict = [dict(row) for row in result.mappings()]
            archive_dict[column_name]["data"] = data_dict

        self._save_archive_dict(archive_dict)

    def read_column_info(
        self, column: str, table_name: str | None = None
    ) -> ColumnFieldInfo:
        """
        Get column schema from archive
        """
        if table_name is None:
            column_dict = self._check_and_load_file_content(content=column)
        else:
            table_dict = self._check_and_load_file_content(content=table_name)
            column_dict = table_dict[column]

        # FIXME: recall what this was for and why different from full table schema
        if table_name is None:
            if not "info" in column_dict:
                raise ArchiveException(
                    f"Field 'info' not found for column {column} in archive file {self._archive_file}!"
                )
            column_dict = column_dict["info"]

        ret = self._build_column_info(column_dict)
        return ret

    def _build_column_info_dict(self, column: sa.Column) -> dict[str, Any]:
        """
        Build column field info dict based on sqlalchemy column.
        """
        column_info = sap.ColumnFieldInfo(column)
        ret = column_info.as_dict()
        ret["annotation"] = column_info.get_str_annotation()
        return ret

    def _build_column_info(self, column_info: dict) -> ColumnFieldInfo:
        info_dict = column_info.copy()

        info_dict["annotation"] = eval(info_dict["annotation"])
        ret = ColumnFieldInfo(**info_dict)
        return ret

    def _save_archive_dict(self, dct: dict[str, Any]):
        logg.debug(f"archive dict: {dct}")

        with open(self._archive_file, "w") as f:
            json.dump(dct, f, indent=2)

    def _check_and_load_file_content(self, content: str) -> dict:
        if not self._archive_file.exists():
            raise ArchiveException(f"Archive file {self._archive_file} not found!")

        with open(self._archive_file) as f:
            file_dict = json.load(f)

        if not content in file_dict:
            raise ArchiveException(
                f"{content} does not exist in archive file {self._archive_file}!"
            )

        ret = file_dict[content]
        return ret

    def _get_revision_filepath(self) -> Path:
        frame = inspect.currentframe()
        assert frame is not None, "got null frame"
        archive_caller = frame.f_back
        assert archive_caller is not None, "no archive caller frame"
        opp_caller = archive_caller.f_back
        assert opp_caller is not None, "no opp caller frame"
        revision_caller = opp_caller.f_back
        assert revision_caller is not None, "no revision caller frame"

        ret = Path(revision_caller.f_code.co_filename)
        return ret
