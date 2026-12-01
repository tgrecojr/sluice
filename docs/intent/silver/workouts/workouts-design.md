---
parent: silver
prefix: SILVER-WORKOUTS
---

# Silver workouts

## Context

Five tables describe exercise, from two devices:

- **`silver_workouts`**: one row per Garmin activity (from `garmin/activities`);
- **`silver_workout_splits`**: one row per lap of a Garmin activity (from
  `garmin/activity_splits`), the per-lap detail `silver_workouts` doesn't carry;
- **`silver_workout_samples`**: one row per sample of a Garmin activity's recorded time series
  (from `garmin/activity_details`), the detail inside a lap;
- **`silver_workout_sensors`**: one row per sensor a Garmin activity was recorded with (from
  `garmin/activity_summary`);
- **`silver_whoop_workouts`**: one row per Whoop workout (from `whoop/workout`).

**Garmin and Whoop are kept apart, and neither is authoritative**, as with sleep. They log
different things (the Whoop also records strength work, yard work and walking), they overlap on
runs and rides, and they share no key. So there's no merged workout table and no cross-device
matching in silver; gold compares or picks a device per question.

Facts as the devices report them, at the activity, lap and sample grain. Weekly or monthly
training load, baselines and trends are analysis, which belongs in gold or in the dashboard
that asks, joining these tables to sleep and recovery by local date (`activity_date`,
`workout_date`); a day can hold several workouts, so neither date is unique. Activities are
intermittent, with no daily cadence, so gaps between days are normal and coverage is a WARN.

**Running form** is carried at all three Garmin grains, because the questions it serves are how
form changes over weeks (per activity), across a run (per lap) and inside a short run of one or
two laps (per sample). Garmin reports it in two tiers:

- **From the watch, on every run, walk and hike:** cadence (steps per minute, both feet) and
  stride length. Activities without steps (strength, yoga) report a cadence of 0.
- **Only with a running-dynamics chest strap:** ground contact time, ground contact balance,
  vertical oscillation and vertical ratio. Step speed loss (the speed shed during each ground
  contact, and that loss as a share of running speed) needs a strap that measures it as well.

Ground contact balance is the **left** foot's share of ground contact time, in percent; Garmin
sends only the left side, and the right is 100 minus it. A form column is null wherever Garmin
sent no value, so most are null on most activities. `silver_workout_sensors` says which strap,
if any, recorded an activity, so a change of strap is visible beside the numbers it may shift.

Since the Whoop arrived (2025-12-18) it carries most of the activity story; Garmin activities
come and go with the user's running and cycling.

## Tables

| Table | Grain | Reads | Writes |
|---|---|---|---|
| `silver_workouts` | One row per `activity_id` | `garmin/activities` (bronze dependency `garmin_bronze_activities`) | `{SILVER_ROOT}/workouts/silver_workouts.parquet` |
| `silver_workout_splits` | One row per (`activity_id`, `lap_index`) | `garmin/activity_splits` (bronze dependency `garmin_bronze_activity_splits`) | `{SILVER_ROOT}/workout_splits/silver_workout_splits.parquet` |
| `silver_workout_samples` | One row per (`activity_id`, `sample_index`) | `garmin/activity_details` (bronze dependency `garmin_bronze_activity_details`) | `{SILVER_ROOT}/workout_samples/silver_workout_samples.parquet` |
| `silver_workout_sensors` | One row per (`activity_id`, `serial_number`) | `garmin/activity_summary` (bronze dependency `garmin_bronze_activity_summary`) | `{SILVER_ROOT}/workout_sensors/silver_workout_sensors.parquet` |
| `silver_whoop_workouts` | One row per `workout_id` | `whoop/workout` (bronze dependency `whoop_bronze_workout`) | `{SILVER_ROOT}/whoop_workouts/silver_whoop_workouts.parquet` |

Each run records `rows`, `bronze_files` and `path` as metadata.

## Shared rules

- **Arrays.** Each table reads one JSON array per payload (the activities payload itself,
  `lapDTOs`, `activityDetailMetrics`, `metadataDTO.sensors`, `records`). A payload where that
  array is absent contributes no rows. One where it is
  present but isn't an array **fails the rebuild**: bronze holds only successful responses, so
  that means a source format change, and skipping it would rebuild an empty table that every
  check passes. Failing keeps the last good table for the freshness check to catch.
- **Garmin re-captures, so every Garmin table keeps the latest capture** (the 13-digit fetch time
  in the bronze filename): per activity for `silver_workouts`, and per activity's laps, samples
  or sensors for the other three, each of which takes everything it holds for an activity from
  one capture. Captures that tie on fetch time are picked arbitrarily.
- **Whoop rescores, so `silver_whoop_workouts` keeps the latest `updated_at`** for each workout
  (equal values pick arbitrarily). `updated_at` is compared as text, which orders correctly while
  Whoop emits one ISO-8601 UTC format.
- **Unkeyable records.** A record whose key field is missing or JSON null is dropped. A Garmin
  `activityId`, `lapIndex` or `serialNumber` that is present but not numeric is kept with a null
  key; such rows
  collapse into one null-key row that fails the table's uniqueness check at ERROR, so a format
  change pages. A record missing the field its date comes from (`startTimeLocal`, `start`) is kept
  with a null date, which fails the same check.
- **Deleted activities stay.** Deduplication runs across every capture in bronze, so an activity
  or workout deleted at the source remains in silver: a later capture that lacks it removes
  nothing. Bronze, the source of truth, still holds it.
- **Null-safe fields.** A missing metric is `NULL` and the row is kept: distance on a non-distance
  sport, calories or elevation on a lap that lacks them, heart rate on a workout that didn't
  record it, running form on an activity recorded without a strap, `end` on a workout still open.
- **Zeros are kept.** A value the source sends as 0 stays 0 (heart rate on an activity that
  recorded none, cadence on one without steps): silver is faithful to the source, and a reader
  treats 0 as missing where that matters.
- **Integer columns** (heart rates, `lap_index`, `fit_product_number`, `sport_id`) are cast from
  the payload's number, so a fractional value is rounded.
- **Timestamps** are naive `TIMESTAMP`s. Garmin's `startTimeLocal` holds local time; every
  `*_gmt` column and Whoop's `start_ts` and `end_ts` hold UTC.
- **No links are enforced.** Silver doesn't check that every lap's, sample's or sensor's activity
  is in `silver_workouts`.

## `silver_workouts` (Garmin activities)

Each `garmin/activities` payload is a top-level JSON **array** of activity objects, empty (`[]`)
on days with none. Overlapping capture windows repeat an activity across files.

- **Key:** `activityId`, dedup to the latest capture. An activity whose `activityId` is missing
  or JSON null is dropped.
- **`activity_date`** is the date of `startTimeLocal` (its first 10 characters). Garmin already
  gives local time, so no offset logic is needed.
- **Heart rate of 0** means the activity recorded no heart rate. Garmin usually sends `0` (and
  sometimes omits the field, giving null), so the range check allows 0.
- **HR zones** (`hr_z1_sec`…`hr_z5_sec`) are present on a subset of activities.

| Column | Type | Source |
|---|---|---|
| `activity_id` | BIGINT | `activityId`: the key |
| `activity_name` | VARCHAR | `activityName` |
| `activity_type` | VARCHAR | `activityType.typeKey` (running, cycling, yoga …) |
| `activity_date` | DATE | Date of `startTimeLocal` |
| `start_time_local`, `start_time_gmt` | TIMESTAMP | `startTimeLocal` (local), `startTimeGMT` (UTC) |
| `duration_sec`, `moving_duration_sec`, `elapsed_duration_sec` | DOUBLE | `duration`, `movingDuration`, `elapsedDuration` (seconds) |
| `distance_m` | DOUBLE | `distance` (metres) |
| `calories` | DOUBLE | `calories` |
| `avg_hr`, `max_hr` | INT | `averageHR`, `maxHR` (0 when not recorded) |
| `hr_z1_sec` … `hr_z5_sec` | DOUBLE | `hrTimeInZone_1` … `hrTimeInZone_5` (seconds) |
| `device_id` | BIGINT | `deviceId`: the watch |
| `avg_cadence_spm`, `max_cadence_spm` | DOUBLE | `averageRunningCadenceInStepsPerMinute`, `maxRunningCadenceInStepsPerMinute` |
| `avg_stride_length_cm` | DOUBLE | `avgStrideLength` |
| `avg_ground_contact_time_ms` | DOUBLE | `avgGroundContactTime` |
| `avg_ground_contact_balance_left_pct` | DOUBLE | `avgGroundContactBalance` |
| `avg_vertical_oscillation_cm` | DOUBLE | `avgVerticalOscillation` |
| `avg_vertical_ratio_pct` | DOUBLE | `avgVerticalRatio` |
| `avg_step_speed_loss_cmps` | DOUBLE | `avgStepSpeedLoss` (centimetres per second) |
| `avg_step_speed_loss_pct` | DOUBLE | `avgStepSpeedLossPercent` |

**Step speed loss is in centimetres per second here and metres per second per lap and per
sample**, as Garmin reports each (one run reads 30.73 per activity and about 0.31 per lap). The
unit is in the column name so the two are never compared by accident.

## `silver_workout_splits` (Garmin laps)

Each `garmin/activity_splits` payload is one activity: `{activityId, lapDTOs: [...], …}`.
`activityId` is in the payload, so it joins `silver_workouts.activity_id` directly.

- **Key:** (`activity_id`, `lap_index`) from the payload's `activityId` and each lap's
  `lapIndex`. A lap whose `activityId` or `lapIndex` is missing is dropped. `lapIndex` starts at
  1, and the range check fails a lap below 1.
- **An activity's laps all come from its latest capture.** The newest payload for an activity
  that has a `lapDTOs` array supplies every one of its laps. A capture whose `lapDTOs` is missing
  or null is ignored, so it can never wipe an activity's laps; one whose `lapDTOs` is empty (`[]`)
  does count, and leaves the activity with no laps, so an activity re-lapped to fewer laps loses the old ones, and
  laps from different captures never mix. Two laps with the same `lapIndex` in one payload keep
  one of them arbitrarily.
- **HR zones aren't here**; they're per activity in `silver_workouts`.
- **Units:** metres, metres per second, seconds, bpm, steps per minute, centimetres,
  milliseconds and percent, as Garmin reports them.

| Column | Type | Source |
|---|---|---|
| `activity_id` | BIGINT | Payload `activityId` |
| `lap_index` | INT | `lapIndex` |
| `lap_start_gmt` | TIMESTAMP | `startTimeGMT` (UTC) |
| `duration_sec`, `moving_duration_sec` | DOUBLE | `duration`, `movingDuration` |
| `distance_m` | DOUBLE | `distance` |
| `avg_speed_mps`, `max_speed_mps` | DOUBLE | `averageSpeed`, `maxSpeed` |
| `avg_hr`, `max_hr` | INT | `averageHR`, `maxHR` |
| `calories` | DOUBLE | `calories` |
| `elevation_gain_m`, `elevation_loss_m` | DOUBLE | `elevationGain`, `elevationLoss` |
| `avg_cadence_spm`, `max_cadence_spm` | DOUBLE | `averageRunCadence`, `maxRunCadence` |
| `stride_length_cm` | DOUBLE | `strideLength` |
| `ground_contact_time_ms` | DOUBLE | `groundContactTime` |
| `ground_contact_balance_left_pct` | DOUBLE | `groundContactBalanceLeft` |
| `vertical_oscillation_cm` | DOUBLE | `verticalOscillation` |
| `vertical_ratio_pct` | DOUBLE | `verticalRatio` |
| `step_speed_loss_mps` | DOUBLE | `stepSpeedLoss` (metres per second) |
| `step_speed_loss_pct` | DOUBLE | `stepSpeedLossPercent` |

## `silver_workout_samples` (Garmin time series)

Each `garmin/activity_details` payload is one activity:
`{activityId, metricDescriptors: [...], activityDetailMetrics: [...], …}`. Each element of
`activityDetailMetrics` is one sample, `{"metrics": [v0, v1, …]}`, and each element of
`metricDescriptors` names one position in it: `{metricsIndex, key, unit}`. Which keys a payload
has, and at which index, differs from payload to payload. A sample is one recording interval of
the watch (every second on one watch, about every three on another), and Garmin caps a long
activity near 2,000 samples. About 735,000 rows over 845 activities when profiled; the rebuild
takes seconds.

- **Key:** (`activity_id`, `sample_index`). `sample_index` is the sample's position in
  `activityDetailMetrics`, counting from 1.
- **An activity's samples all come from one capture:** its latest that has an
  `activityDetailMetrics` array. A capture where it is missing or null is ignored (Garmin sends
  null when it has no details for the activity); one where it is empty leaves the activity with
  no samples. Samples from different captures never mix, and when two such captures tie on fetch
  time one of them supplies every sample.
- **Values are found by descriptor key, never by a fixed position.** Each column takes the
  element of the sample's `metrics` at the `metricsIndex` of the payload's descriptor whose `key`
  is the column's. The column is null when the payload has no such descriptor, when the
  descriptor's `metricsIndex` isn't a number, when the sample's `metrics` has no element there or
  isn't an array, or when the element isn't a number. Two descriptors with the same key in one
  payload use one of them arbitrarily.
- **`metricDescriptors`** that is missing or null makes every value column of that payload's
  samples null; present but not an array beside a sample array, it fails the rebuild as a
  non-array sample array does.
- **Every activity is projected**, not only runs: a ride carries power and crank cadence, a
  strength session time and heart rate, each with the running-form columns null.
- **Unkeyable payloads:** one whose `activityId` is missing or JSON null contributes no rows.

| Column | Type | Descriptor key |
|---|---|---|
| `activity_id` | BIGINT | Payload `activityId` |
| `sample_index` | INT | Position in `activityDetailMetrics`, from 1 |
| `sample_ts_gmt` | TIMESTAMP | `directTimestamp` (milliseconds since the Unix epoch, UTC) |
| `elapsed_sec`, `duration_sec`, `moving_sec` | DOUBLE | `sumElapsedDuration`, `sumDuration`, `sumMovingDuration` (seconds since the start) |
| `distance_m` | DOUBLE | `sumDistance` (metres since the start) |
| `speed_mps` | DOUBLE | `directSpeed` |
| `heart_rate` | INT | `directHeartRate` |
| `cadence_spm` | DOUBLE | `directDoubleCadence` (both feet, as the activity and lap cadences are) |
| `stride_length_cm` | DOUBLE | `directStrideLength` |
| `ground_contact_time_ms` | DOUBLE | `directGroundContactTime` |
| `ground_contact_balance_left_pct` | DOUBLE | `directGroundContactBalanceLeft` |
| `vertical_oscillation_cm` | DOUBLE | `directVerticalOscillation` |
| `vertical_ratio_pct` | DOUBLE | `directVerticalRatio` |
| `step_speed_loss_mps` | DOUBLE | `directStepSpeedLoss` (metres per second) |
| `step_speed_loss_pct` | DOUBLE | `directStepSpeedLossPercent` |
| `power_w` | DOUBLE | `directPower` (watts; rides with a power meter) |
| `bike_cadence_rpm` | DOUBLE | `directBikeCadence` (crank revolutions per minute) |
| `elevation_m` | DOUBLE | `directElevation` |
| `respiration_rate` | DOUBLE | `directRespirationRate` (breaths per minute) |
| `performance_condition` | DOUBLE | `directPerformanceCondition` (Garmin's score, which can be negative) |

Samples are instantaneous, so they range far wider than a lap or activity average (single
samples have reported a ground contact time of 898 ms against lap averages near 250), and step
speed loss is absent from samples where the runner isn't moving.

## `silver_workout_sensors` (Garmin paired sensors)

Each `garmin/activity_summary` payload is one activity:
`{activityId, metadataDTO: {sensors: [...], …}, …}`. Each element of `sensors` is one role of
one device: `{serialNumber, sku, fitProductNumber, manufacturer, sourceType, softwareVersion, …}`.
A strap paired over ANT+ appears once per role (heart rate, stride, running dynamics) with the
same `serialNumber`; one paired over Bluetooth appears once. Bike sensors (power meters, speed
and cadence sensors) appear here too, without a `sku`. The watch itself is not a sensor: it is
`silver_workouts.device_id`.

- **Key:** (`activity_id`, `serial_number`). A device's several role entries collapse to one row;
  each other column takes its first non-null value among them (they agree in every payload
  profiled).
- **An activity's sensors all come from one capture:** its latest that has a
  `metadataDTO.sensors` array. A capture where it is missing or null is ignored; one where it is
  empty leaves the activity with no sensors. When two such captures tie on fetch time one of them
  supplies every sensor.
- **An activity recorded with no sensors has no rows.** About a third of running activities.
- **Entries without a serial number are dropped.** Garmin sends no `serialNumber`, `sku` or
  `manufacturer` for a bike speed, cadence or power sensor paired over Bluetooth (14 entries on
  10 rides when profiled, none on a run), so nothing identifies the device. An entry whose payload `activityId` is missing or JSON null is dropped too.

| Column | Type | Source |
|---|---|---|
| `activity_id` | BIGINT | Payload `activityId` |
| `serial_number` | BIGINT | `serialNumber` |
| `sku` | VARCHAR | `sku`: the Garmin part number (for example `006-B4130-00`); null on other makers' sensors |
| `fit_product_number` | INT | `fitProductNumber` |
| `manufacturer` | VARCHAR | `manufacturer` |
| `source_type` | VARCHAR | `sourceType` (`ANTPLUS`, `BLUETOOTH_LOW_ENERGY`) |
| `software_version` | DOUBLE | `softwareVersion` |

## `silver_whoop_workouts`

`whoop/workout` uses Whoop's `{"records": [...]}` envelope; each record has a UUID `id`,
`start` and `end` (UTC), `timezone_offset`, `updated_at`, `sport_name`, `sport_id`,
`score_state` and a nested `score`.

- **Key:** `id` (a UUID, kept as text), dedup to the latest `updated_at`. A record without an `id`
  is dropped.
- **`workout_date`** is the local date of `start`: `start` shifted by the record's own
  `timezone_offset` (`±HH:MM`, the minutes taking the hours' sign), falling back to the UTC date of
  `start` when the offset is missing or unparseable.
- **Metrics are whatever `score` holds.** Some workouts Whoop reports as `SCORED` still carry no
  `score` (about 20 of 266 when profiled), so their metrics are null; `score_state` alone doesn't
  mark them.
- **Units** stay as Whoop reports them: `kilojoules` (gold converts to kcal), metres, and the
  unitless 0–21 strain scale.

| Column | Type | Source |
|---|---|---|
| `workout_id` | VARCHAR | `id`: the key |
| `workout_date` | DATE | Local date of `start` |
| `sport_name` | VARCHAR | `sport_name` |
| `sport_id` | INT | `sport_id` |
| `start_ts`, `end_ts` | TIMESTAMP | `start`, `end` (UTC) |
| `strain` | DOUBLE | `score.strain` (0–21) |
| `avg_heart_rate`, `max_heart_rate` | INT | `score.average_heart_rate`, `score.max_heart_rate` |
| `kilojoules` | DOUBLE | `score.kilojoule` |
| `distance_m` | DOUBLE | `score.distance_meter` |
| `altitude_gain_m` | DOUBLE | `score.altitude_gain_meter` |
| `percent_recorded` | DOUBLE | `score.percent_recorded` |
| `score_state` | VARCHAR | `score_state` |

## Checks

| Check | Table | Severity | Passes when |
|---|---|---|---|
| `workouts_id_unique_nonnull` | `silver_workouts` | ERROR | `activity_id` is unique, and neither it nor `activity_date` is null |
| `workouts_value_ranges` | `silver_workouts` | ERROR | Durations, distance and calories are ≥ 0; `duration_sec` < 7 days; `distance_m` < 1,000 km; `avg_hr` and `max_hr` within 0–240; the form columns within the form bounds |
| `workouts_coverage_vs_bronze` | `silver_workouts` | WARN | Silver's row count ≥ bronze's distinct numeric `activityId`s |
| `silver_workouts_freshness` | `silver_workouts` | ERROR | The Parquet was written within the last 36 hours |
| `splits_lap_unique_nonnull` | `silver_workout_splits` | ERROR | (`activity_id`, `lap_index`) is unique and neither is null |
| `splits_value_ranges` | `silver_workout_splits` | ERROR | `duration_sec`, `distance_m` and `avg_speed_mps` are ≥ 0; `avg_hr` and `max_hr` within 0–240; `lap_index` ≥ 1; the form columns within the form bounds |
| `splits_coverage_vs_bronze` | `silver_workout_splits` | WARN | Silver's row count ≥ the number of distinct numeric (`activityId`, `lapIndex`) pairs in the captures the table selects (each activity's latest with a `lapDTOs` array); also reports distinct activities |
| `silver_workout_splits_freshness` | `silver_workout_splits` | ERROR | The Parquet was written within the last 36 hours |
| `samples_unique_nonnull` | `silver_workout_samples` | ERROR | (`activity_id`, `sample_index`) is unique and neither is null |
| `samples_value_ranges` | `silver_workout_samples` | ERROR | `sample_index` ≥ 1; `heart_rate` within 0–240; `speed_mps`, `distance_m` and the three durations ≥ 0; the form columns within the form bounds |
| `samples_coverage_vs_bronze` | `silver_workout_samples` | WARN | Silver's row count ≥ the number of samples in the captures the table selects (each activity's latest with an `activityDetailMetrics` array); also reports distinct activities |
| `silver_workout_samples_freshness` | `silver_workout_samples` | ERROR | The Parquet was written within the last 36 hours |
| `sensors_unique_nonnull` | `silver_workout_sensors` | ERROR | (`activity_id`, `serial_number`) is unique and neither is null |
| `sensors_coverage_vs_bronze` | `silver_workout_sensors` | WARN | Silver's row count ≥ the number of distinct numeric (`activityId`, `serialNumber`) pairs in the captures the table selects (each activity's latest with a `sensors` array); also reports distinct activities |
| `silver_workout_sensors_freshness` | `silver_workout_sensors` | ERROR | The Parquet was written within the last 36 hours |
| `whoop_workout_unique_nonnull` | `silver_whoop_workouts` | ERROR | `workout_id` is unique, and neither it nor `workout_date` is null |
| `whoop_workout_value_ranges` | `silver_whoop_workouts` | ERROR | `strain` within 0–21; heart rates within 20–240; `kilojoules` and `distance_m` ≥ 0 |
| `whoop_workout_coverage_vs_bronze` | `silver_whoop_workouts` | WARN | Silver's row count ≥ bronze's distinct `id`s; also reports distinct sports |
| `silver_whoop_workouts_freshness` | `silver_whoop_workouts` | ERROR | The Parquet was written within the last 36 hours |

Every check fails at ERROR, and pages, if its table's Parquet doesn't exist. A coverage drop
means dedup or a filter is losing rows.

**Form bounds.** A range check fails on any non-null form value outside its bound, at every
grain:

| Measure | Columns ending | Bound |
|---|---|---|
| Cadence | `cadence_spm` | 0–300 steps per minute |
| Stride length | `stride_length_cm` | 0–500 cm |
| Ground contact time | `ground_contact_time_ms` | 0–2,000 ms |
| Ground contact balance | `ground_contact_balance_left_pct` | 0–100 % |
| Vertical oscillation | `vertical_oscillation_cm` | 0–50 cm |
| Vertical ratio | `vertical_ratio_pct` | 0–100 % |
| Step speed loss, per activity | `step_speed_loss_cmps` | 0–500 cm/s |
| Step speed loss, per lap and sample | `step_speed_loss_mps` | 0–5 m/s |
| Step speed loss share | `step_speed_loss_pct` | 0–100 % |

The bounds are wide on purpose: they exist to page on a unit or format change, not on an
unusual run. The widest values in bronze when profiled were all single samples: cadence 250,
stride length 373 cm, ground contact time 898 ms, vertical oscillation 25 cm, vertical ratio
56 %.

## Build order

All five tables read bronze only and have no upstream tables. All five are built in the daily
run ([runner](../../runner/runner-design.md)), which follows the
Garmin daily (05:30 UTC) and Whoop hourly captures. The run's check phase runs their checks.

## Decisions & Alternatives

| Decision | Chosen | Alternatives Considered | Rationale |
|---|---|---|---|
| Devices | Separate Garmin and Whoop tables | One merged workout table; match overlapping sessions | Independent devices with no shared key and different coverage; merging would invent matches and hide disagreement. |
| Laps | Their own table | Nest laps in `silver_workouts` | The lap grain doesn't fit a per-activity row; gold joins on `activity_id` when it needs them. |
| Lap dedup | All of an activity's laps from its latest capture | Latest capture per (activity, lap) | Per-lap dedup would keep stale laps from older captures after a re-lap and could mix laps from different snapshots. |
| Non-array payloads | Fail the rebuild | Skip the payload | Skipping after a format change rebuilds an empty table that passes every check. |
| Lap index floor | ≥ 1 | ≥ 0 | Garmin numbers laps from 1 (every activity, when profiled); a 0 signals a format change. |
| Garmin dedup | Latest capture per key | First capture | Activities are re-captured; a later capture reflects any edit or re-sync. |
| Deleted activities | Kept in silver | Drop an activity a later capture omits | Captures are day windows, so an absence isn't proof of deletion; keeping matches *Completeness over economy*, and bronze still holds it. |
| Activity date | Date of `startTimeLocal` | Date of `startTimeGMT` | Garmin supplies local time, the day the user would name. |
| Heart rate 0 | Kept; the range allows 0 | Map 0 to null | Faithful to the source; gold can treat 0 as missing. |
| Running form, layer | Silver columns and tables only | A gold running-form mart | These are typed per-source facts. A baseline or a difference from it is a few lines of dashboard SQL over silver; a mart earns its place when a second consumer needs the same derivation. |
| Per-activity form | Columns on `silver_workouts`, from `garmin/activities` | A separate running-dynamics table; `garmin/activity_summary`'s `summaryDTO` | Same payload, key and grain as the table, so a second table would be a one-to-one join; the summary's values duplicate `activities`, and reading both would make the table two-source. |
| Samples | Their own table, every activity | Running activities only; lists nested in `silver_workouts` | The grain doesn't fit a per-activity row, and filtering by activity type would join two collections in silver for a saving *Completeness over economy* rules out. |
| Sample key | Position in the array | The sample's timestamp | A position always exists and is unique within a payload; a timestamp can be absent from a payload's descriptors or repeat. |
| Sample dedup | All samples from one capture, the activity's latest | Latest capture per (activity, sample) | Positions mean something only within one capture; mixing captures would interleave two series. |
| Sample value lookup | By descriptor key | Fixed positions | Descriptor order and membership differ between payloads. |
| Sample cadence | `directDoubleCadence` | `directRunCadence` | `directRunCadence` counts one foot, half the activity and lap cadences. |
| Sample columns | Time, distance, speed, heart rate, elevation, respiration, performance condition, running form, and a ride's power and crank cadence | Every descriptor key (temperature, stamina, pedal balance, vertical speed and others) | The table models running form, the series every activity shares, and the two series that describe a ride as cadence and form describe a run. Another key is a new column and a rebuild when a question wants it. |
| Position | Not in the sample table | `latitude`, `longitude` columns | Sluice processes no location data (HLD non-goals). |
| Sensors | Their own table, one row per device | Strap columns on `silver_workouts`; one row per role entry | Sensors come from a different collection and an activity can have several. Role entries repeat one device, and no question needs the role. |
| Sensor names | `sku` and `fit_product_number` only | Join `garmin/devices` for a product name | The devices list doesn't join cleanly (a Bluetooth sensor's serial number isn't its device id there), and a dashboard can name two or three part numbers itself. |
| Form zeros | Kept | Map 0 to null | The same rule as heart rate. |
| Form bounds | Wide, at ERROR | Tight bounds; WARN | A range check is there to page on a unit or format change. A tight bound would page on an unusual run. |
| Step speed loss units | As reported, with the unit in the column name | Convert the activity value to metres per second | Faithful to the source, and the conversion would rest on a reading of Garmin's units from one run. |

## Open Questions & Future Decisions

- **Step speed loss units.** That the activity value is centimetres per second and the lap and
  sample values metres per second is read from one run, the only one recorded with a strap that
  measures it; the sample descriptor names its unit `meter`. Confirm on later runs. If the
  reading is wrong the column names change.

## References

- `src/sluice/silver/workouts.py`, `workout_splits.py`, `workout_samples.py`,
  `workout_sensors.py`, `whoop_workouts.py` (column mapping and SQL), and their `*_tables.py`
  and `*_checks.py` modules
- WearStream's Garmin capture design (in the WearStream repository): activities, splits,
  details and summary capture
