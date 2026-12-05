"""Reading a model name from the environment."""

from __future__ import annotations

import os


def model_setting(env_var: str, default: str) -> str:
    """The model *env_var* names, or *default* when it is unset or blank, as an empty line in .env leaves it."""
    return os.environ.get(env_var, "").strip() or default
