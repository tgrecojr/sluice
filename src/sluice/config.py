"""Sluice's settings: where the three layers of the lake are.

One settings object for the whole process, because one process builds both derived
layers. :func:`init_settings` builds it with a clear, actionable message when a required
variable is missing: a lake root that is silently wrong is the one misconfiguration that
could write in the wrong place, so nothing runs without all three.
"""

import sys

from dotenv import find_dotenv, load_dotenv
from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

# Load a local .env if one exists (searched upward from the cwd). Deployments inject the
# environment directly and have none. ``override=False`` means a variable that is already
# set (including by pytest-env) always wins.
# @spec CORE-RUNTIME-CONFIG-003
load_dotenv(find_dotenv(usecwd=True), override=False)


# @spec CORE-RUNTIME-CONFIG-001
class Settings(BaseSettings):
    """The lake roots, plus how to log."""

    # The raw layer, written by WearStream. Read only; the protected root of silver writes.
    bronze_root: str
    # Where silver tables are written; the protected root of gold writes.
    silver_root: str
    # Where gold marts are written.
    gold_root: str

    log_level: str = "INFO"
    environment: str = "development"

    model_config = SettingsConfigDict(case_sensitive=False, extra="ignore")


# @spec CORE-RUNTIME-CONFIG-002
def init_settings(settings_cls: type[BaseSettings]) -> BaseSettings:
    """Instantiate ``settings_cls``, exiting with a clear message if config is invalid.

    Raises:
        SystemExit: status 1, if a required variable is missing or a value is invalid.
    """
    try:
        return settings_cls()
    except ValidationError as e:
        missing_fields = []
        invalid_fields = []
        for error in e.errors():
            field_name = error["loc"][0] if error["loc"] else "unknown"
            if error["type"] == "missing":
                missing_fields.append(str(field_name).upper())
            else:
                invalid_fields.append({"field": str(field_name).upper(), "error": error["msg"]})

        lines = [
            "\n" + "=" * 70,
            "CONFIGURATION ERROR: Missing or invalid environment variables",
            "=" * 70,
        ]
        if missing_fields:
            lines.append("\nMissing required environment variables:")
            lines.extend(f"  - {f}" for f in missing_fields)
        if invalid_fields:
            lines.append("\nInvalid environment variables:")
            lines.extend(f"  - {i['field']}: {i['error']}" for i in invalid_fields)
        lines.extend(
            [
                "\nSet these in your .env file (local runs) or inject them in the",
                "deployment environment. See .env.example for the full list.",
                "=" * 70 + "\n",
            ]
        )
        print("\n".join(lines), file=sys.stderr)
        sys.exit(1)


settings: Settings = init_settings(Settings)  # type: ignore[assignment]
