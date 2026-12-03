from tqdm.auto import tqdm
from typing import Any, Iterable
import uuid

from sqlalchemy import Connection


def list_as_str(lst: Iterable) -> str:
    """
    Transform list into a list of command line arguments.

    Example:
    >>> list_as_args(["install", "--no-root"])
    "install --no-root"
    """
    return " ".join(str(element) for element in lst)


def dict_as_str(dct: dict) -> str:
    return " ".join(f"{key}={value}" for key, value in dct.items())


def handle_data_uuid(data: dict[str, Any], engine: Connection) -> dict[str, Any]:
    ret = {}

    for col, val in data.items():
        ret[col] = (
            str(val)
            if isinstance(val, uuid.UUID) and engine.dialect.name == "sqlite"
            else val
        )

    return ret



class ProgressBar:
    def __init__(
        self,
        total: int,
        desc: str = "Processing",
        color: str = "green",
        unit: str = "item",
    ) -> None:
        self._bar = tqdm(total=total, desc=desc, colour=color, unit=unit)

        self._total = total
        self._counter = 0

    def update(self):
        self._bar.set_postfix_str(f"{self._counter} / {self._total}")
        self._bar.update(1)

    def close(self):
        self._bar.close()