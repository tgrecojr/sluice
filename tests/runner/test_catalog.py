"""The real registry: exactly the tables Sluice builds, in order, and it is valid."""

import pytest

from sluice.catalog import REGISTRY

pytestmark = pytest.mark.unit

EXPECTED = [
    ("silver_sleep_garmin", "silver", ()),
    ("silver_sleep_whoop", "silver", ()),
    ("silver_sleep", "silver", ("silver_sleep_garmin", "silver_sleep_whoop")),
    ("silver_workouts", "silver", ()),
    ("silver_workout_splits", "silver", ()),
    ("silver_workout_samples", "silver", ()),
    ("silver_workout_sensors", "silver", ()),
    ("silver_whoop_workouts", "silver", ()),
    ("silver_recovery", "silver", ()),
    ("silver_strain", "silver", ()),
    ("silver_daily", "silver", ()),
    ("silver_body", "silver", ()),
    ("silver_fitness", "silver", ()),
    (
        "gold_daily_wellness",
        "gold",
        (
            "silver_sleep",
            "silver_recovery",
            "silver_workouts",
            "silver_strain",
            "silver_daily",
            "silver_body",
            "silver_whoop_workouts",
        ),
    ),
]

# Every check Sluice runs, with the table it belongs to.
EXPECTED_CHECKS = {
    ("garmin_night_unique_nonnull", "silver_sleep_garmin"),
    ("garmin_coverage_vs_bronze", "silver_sleep_garmin"),
    ("silver_sleep_garmin_freshness", "silver_sleep_garmin"),
    ("whoop_id_unique_night_nonnull", "silver_sleep_whoop"),
    ("silver_sleep_whoop_freshness", "silver_sleep_whoop"),
    ("sleep_night_unique_nonnull", "silver_sleep"),
    ("sleep_value_ranges", "silver_sleep"),
    ("sleep_join_sanity", "silver_sleep"),
    ("sleep_coverage_split", "silver_sleep"),
    ("silver_sleep_freshness", "silver_sleep"),
    ("workouts_id_unique_nonnull", "silver_workouts"),
    ("workouts_value_ranges", "silver_workouts"),
    ("workouts_coverage_vs_bronze", "silver_workouts"),
    ("silver_workouts_freshness", "silver_workouts"),
    ("splits_lap_unique_nonnull", "silver_workout_splits"),
    ("splits_value_ranges", "silver_workout_splits"),
    ("splits_coverage_vs_bronze", "silver_workout_splits"),
    ("silver_workout_splits_freshness", "silver_workout_splits"),
    ("samples_unique_nonnull", "silver_workout_samples"),
    ("samples_value_ranges", "silver_workout_samples"),
    ("samples_coverage_vs_bronze", "silver_workout_samples"),
    ("silver_workout_samples_freshness", "silver_workout_samples"),
    ("sensors_unique_nonnull", "silver_workout_sensors"),
    ("sensors_coverage_vs_bronze", "silver_workout_sensors"),
    ("silver_workout_sensors_freshness", "silver_workout_sensors"),
    ("whoop_workout_unique_nonnull", "silver_whoop_workouts"),
    ("whoop_workout_value_ranges", "silver_whoop_workouts"),
    ("whoop_workout_coverage_vs_bronze", "silver_whoop_workouts"),
    ("silver_whoop_workouts_freshness", "silver_whoop_workouts"),
    ("recovery_cycle_unique_nonnull", "silver_recovery"),
    ("recovery_value_ranges", "silver_recovery"),
    ("recovery_coverage_vs_bronze", "silver_recovery"),
    ("silver_recovery_freshness", "silver_recovery"),
    ("strain_cycle_unique_nonnull", "silver_strain"),
    ("strain_value_ranges", "silver_strain"),
    ("strain_coverage_vs_bronze", "silver_strain"),
    ("silver_strain_freshness", "silver_strain"),
    ("daily_date_unique_nonnull", "silver_daily"),
    ("daily_value_ranges", "silver_daily"),
    ("daily_coverage_vs_bronze", "silver_daily"),
    ("silver_daily_freshness", "silver_daily"),
    ("body_sample_unique_nonnull", "silver_body"),
    ("body_value_ranges", "silver_body"),
    ("body_coverage_vs_bronze", "silver_body"),
    ("silver_body_freshness", "silver_body"),
    ("fitness_day_unique_nonnull", "silver_fitness"),
    ("fitness_value_ranges", "silver_fitness"),
    ("fitness_coverage", "silver_fitness"),
    ("silver_fitness_freshness", "silver_fitness"),
    ("wellness_day_unique_nonnull", "gold_daily_wellness"),
    ("wellness_value_ranges", "gold_daily_wellness"),
    ("wellness_coverage", "gold_daily_wellness"),
    ("gold_daily_wellness_freshness", "gold_daily_wellness"),
}


# @spec RUNNER-REG-009
def test_tables_layers_upstreams_and_order():
    assert [(t.name, t.layer, tuple(t.upstream)) for t in REGISTRY.tables] == EXPECTED


# @spec RUNNER-REG-007, RUNNER-REG-009
def test_the_real_registry_is_valid_and_every_table_has_freshness():
    REGISTRY.validate()
    names = {c.name for c in REGISTRY.checks}
    assert {f"{name}_freshness" for name, _, _ in EXPECTED} <= names


def test_the_check_inventory_is_exactly_the_expected_one():
    assert len(EXPECTED_CHECKS) == 53
    assert {(c.name, c.table) for c in REGISTRY.checks} == EXPECTED_CHECKS
    assert len(REGISTRY.checks) == 53  # and no duplicates
