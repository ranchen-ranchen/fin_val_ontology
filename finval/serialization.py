"""Convert pandas/numpy analysis objects into strict JSON-compatible values.

The agent-facing CLI commands and tool gateway must emit valid JSON: no
``NaN``/``Infinity`` tokens (which ``json.loads`` accepts only with
``parse_constant``) and no pandas/numpy scalar objects.  This module is the
single place where that conversion happens.
"""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd


def to_jsonable(value: Any) -> Any:
    """Recursively convert *value* into JSON primitives.

    - ``NaN`` / ``NaT`` / ``pd.NA`` / infinities become ``None``;
    - numpy scalars become Python scalars;
    - timestamps become ISO-8601 strings;
    - DataFrames become lists of records; Series become objects.
    """
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return None if not math.isfinite(value) else value
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, pd.DataFrame):
        return [to_jsonable(row) for row in value.to_dict(orient="records")]
    if isinstance(value, np.ndarray):
        return [to_jsonable(item) for item in value.tolist()]
    if isinstance(value, pd.Series):
        return {str(key): to_jsonable(item) for key, item in value.to_dict().items()}
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, np.generic):
        return to_jsonable(value.item())
    if hasattr(value, "item"):
        try:
            return to_jsonable(value.item())
        except (TypeError, ValueError):
            pass
    return str(value)
