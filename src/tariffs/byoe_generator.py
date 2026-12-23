"""BYOE (Bring Your Own Electricity / CEME) tariff generator."""

import datetime

from .model import (
    ByoeConfig,
    ByoeVoltageRates,
    DimensionType,
    Discount,
    MobieFeeType,
    MobieVoltageLevel,
    Network,
    Plan,
    Tariff,
)
from .regulated_fees import (
    RegulatedFees,
    TariffCycle,
    TariffCycleSchedule,
    TariffPeriod,
    TariffSchedule,
    VatRate,
)
from .time_restrictions import resolve_all_time_restrictions


def _candidate_country_codes(country_code: str | None) -> list[str]:
    """Return country code lookup candidates from most specific to parent."""
    target = (country_code or "PT").upper()
    parts = target.split("::")
    return ["::".join(parts[:i]) for i in range(len(parts), 0, -1)]


def find_matching_regulated_fees(
    regulated_fees_list: list[RegulatedFees],
    country_code: str | None = "PT",
    effective_date: str | None = None,
) -> RegulatedFees | None:
    """Find the most applicable RegulatedFees matching country code (with parent fallback) and date."""
    for candidate in _candidate_country_codes(country_code):
        matching_country = [rf for rf in regulated_fees_list if rf.country_code.upper() == candidate]
        if not matching_country:
            continue

        if effective_date is not None:
            valid_fees = [
                rf
                for rf in matching_country
                if rf.start_date <= effective_date
                and (rf.end_date is None or effective_date <= rf.end_date)
            ]
            if valid_fees:
                valid_fees.sort(key=lambda rf: rf.start_date, reverse=True)
                return valid_fees[0]

        # Fallback to the latest start_date for that country
        matching_country.sort(key=lambda rf: rf.start_date, reverse=True)
        return matching_country[0]

    return None


def find_matching_regulated_fees_list(
    regulated_fees_list: list[RegulatedFees],
    country_code: str | None = "PT",
    reference_date: str | None = None,
    plan_start_date: str | None = None,
    plan_end_date: str | None = None,
) -> list[tuple[RegulatedFees, str, str | None]]:
    """Return applicable (RegulatedFees, start_date, end_date) periods overlapping the plan window.

    When a RegulatedFees entry has no explicit end_date, its right boundary is inferred as
    the day before the next entry's start_date (or None if it is the last entry).
    """
    for candidate in _candidate_country_codes(country_code):
        matching = [rf for rf in regulated_fees_list if rf.country_code.upper() == candidate]
        if not matching:
            continue

        # Sort chronologically to infer implicit end_date boundaries
        matching.sort(key=lambda rf: rf.start_date)

        windows: list[tuple[RegulatedFees, str, str | None]] = []
        for idx, rf in enumerate(matching):
            eff_start = rf.start_date
            eff_end = rf.end_date
            if eff_end is None and idx + 1 < len(matching):
                next_start = datetime.date.fromisoformat(matching[idx + 1].start_date)
                eff_end = (next_start - datetime.timedelta(days=1)).isoformat()
            windows.append((rf, eff_start, eff_end))

        # Query window: [max(plan_start_date, reference_date), plan_end_date]
        if plan_start_date and reference_date:
            query_start = max(plan_start_date, reference_date)
        else:
            query_start = plan_start_date or reference_date
        query_end = plan_end_date

        overlaps: list[tuple[RegulatedFees, str, str | None]] = []
        for rf, eff_start, eff_end in windows:
            if query_start is not None and eff_end is not None and eff_end < query_start:
                continue
            if query_end is not None and eff_start > query_end:
                continue

            overlaps.append((rf, eff_start, eff_end))

        if overlaps:
            return overlaps

        return [windows[-1]]

    return []


def find_matching_vat_rate(
    vat_rates_list: list[VatRate],
    country_code: str | None = "PT",
    effective_date: str | None = None,
) -> VatRate | None:
    """Find the most applicable VatRate matching country code (with parent fallback) and date."""
    for candidate in _candidate_country_codes(country_code):
        matching = [vr for vr in vat_rates_list if vr.country_code.upper() == candidate]
        if not matching:
            continue

        if effective_date is not None:
            valid = [
                vr
                for vr in matching
                if vr.start_date <= effective_date
                and (vr.end_date is None or effective_date <= vr.end_date)
            ]
            if valid:
                valid.sort(key=lambda vr: vr.start_date, reverse=True)
                return valid[0]

        matching.sort(key=lambda vr: vr.start_date, reverse=True)
        return matching[0]

    return None


def _generate_ceme_tariffs_for_rates(
    rates: ByoeVoltageRates | ByoeConfig,
    schedule: TariffSchedule | None,
    cycle: TariffCycle,
    time_restrictions_list: list[TariffCycleSchedule] | None,
    reference_date: str,
    country_code: str | None,
    power_type: str | None,
    min_power: float | None,
    max_power: float | None,
    voltage_level: MobieVoltageLevel | None,
    apply_energy_discount,
) -> list[Tariff]:
    generated_tariffs: list[Tariff] = []
    if schedule == TariffSchedule.SIMPLES:
        single_rate = rates.all_day
        if single_rate is None:
            single_rate = (
                rates.fora_vazio
                if rates.fora_vazio is not None
                else (rates.cheias if rates.cheias is not None else rates.vazio)
            )
        single_rate = apply_energy_discount(single_rate)
        if single_rate is not None:
            generated_tariffs.append(
                Tariff(
                    type=power_type,
                    min=min_power,
                    max=max_power,
                    mobie_voltage_level=voltage_level,
                    price=round(single_rate, 4),
                    unit=DimensionType.ENERGY,
                    mobie_fee_type=MobieFeeType.CEME,
                )
            )
    else:
        rates_map: dict[TariffPeriod, float] = {}

        if schedule == TariffSchedule.BIHORARIO:
            if rates.vazio is not None:
                rates_map[TariffPeriod.VAZIO] = apply_energy_discount(rates.vazio)
            fora_vazio_rate = (
                rates.fora_vazio
                if rates.fora_vazio is not None
                else rates.cheias
            )
            if fora_vazio_rate is not None:
                rates_map[TariffPeriod.FORA_VAZIO] = apply_energy_discount(fora_vazio_rate)
        elif schedule == TariffSchedule.TRIHORARIO:
            if rates.vazio is not None:
                rates_map[TariffPeriod.VAZIO] = apply_energy_discount(rates.vazio)
            if rates.cheias is not None:
                rates_map[TariffPeriod.CHEIAS] = apply_energy_discount(rates.cheias)
            if rates.ponta is not None:
                rates_map[TariffPeriod.PONTA] = apply_energy_discount(rates.ponta)
        else:
            # Fallback / Single rate
            if rates.vazio is not None:
                rates_map[TariffPeriod.VAZIO] = apply_energy_discount(rates.vazio)
            if rates.fora_vazio is not None:
                rates_map[TariffPeriod.FORA_VAZIO] = apply_energy_discount(rates.fora_vazio)
            elif rates.cheias is not None:
                rates_map[TariffPeriod.CHEIAS] = apply_energy_discount(rates.cheias)

        if rates_map:
            unique_rates = set(rates_map.values())
            if len(unique_rates) == 1:
                rate = next(iter(unique_rates))
                generated_tariffs.append(
                    Tariff(
                        type=power_type,
                        min=min_power,
                        max=max_power,
                        mobie_voltage_level=voltage_level,
                        price=round(rate, 4),
                        unit=DimensionType.ENERGY,
                        mobie_fee_type=MobieFeeType.CEME,
                    )
                )
            else:
                for period, rate in rates_map.items():
                    restrs_list = resolve_all_time_restrictions(
                        period=period,
                        cycle=cycle,
                        schedule=schedule or TariffSchedule.BIHORARIO,
                        definitions=time_restrictions_list,
                        country_code=country_code,
                        effective_date=reference_date,
                    )
                    if restrs_list:
                        for restrs in restrs_list:
                            generated_tariffs.append(
                                Tariff(
                                    type=power_type,
                                    min=min_power,
                                    max=max_power,
                                    mobie_voltage_level=voltage_level,
                                    price=round(rate, 4),
                                    unit=DimensionType.ENERGY,
                                    mobie_fee_type=MobieFeeType.CEME,
                                    time_restrictions=restrs,
                                )
                            )
                    else:
                        generated_tariffs.append(
                            Tariff(
                                type=power_type,
                                min=min_power,
                                max=max_power,
                                mobie_voltage_level=voltage_level,
                                price=round(rate, 4),
                                unit=DimensionType.ENERGY,
                                mobie_fee_type=MobieFeeType.CEME,
                            )
                        )
    return generated_tariffs


def _resolve_explicit_tariffs(
    explicit_tariffs: list[Tariff],
    schedule: TariffSchedule | None,
    cycle: TariffCycle,
    time_restrictions_list: list[TariffCycleSchedule] | None,
    reference_date: str,
    country_code: str | None,
    discount: Discount | None,
) -> list[Tariff]:
    """Resolve tou_period to time_restrictions and apply matching discounts on explicit tariffs."""
    resolved: list[Tariff] = []
    for tariff in explicit_tariffs:
        copies: list[Tariff] = []
        if tariff.tou_period is not None and time_restrictions_list:
            restrs_list = resolve_all_time_restrictions(
                period=tariff.tou_period,
                cycle=cycle,
                schedule=schedule or TariffSchedule.BIHORARIO,
                definitions=time_restrictions_list,
                country_code=country_code,
                effective_date=reference_date,
            )
            if restrs_list:
                for restrs in restrs_list:
                    t_copy = tariff.model_copy(deep=True)
                    t_copy.time_restrictions = restrs
                    t_copy.tou_period = None
                    copies.append(t_copy)
        if not copies:
            copies.append(tariff.model_copy(deep=True))

        if discount is not None and not discount.cashback:
            applies = discount.applies_to or MobieFeeType.CEME
            for t_copy in copies:
                matches_fee = (
                    applies == MobieFeeType.CEME_TOTAL
                    or t_copy.mobie_fee_type == applies
                )
                if not matches_fee:
                    continue
                if t_copy.price is not None:
                    if discount.percentage is not None:
                        t_copy.price = round(t_copy.price * (1.0 - discount.percentage), 4)
                    elif discount.flat is not None:
                        t_copy.price = round(max(0.0, t_copy.price - discount.flat), 4)
                if t_copy.tiers:
                    for tier in t_copy.tiers:
                        if discount.percentage is not None:
                            tier.price = round(tier.price * (1.0 - discount.percentage), 4)
                        elif discount.flat is not None:
                            tier.price = round(max(0.0, tier.price - discount.flat), 4)

        resolved.extend(copies)
    return resolved


def _generate_tariffs_for_restriction(
    byoe: ByoeConfig,
    reg_fees: RegulatedFees | list[tuple[RegulatedFees, str, str | None]],
    time_restrictions_list: list[TariffCycleSchedule] | None = None,
    reference_date: str | None = None,
    country_code: str | None = "PT",
    power_type: str | None = None,
    min_power: float | None = None,
    max_power: float | None = None,
    voltage_level: MobieVoltageLevel | None = None,
    discount: Discount | None = None,
    explicit_tariffs: list[Tariff] | None = None,
) -> list[Tariff]:
    cycle = byoe.cycle or TariffCycle.DIARIO
    schedule = byoe.schedule
    today_ref_date = reference_date or datetime.date.today().isoformat()

    if isinstance(reg_fees, list):
        fee_periods = reg_fees
    else:
        fee_periods = [(reg_fees, reg_fees.start_date, reg_fees.end_date)]

    def apply_energy_discount(val: float | None) -> float | None:
        if (
            val is None
            or discount is None
            or discount.cashback
            or (discount.applies_to and discount.applies_to not in (MobieFeeType.CEME, MobieFeeType.CEME_TOTAL))
        ):
            return val
        if discount.percentage is not None:
            return val * (1.0 - discount.percentage)
        if discount.flat is not None:
            return max(0.0, val - discount.flat)
        return val

    generated_tariffs: list[Tariff] = []
    explicit_tariff_ids: set[int] = set()
    explicit_fee_types = (
        {t.mobie_fee_type for t in explicit_tariffs if t.mobie_fee_type is not None}
        if explicit_tariffs is not None
        else set()
    )

    # 1. Flat activation fee (if specified)
    if byoe.activation_fee is not None and round(byoe.activation_fee, 4) > 0:
        generated_tariffs.append(
            Tariff(
                type=power_type,
                min=min_power,
                max=max_power,
                price=round(byoe.activation_fee, 4),
                unit=DimensionType.FLAT,
            )
        )

    # 2. EGME connection fee (flat) from regulated fees (if not included in BYOE plan)
    if not byoe.includes_egme and MobieFeeType.EGME not in explicit_fee_types:
        for rf, rf_start, rf_end in fee_periods:
            if round(rf.egme_connection, 4) > 0:
                generated_tariffs.append(
                    Tariff(
                        type=power_type,
                        min=min_power,
                        max=max_power,
                        price=round(rf.egme_connection, 4),
                        unit=DimensionType.FLAT,
                        mobie_fee_type=MobieFeeType.EGME,
                        start_date=rf_start,
                        end_date=rf_end,
                    )
                )

    # 3. IEC regulated energy tax from regulated fees (if not included in BYOE plan)
    if not byoe.includes_iec and MobieFeeType.IEC not in explicit_fee_types:
        for rf, rf_start, rf_end in fee_periods:
            if round(rf.iec, 4) > 0:
                generated_tariffs.append(
                    Tariff(
                        type=power_type,
                        min=min_power,
                        max=max_power,
                        price=round(rf.iec, 4),
                        unit=DimensionType.ENERGY,
                        mobie_fee_type=MobieFeeType.IEC,
                        start_date=rf_start,
                        end_date=rf_end,
                    )
                )

    # 4. CEME energy rates (independent of regulated fee periods), or explicit tariffs
    if explicit_tariffs is not None:
        resolved_explicit = _resolve_explicit_tariffs(
            explicit_tariffs=explicit_tariffs,
            schedule=schedule,
            cycle=cycle,
            time_restrictions_list=time_restrictions_list,
            reference_date=today_ref_date,
            country_code=country_code,
            discount=discount,
        )
        explicit_tariff_ids = {id(t) for t in resolved_explicit}
        generated_tariffs.extend(resolved_explicit)
    elif byoe.rates_by_voltage:
        if voltage_level is not None:
            if voltage_level in byoe.rates_by_voltage:
                generated_tariffs.extend(
                    _generate_ceme_tariffs_for_rates(
                        rates=byoe.rates_by_voltage[voltage_level],
                        schedule=schedule,
                        cycle=cycle,
                        time_restrictions_list=time_restrictions_list,
                        reference_date=today_ref_date,
                        country_code=country_code,
                        power_type=power_type,
                        min_power=min_power,
                        max_power=max_power,
                        voltage_level=voltage_level,
                        apply_energy_discount=apply_energy_discount,
                    )
                )
        else:
            for v_lvl, v_rates in byoe.rates_by_voltage.items():
                generated_tariffs.extend(
                    _generate_ceme_tariffs_for_rates(
                        rates=v_rates,
                        schedule=schedule,
                        cycle=cycle,
                        time_restrictions_list=time_restrictions_list,
                        reference_date=today_ref_date,
                        country_code=country_code,
                        power_type=power_type,
                        min_power=min_power,
                        max_power=max_power,
                        voltage_level=v_lvl,
                        apply_energy_discount=apply_energy_discount,
                    )
                )
    else:
        generated_tariffs.extend(
            _generate_ceme_tariffs_for_rates(
                rates=byoe,
                schedule=schedule,
                cycle=cycle,
                time_restrictions_list=time_restrictions_list,
                reference_date=today_ref_date,
                country_code=country_code,
                power_type=power_type,
                min_power=min_power,
                max_power=max_power,
                voltage_level=voltage_level,
                apply_energy_discount=apply_energy_discount,
            )
        )

    # 5. TAR regulated energy fees (if not included in BYOE plan)
    if not byoe.includes_tar and MobieFeeType.TAR not in explicit_fee_types:
        for rf, rf_start, rf_end in fee_periods:
            for variant in rf.tar_variants:
                if schedule is not None and variant.schedule is not None and variant.schedule != schedule:
                    continue
                if byoe.cycle is not None and variant.cycle is not None and variant.cycle != byoe.cycle:
                    continue

                v_level = MobieVoltageLevel(variant.voltage_level)

                # Filter by voltage_level if specified
                if voltage_level is not None and v_level != voltage_level:
                    continue

                for rate_item in variant.rates:
                    period = rate_item.period
                    if schedule == TariffSchedule.BIHORARIO and period == TariffPeriod.CHEIAS:
                        period = TariffPeriod.FORA_VAZIO

                    restrs_list = resolve_all_time_restrictions(
                        period=period,
                        cycle=cycle,
                        schedule=schedule or variant.schedule or TariffSchedule.BIHORARIO,
                        definitions=time_restrictions_list,
                        country_code=country_code,
                        effective_date=today_ref_date,
                    )

                    if restrs_list:
                        for restrs in restrs_list:
                            generated_tariffs.append(
                                Tariff(
                                    type=power_type,
                                    min=min_power,
                                    max=max_power,
                                    price=round(rate_item.rate, 4),
                                    unit=DimensionType.ENERGY,
                                    mobie_fee_type=MobieFeeType.TAR,
                                    mobie_voltage_level=v_level,
                                    time_restrictions=restrs,
                                    start_date=rf_start,
                                    end_date=rf_end,
                                )
                            )
                    else:
                        generated_tariffs.append(
                            Tariff(
                                type=power_type,
                                min=min_power,
                                max=max_power,
                                price=round(rate_item.rate, 4),
                                unit=DimensionType.ENERGY,
                                mobie_fee_type=MobieFeeType.TAR,
                                mobie_voltage_level=v_level,
                                start_date=rf_start,
                                end_date=rf_end,
                            )
                        )

    if (
        discount is not None
        and not discount.cashback
        and discount.applies_to in (MobieFeeType.EGME, MobieFeeType.TAR, MobieFeeType.IEC, MobieFeeType.CEME_TOTAL)
    ):
        for t in generated_tariffs:
            if id(t) in explicit_tariff_ids:
                continue
            if t.price is not None:
                if discount.applies_to == MobieFeeType.CEME_TOTAL and t.mobie_fee_type != MobieFeeType.CEME:
                    if discount.percentage is not None:
                        t.price = round(t.price * (1.0 - discount.percentage), 4)
                    elif discount.flat is not None:
                        t.price = round(max(0.0, t.price - discount.flat), 4)
                elif t.mobie_fee_type == discount.applies_to:
                    if discount.percentage is not None:
                        t.price = round(t.price * (1.0 - discount.percentage), 4)
                    elif discount.flat is not None:
                        t.price = round(max(0.0, t.price - discount.flat), 4)

    return _merge_contiguous_tariffs(generated_tariffs)


def _merge_contiguous_tariffs(tariffs: list[Tariff]) -> list[Tariff]:
    """Merge tariffs that are identical except for contiguous or overlapping start_date/end_date ranges."""
    merged: list[Tariff] = []
    by_key: dict[str, list[int]] = {}

    for t in tariffs:
        if t.start_date is None:
            merged.append(t)
            continue

        key = t.model_dump_json(exclude={"start_date", "end_date"})
        candidate_indices = by_key.get(key)
        if not candidate_indices:
            by_key[key] = [len(merged)]
            merged.append(t)
            continue

        t_start = datetime.date.fromisoformat(t.start_date)
        merged_into_existing = False

        for idx in candidate_indices:
            existing = merged[idx]
            if existing.start_date is None:
                continue
            ex_start = datetime.date.fromisoformat(existing.start_date)
            if existing.end_date is None:
                if t_start >= ex_start:
                    merged_into_existing = True
                    break
            else:
                ex_end = datetime.date.fromisoformat(existing.end_date)
                if t_start <= ex_end + datetime.timedelta(days=1):
                    if t_start < ex_start:
                        existing.start_date = t.start_date
                    if t.end_date is None:
                        existing.end_date = None
                    else:
                        t_end = datetime.date.fromisoformat(t.end_date)
                        if t_end > ex_end:
                            existing.end_date = t.end_date
                    merged_into_existing = True
                    break

        if not merged_into_existing:
            candidate_indices.append(len(merged))
            merged.append(t)

    return merged


def is_discount_applied_in_byoe(discount: Discount | None) -> bool:
    """Determine whether a discount is applied into the compiled BYOE tariffs.

    Discounts are applied during BYOE compilation if:
    1. It is not a cashback discount (cashback=False).
    2. It applies to fee components generated in BYOE compilation
       (CEME, EGME, TAR, IEC, CEME_TOTAL).
    """
    if discount is None or discount.cashback:
        return False
    applies = discount.applies_to or MobieFeeType.CEME
    return applies in (
        MobieFeeType.CEME,
        MobieFeeType.EGME,
        MobieFeeType.TAR,
        MobieFeeType.IEC,
        MobieFeeType.CEME_TOTAL,
    )


def _expand_single_byoe_plan(
    plan: Plan,
    regulated_fees_list: list[RegulatedFees],
    time_restrictions_list: list[TariffCycleSchedule] | None = None,
    reference_date: str | None = None,
    country_code: str | None = None,
    vat_rates_list: list[VatRate] | None = None,
) -> Plan:
    """Expand tariffs for a single BYOE plan for a specific country/region."""
    if not plan.is_byoe or not plan.byoe:
        return plan

    target_country = country_code or plan.country_code or "PT"
    today_ref_date = reference_date or datetime.date.today().isoformat()

    # Check if BYOE rates are provided or tariffs need generating
    has_byoe_rates = (
        plan.byoe.has_rates
        or plan.byoe.activation_fee is not None
    )

    reg_fees_periods = find_matching_regulated_fees_list(
        regulated_fees_list,
        country_code=target_country,
        reference_date=today_ref_date,
        plan_start_date=plan.start_date,
        plan_end_date=plan.end_date,
    )
    if not reg_fees_periods:
        raise ValueError(
            f"No regulated fees found for country '{target_country}' "
            f"and date '{today_ref_date}' for BYOE plan '{plan.name}'"
        )

    # Associate regional VAT and includes_vat if not explicitly provided on the plan
    vat_ref_date = max(plan.start_date, today_ref_date) if plan.start_date else today_ref_date
    if plan.vat is None and vat_rates_list:
        matched_vat = find_matching_vat_rate(
            vat_rates_list,
            country_code=target_country,
            effective_date=vat_ref_date,
        )
        if matched_vat is not None:
            plan.vat = matched_vat.rate
    if plan.includes_vat is None and plan.byoe and plan.byoe.includes_vat is not None:
        plan.includes_vat = plan.byoe.includes_vat

    if not plan.networks:
        plan.networks = [Network(network_id="MOBIE")]

    for network in plan.networks:
        placeholders = [t for t in network.tariffs if t.is_byoe_placeholder]
        if placeholders:
            expanded_tariffs: list[Tariff] = []
            for placeholder in placeholders:
                expanded_tariffs.extend(
                    _generate_tariffs_for_restriction(
                        byoe=plan.byoe,
                        reg_fees=reg_fees_periods,
                        time_restrictions_list=time_restrictions_list,
                        reference_date=today_ref_date,
                        country_code=target_country,
                        power_type=placeholder.type,
                        min_power=placeholder.min,
                        max_power=placeholder.max,
                        voltage_level=placeholder.mobie_voltage_level,
                        discount=network.discount,
                    )
                )
            network.tariffs = expanded_tariffs
            if is_discount_applied_in_byoe(network.discount):
                network.discount = None
        else:
            if has_byoe_rates or not network.tariffs:
                network.tariffs = _generate_tariffs_for_restriction(
                    byoe=plan.byoe,
                    reg_fees=reg_fees_periods,
                    time_restrictions_list=time_restrictions_list,
                    reference_date=today_ref_date,
                    country_code=target_country,
                    power_type=None,
                    min_power=None,
                    max_power=None,
                    voltage_level=None,
                    discount=network.discount,
                )
            else:
                network.tariffs = _generate_tariffs_for_restriction(
                    byoe=plan.byoe,
                    reg_fees=reg_fees_periods,
                    time_restrictions_list=time_restrictions_list,
                    reference_date=today_ref_date,
                    country_code=target_country,
                    power_type=None,
                    min_power=None,
                    max_power=None,
                    voltage_level=None,
                    discount=network.discount,
                    explicit_tariffs=network.tariffs,
                )
            if is_discount_applied_in_byoe(network.discount):
                network.discount = None

    return plan


def expand_byoe_plans(
    plan: Plan,
    regulated_fees_list: list[RegulatedFees],
    time_restrictions_list: list[TariffCycleSchedule] | None = None,
    reference_date: str | None = None,
    vat_rates_list: list[VatRate] | None = None,
) -> list[Plan]:
    """Expand a BYOE plan into one or more regional plans (if regions are specified)
    by calculating network tariffs from BYOE rates, regional regulated fees, VAT rates, and regional time restrictions.
    """
    if not plan.is_byoe or not plan.byoe:
        return [plan]

    target_regions = plan.regions or [plan.country_code or "PT"]
    expanded_plans: list[Plan] = []

    for region in target_regions:
        regional_plan = plan.model_copy(deep=True)
        regional_plan.country_code = region
        regional_plan.regions = None
        _expand_single_byoe_plan(
            plan=regional_plan,
            regulated_fees_list=regulated_fees_list,
            time_restrictions_list=time_restrictions_list,
            reference_date=reference_date,
            country_code=region,
            vat_rates_list=vat_rates_list,
        )
        expanded_plans.append(regional_plan)

    return expanded_plans


def expand_byoe_plan(
    plan: Plan,
    regulated_fees_list: list[RegulatedFees],
    time_restrictions_list: list[TariffCycleSchedule] | None = None,
    reference_date: str | None = None,
    vat_rates_list: list[VatRate] | None = None,
) -> Plan:
    """Expand a single BYOE plan (or first region if multiple regions specified)."""
    return expand_byoe_plans(
        plan=plan,
        regulated_fees_list=regulated_fees_list,
        time_restrictions_list=time_restrictions_list,
        reference_date=reference_date,
        vat_rates_list=vat_rates_list,
    )[0]


