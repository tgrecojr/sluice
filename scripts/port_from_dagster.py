"""One-off helper used to port modules and tests from grecohome-dagster. Not part of Sluice."""

import pathlib
import re
import sys

MODS = [
    (r"grecohome_core\.silver\.duck", "sluice.lake.duck"),
    (r"grecohome_core\.silver\.transform", "sluice.lake.transform"),
    (r"grecohome_core\.silver", "sluice.lake"),
    (r"grecohome_core\.checks\.table_freshness", "sluice.checks.table_freshness"),
    (r"grecohome_core\.checks\.alerting", "sluice.checks.alerting"),
    (r"grecohome_core\.checks", "sluice.checks"),
    (r"grecohome_core\.logging_config", "sluice.logging_config"),
    (r"grecohome_core\.config", "sluice.config"),
    (r"grecohome_core", "sluice"),
    (r"grecohome_silver\.config", "sluice.config"),
    (r"grecohome_gold\.config", "sluice.config"),
    (r"grecohome_silver\.dagster\.assets", "sluice.silver.sleep_tables"),
    (r"grecohome_silver\.dagster\.checks", "sluice.silver.sleep_checks"),
    (
        r"from grecohome_silver\.dagster import assets as",
        "from sluice.silver import sleep_tables as",
    ),
    (
        r"from grecohome_silver\.dagster import checks as",
        "from sluice.silver import sleep_checks as",
    ),
    (r"grecohome_silver\.dagster\.(\w+)_assets", r"sluice.silver.\1_tables"),
    (r"grecohome_silver\.dagster\.(\w+)_checks", r"sluice.silver.\1_checks"),
    (r"from grecohome_silver\.dagster import", "from sluice.silver import"),
    (r"grecohome_gold\.dagster\.assets", "sluice.gold.wellness_tables"),
    (r"grecohome_gold\.dagster\.checks", "sluice.gold.wellness_checks"),
    (
        r"from grecohome_gold\.dagster import assets as",
        "from sluice.gold import wellness_tables as",
    ),
    (
        r"from grecohome_gold\.dagster import checks as",
        "from sluice.gold import wellness_checks as",
    ),
    (r"grecohome_silver", "sluice.silver"),
    (r"grecohome_gold", "sluice.gold"),
]
NAMES = [
    (r"\bAssetCheckSeverity\b", "Severity"),
    (r"\bAssetCheckResult\b", "CheckResult"),
    (r"\bmaterialize\(", "build_tables("),
    (r"(\[[^\]\n]+\])\.value\b", r"\1"),
    (r"\b([A-Z_]+)_ASSETS\b", r"\1_TABLES"),
    (r"\bALL_ASSETS\b", "ALL_TABLES"),
]


def port(text: str) -> str:
    for old, new in MODS:
        text = re.sub(old, new, text)
    m = re.search(r"^from dagster import ([^\n(]+)$", text, flags=re.M)
    if m:
        used = {n.strip() for n in m.group(1).split(",")}
        lines = []
        chk = sorted(
            n
            for n in ("CheckResult", "Severity")
            if {"CheckResult": "AssetCheckResult", "Severity": "AssetCheckSeverity"}[n] in used
        )
        if chk:
            lines.append(f"from sluice.checks import {', '.join(chk)}")
        if "materialize" in used:
            lines.append("from sluice.runner import build_tables")
        rest = used - {"AssetCheckResult", "AssetCheckSeverity", "materialize"}
        if rest:
            lines.append(f"# PORT-TODO dagster: {', '.join(sorted(rest))}")
        text = text.replace(m.group(0), "\n".join(lines))
    for old, new in NAMES:
        text = re.sub(old, new, text)
    return text


if __name__ == "__main__":
    src, dst = map(pathlib.Path, sys.argv[1:3])
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(port(src.read_text()))
