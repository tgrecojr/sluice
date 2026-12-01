"""Every table and check Sluice builds: the one registry the runner works from.

Registration order is build order among tables that are ready, so it is deliberate:
silver families first, gold last.
"""

from sluice.gold.wellness_checks import ALL_CHECKS as GOLD_CHECKS
from sluice.gold.wellness_tables import ALL_TABLES as GOLD_TABLES
from sluice.runner.registry import Registry
from sluice.silver.body_checks import BODY_CHECKS
from sluice.silver.body_tables import BODY_TABLES
from sluice.silver.daily_checks import DAILY_CHECKS
from sluice.silver.daily_tables import DAILY_TABLES
from sluice.silver.fitness_checks import FITNESS_CHECKS
from sluice.silver.fitness_tables import FITNESS_TABLES
from sluice.silver.recovery_checks import RECOVERY_CHECKS
from sluice.silver.recovery_tables import RECOVERY_TABLES
from sluice.silver.sleep_checks import SLEEP_CHECKS
from sluice.silver.sleep_tables import SLEEP_TABLES
from sluice.silver.strain_checks import STRAIN_CHECKS
from sluice.silver.strain_tables import STRAIN_TABLES
from sluice.silver.whoop_workouts_checks import WHOOP_WORKOUTS_CHECKS
from sluice.silver.whoop_workouts_tables import WHOOP_WORKOUTS_TABLES
from sluice.silver.workout_checks import WORKOUT_CHECKS
from sluice.silver.workout_samples_checks import WORKOUT_SAMPLES_CHECKS
from sluice.silver.workout_samples_tables import WORKOUT_SAMPLES_TABLES
from sluice.silver.workout_sensors_checks import WORKOUT_SENSORS_CHECKS
from sluice.silver.workout_sensors_tables import WORKOUT_SENSORS_TABLES
from sluice.silver.workout_splits_checks import WORKOUT_SPLITS_CHECKS
from sluice.silver.workout_splits_tables import WORKOUT_SPLITS_TABLES
from sluice.silver.workout_tables import WORKOUT_TABLES

# @spec RUNNER-REG-009
REGISTRY = Registry(
    tables=(
        SLEEP_TABLES
        + WORKOUT_TABLES
        + WORKOUT_SPLITS_TABLES
        + WORKOUT_SAMPLES_TABLES
        + WORKOUT_SENSORS_TABLES
        + WHOOP_WORKOUTS_TABLES
        + RECOVERY_TABLES
        + STRAIN_TABLES
        + DAILY_TABLES
        + BODY_TABLES
        + FITNESS_TABLES
        + GOLD_TABLES
    ),
    checks=(
        SLEEP_CHECKS
        + WORKOUT_CHECKS
        + WORKOUT_SPLITS_CHECKS
        + WORKOUT_SAMPLES_CHECKS
        + WORKOUT_SENSORS_CHECKS
        + WHOOP_WORKOUTS_CHECKS
        + RECOVERY_CHECKS
        + STRAIN_CHECKS
        + DAILY_CHECKS
        + BODY_CHECKS
        + FITNESS_CHECKS
        + GOLD_CHECKS
    ),
)
