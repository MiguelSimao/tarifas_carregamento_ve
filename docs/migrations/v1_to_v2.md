# Migration Guide: Schema v1.0 → v2.0

This guide documents all breaking and non-breaking changes introduced when moving from schema **v1.0** (prior to `feature/2027`) to schema **v2.0**.

> [!NOTE]
> The primary motivation for v2.0 is representing **calendar-dated fee transitions inside a single plan** (for example, 2026 and 2027 regulated fees and CEME rates coexisting in the same compiled `Plan`), decoupling VAT rates from regulated fees, and adding average-session-power tariff bounds.

---

## Summary of Changes

| Area | Change | Breaking? |
| :--- | :--- | :--- |
| R2 object key | New v2 endpoint `tariffs/v2/main.json` (replaces `tariffs_master.json`, which stays on v1) | **Yes** |
| Document root | Added `schema_version` (set to `"2.0"`) | No (additive) |
| Document root | Added `vat_rates` array (`list[VatRate]`) | No (additive) |
| `Tariff` | Added optional `start_date` and `end_date`; **multiple entries for the same fee type/period can now coexist in one plan for different calendar dates** | **Yes** |
| `Plan` | Added optional `excluded_periods` array (`list[ExcludedPeriod]`) of inclusive `{start_date, end_date}` ranges where a plan is temporarily superseded | No (additive) |
| `Tariff` / `TariffTier` | Added optional `min_power_avg` and `max_power_avg` (mutually exclusive with `min`/`max`) | **Yes** (new matching semantics) |
| `RegulatedFees` | Renamed `effective_date` → `start_date`; removed `vat` field | **Yes** |
| `RegulationTimeRestrictions` | Renamed `effective_start_date` → `start_date` (no longer accepts aliases) | **Yes** |
| `ByoeConfig` | `byoe.start_date` is **deprecated** in favor of `plan.start_date` | Soft breaking (YAML deprecation) |
| YAML compilation | Lean-plan metadata inheritance & post-expansion merging by `(name, country_code)` | No (authoring feature) |
| Regional fallback | Regulated fees and VAT lookups fall back from `PT::RAA` / `PT::RAM` to parent `PT` | No (internal/compiler) |

---

## 1. For JSON Dataset Consumers (`tariffs/v2/main.json`)

### 1.0 New Endpoint / Object Key (Breaking)

- **v1.0 (legacy):** `tariffs_master.json` — kept untouched for existing clients that do not check `schema_version`.
- **v2.0:** `tariffs/v2/main.json` — updated in place for all non-breaking v2.x revisions; clients should continue using `ETag` / `If-None-Match` for conditional fetches.

> [!NOTE]
> The local compiled artifact in this repository is written to `data/tariffs_main.json` and uploaded to `tariffs/v2/main.json` in R2 by [.github/workflows/upload_r2.yml](../../.github/workflows/upload_r2.yml).

### 1.1 Multiple Dated Fees in the Same Plan (Breaking)

In **v1.0**, each `network.tariffs` array effectively contained a single snapshot of fees for a plan. Consumers could look up a fee by `(mobie_fee_type, tou_period, mobie_voltage_level, unit)` and assume at most one matching tariff entry existed.

In **v2.0**, `Tariff` gains two optional ISO date strings (`YYYY-MM-DD`, inclusive):

- `start_date`: first calendar date this tariff applies (`null`/omitted = unbounded start)
- `end_date`: last calendar date this tariff applies (`null`/omitted = unbounded end)

When a plan spans a fee transition (such as `2026-12-31` → `2027-01-01`), **both** versions of the changed fee appear in the same `network.tariffs` array with non-overlapping date windows. Fees whose value stays identical across contiguous periods (e.g., `IEC` in 2026 and 2027) are automatically merged into a single entry spanning the combined window.

#### Example (`EDP` → `CEME`, `PT`)

```json
{
  "name": "CEME",
  "country_code": "PT",
  "start_date": "2026-07-01",
  "networks": [
    {
      "network_id": "MOBIE",
      "tariffs": [
        {
          "price": 0.1088,
          "unit": "flat",
          "mobie_fee_type": "EGME",
          "start_date": "2026-01-01",
          "end_date": "2026-12-31"
        },
        {
          "price": 0.001,
          "unit": "energy",
          "mobie_fee_type": "IEC",
          "start_date": "2026-01-01"
        },
        {
          "price": 0.2678,
          "unit": "energy",
          "mobie_fee_type": "CEME",
          "start_date": "2026-07-01",
          "end_date": "2026-12-31"
        },
        {
          "price": 0.052,
          "unit": "flat",
          "mobie_fee_type": "EGME",
          "start_date": "2027-01-01"
        }
      ]
    }
  ]
}
```

#### Action Required

Always filter `network.tariffs` by the target charging date (`session_date`, formatted as `YYYY-MM-DD`) **before** matching by fee type, TOU period, voltage level, or unit:

```python
def is_tariff_active(tariff: dict, session_date: str) -> bool:
    start = tariff.get("start_date")
    end = tariff.get("end_date")
    if start is not None and session_date < start:
        return False
    if end is not None and session_date > end:
        return False
    return True

active_tariffs = [t for t in network["tariffs"] if is_tariff_active(t, "2027-01-15")]
```

> [!WARNING]
> Do **not** assume `EGME` / `IEC` / `TAR` `start_date` matches `plan.start_date`. Regulated fee entries keep their own regulatory boundary dates (e.g., `2026-01-01` or `2027-01-01`), even if the commercial plan starts mid-year (e.g., `2026-07-01`).

### 1.2 `regulated_fees` Changes & New `vat_rates` Array (Breaking)

VAT rates were separated from `regulated_fees` so they can change independently from TAR/IEC/EGME regulatory updates.

- **`regulated_fees[]`**:
  - `effective_date` has been **renamed to `start_date`**.
  - `vat` has been **removed**.
- **Top-level `vat_rates[]` (new)**:
  - Each entry contains `country_code`, `start_date`, optional `end_date`, and `rate` (e.g., `0.23` for 23%).
  - Sub-region lookups (e.g., `PT::RAA`, `PT::RAM`) override the parent country code (`PT`).

**Before (v1.0):**
```json
{
  "regulated_fees": [
    {
      "country_code": "PT",
      "effective_date": "2026-01-01",
      "tar_variants": [],
      "iec": 0.001,
      "egme_connection": 0.1088,
      "vat": 0.23
    }
  ]
}
```

**After (v2.0):**
```json
{
  "schema_version": "2.0",
  "regulated_fees": [
    {
      "country_code": "PT",
      "start_date": "2026-01-01",
      "end_date": "2026-12-31",
      "tar_variants": [],
      "iec": 0.001,
      "egme_connection": 0.1088
    }
  ],
  "vat_rates": [
    { "country_code": "PT", "start_date": "2026-01-01", "rate": 0.23 },
    { "country_code": "PT::RAA", "start_date": "2026-01-01", "rate": 0.16 },
    { "country_code": "PT::RAM", "start_date": "2026-01-01", "rate": 0.22 }
  ]
}
```

#### Action Required

- Update any reader accessing `regulated_fees[].effective_date` to read `regulated_fees[].start_date` (and respect optional `end_date`).
- Read VAT rates from `plan.vat` (already populated during compilation) or look them up in top-level `vat_rates[]` by `(country_code, date)` with parent-region fallback (`PT::RAA` → `PT`).

### 1.3 Average Session Power Bounds (`min_power_avg` / `max_power_avg`)

`Tariff` and `TariffTier` now support optional `min_power_avg` and `max_power_avg` (in kW) in addition to nominal charger power bounds (`min` / `max`).

- They are used when a provider prices sessions by **observed/average session power** rather than nominal charger power (e.g., Prio's `CEME (min)` plan).
- `min`/`max` and `min_power_avg`/`max_power_avg` are **mutually exclusive** on a `Tariff`, on a `TariffTier`, and across a `Tariff` and its `tiers`.

#### Action Required

If your cost calculator evaluates tiered tariffs, handle `min_power_avg` / `max_power_avg` using the session's average power (`energy_kwh / duration_hours`) while continuing to evaluate `min` / `max` against nominal charger power.

### 1.4 Root `schema_version`

The compiled JSON root now includes `"schema_version": "2.0"`. Consumers should check this field to choose between v1.0 and v2.0 parsing logic during rollout.

> [!IMPORTANT]
> Make sure to re-run `uv run tariffs-generate-schema` and `uv run tariffs-compile` when issuing the final v2.0 release artifacts so `data/tariffs_schema.json` and `data/tariffs_main.json` both emit `"2.0"`.

### 1.5 Plan Excluded Periods (`excluded_periods`)

`Plan` now supports an optional `excluded_periods` array of inclusive ISO date ranges (`YYYY-MM-DD`):

- `start_date`: first calendar date the plan is excluded (inclusive)
- `end_date`: last calendar date the plan is excluded (inclusive, must be `>= start_date`)

This lets a long-running plan keep its original `[start_date, end_date]` window and history while being temporarily superseded by a separate promotional plan (for example, `EDP`'s `CEME Casa` excludes `2026-12-21` → `2026-12-31` while `CEME Casa Promo` applies with `excluded_cpos: ["EDPC"]`).

```json
{
  "name": "CEME Casa",
  "country_code": "PT",
  "start_date": "2026-07-01",
  "excluded_periods": [
    {
      "start_date": "2026-12-21",
      "end_date": "2026-12-31"
    }
  ]
}
```

#### Action Required

When determining whether a plan is active for a given `session_date` (`YYYY-MM-DD`), check `excluded_periods` in addition to the plan's `start_date` / `end_date`:

```python
def is_plan_active(plan: dict, session_date: str) -> bool:
    start = plan.get("start_date")
    end = plan.get("end_date")
    if start is not None and session_date < start:
        return False
    if end is not None and session_date > end:
        return False
    for period in plan.get("excluded_periods") or []:
        if period["start_date"] <= session_date <= period["end_date"]:
            return False
    return True
```

---

## 2. For YAML Authors & Maintainers

1. **Move `byoe.start_date` to `plan.start_date`** (`byoe.start_date` is deprecated):
   ```yaml
   # v1.0
   - name: CEME
     country_code: PT
     byoe:
       start_date: "2026-07-01"
       all_day: 0.2678

   # v2.0
   - name: CEME
     country_code: PT
     start_date: "2026-07-01"
     end_date: "2026-12-31"
     byoe:
       all_day: 0.2678
   ```
2. **Use lean plans for scheduled rate changes**: Subsequent entries with the same `name` inherit omitted static plan/BYOE/network metadata from the first entry and only need to specify the new date window and rate fields. During compilation, entries sharing `(name, country_code)` are merged into a single `Plan` with dated `tariffs`.
   ```yaml
   - name: CEME
     regions:
     - PT
     - PT::RAA
     - PT::RAM
     start_date: "2027-01-01"
     byoe:
       all_day: 0.2926
   ```
   Differing values for static metadata fields across lean plans sharing the same `name` raise a validation error.
   - `excluded_periods` is treated as static plan metadata: define it on the first plan entry and subsequent lean entries inherit it automatically during compilation.
3. **Regulated fees & time restrictions**:
   - In `data/pt/byoe_fees/regulated_fees.yaml`, replace `effective_date` with `start_date`, add `end_date` where applicable, and remove `vat`.
   - Maintain VAT rates separately in `data/pt/byoe_fees/vat_rates.yaml`.
   - In `data/pt/byoe_fees/time_restrictions.yaml`, replace `effective_start_date` with `start_date`.

---

## 3. For Python Library Consumers (`src/tariffs`)

- New models and exports: `ExcludedPeriod`, `VatRate`, `VatRatesDocument`, `find_matching_regulated_fees_list`, `find_matching_vat_rate`.
- New module `tariffs.plan_merger` providing `inherit_lean_plans`, `clamp_tariff_dates`, and `merge_expanded_plans`.
- `expand_byoe_plan` / `expand_byoe_plans` now accept an optional `vat_rates_list: list[VatRate] | None = None` parameter and resolve all overlapping regulated fee windows rather than only a single effective-date snapshot.
- `find_matching_regulated_fees` now checks parent country codes (`PT::RAA` → `PT`) and filters by both `start_date` and optional `end_date`.
