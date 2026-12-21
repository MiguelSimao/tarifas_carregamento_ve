"""Lean-plan inheritance and post-expansion plan merging."""

from __future__ import annotations

from .byoe_generator import _merge_contiguous_tariffs
from .model import Network, Plan, Tariff

_STATIC_PLAN_FIELDS = (
    "country_code",
    "display_name",
    "payment_methods",
    "includes_vat",
    "vat",
    "contract_conditions",
    "notes",
    "cost",
    "months",
    "period",
    "excluded_periods",
)

_STATIC_BYOE_FIELDS = (
    "cycle",
    "schedule",
    "includes_tar",
    "includes_iec",
    "includes_egme",
    "activation_fee",
    "opc_commission_pct",
    "renewable_energy",
)

_STATIC_NETWORK_FIELDS = (
    "display_name",
    "discount",
    "included_cpos",
    "excluded_cpos",
    "included_locations",
    "excluded_locations",
)


def inherit_lean_plans(plans: list[Plan]) -> list[Plan]:
    """Resolve lean plans by inheriting omitted static metadata from the first plan sharing the same name.

    Rate fields on ``byoe`` (``all_day``, ``vazio``, ``cheias``, ``fora_vazio``, ``ponta``,
    ``rates_by_voltage``) are never inherited. Explicit differing values for static fields
    raise a ``ValueError``.
    """
    base_by_name: dict[str, Plan] = {}
    resolved: list[Plan] = []

    for plan in plans:
        if plan.name not in base_by_name:
            base_by_name[plan.name] = plan
            resolved.append(plan)
            continue

        base = base_by_name[plan.name]
        merged = plan.model_copy(deep=True)

        for field in _STATIC_PLAN_FIELDS:
            base_val = getattr(base, field)
            lean_val = getattr(merged, field)
            if lean_val is None:
                if base_val is not None:
                    base_copy = base.model_copy(deep=True)
                    setattr(merged, field, getattr(base_copy, field))
            elif base_val is not None and lean_val != base_val:
                raise ValueError(
                    f"Conflict for plan '{plan.name}': field '{field}' differs "
                    f"({base_val!r} vs {lean_val!r})"
                )

        if not merged.networks and base.networks:
            merged.networks = base.model_copy(deep=True).networks

        if base.byoe is not None and merged.byoe is not None:
            base_byoe = base.byoe
            lean_byoe = merged.byoe
            lean_fields_set = plan.byoe.model_fields_set if plan.byoe is not None else set()
            base_fields_set = base.byoe.model_fields_set if base.byoe is not None else set()

            if "includes_vat" not in lean_fields_set:
                lean_byoe.includes_vat = base_byoe.includes_vat
            elif (
                "includes_vat" in base_fields_set
                and lean_byoe.includes_vat != base_byoe.includes_vat
            ):
                raise ValueError(
                    f"Conflict for plan '{plan.name}': field 'byoe.includes_vat' differs "
                    f"({base_byoe.includes_vat!r} vs {lean_byoe.includes_vat!r})"
                )

            for field in _STATIC_BYOE_FIELDS:
                base_val = getattr(base_byoe, field)
                lean_val = getattr(lean_byoe, field)
                if lean_val is None:
                    if base_val is not None:
                        setattr(lean_byoe, field, base_val)
                elif base_val is not None and lean_val != base_val:
                    raise ValueError(
                        f"Conflict for plan '{plan.name}': field 'byoe.{field}' differs "
                        f"({base_val!r} vs {lean_val!r})"
                    )

        resolved.append(merged)

    return resolved


def clamp_tariff_dates(
    tariffs: list[Tariff],
    plan_start_date: str | None,
    plan_end_date: str | None,
) -> list[Tariff]:
    """Apply ``[plan_start_date, plan_end_date]`` to undated tariffs, preserving dated ones."""
    clamped: list[Tariff] = []
    for tariff in tariffs:
        t_copy = tariff.model_copy(deep=True)
        if t_copy.start_date is None and t_copy.end_date is None:
            t_copy.start_date = plan_start_date
            t_copy.end_date = plan_end_date
        clamped.append(t_copy)

    return clamped


def _merge_date_range(plans: list[Plan]) -> tuple[str | None, str | None]:
    starts = [p.start_date for p in plans]
    ends = [p.end_date for p in plans]
    merged_start = None if any(s is None for s in starts) else min(s for s in starts if s is not None)
    merged_end = None if any(e is None for e in ends) else max(e for e in ends if e is not None)
    return merged_start, merged_end


def merge_expanded_plans(plans: list[Plan]) -> list[Plan]:
    """Merge expanded single-region plans sharing the same ``(name, country_code)``.

    Single-entry groups are returned unchanged. Multi-entry groups clamp each plan's
    tariffs to its ``[start_date, end_date]`` window, merge networks by ``network_id``,
    and collapse contiguous identical tariffs.
    """
    grouped: dict[tuple[str, str | None], list[Plan]] = {}
    for plan in plans:
        key = (plan.name, plan.country_code)
        grouped.setdefault(key, []).append(plan)

    merged_plans: list[Plan] = []
    for (plan_name, country_code), group in grouped.items():
        if len(group) == 1:
            merged_plans.append(group[0])
            continue

        base = group[0].model_copy(deep=True)
        for other in group[1:]:
            for field in _STATIC_PLAN_FIELDS:
                if field == "country_code":
                    continue
                base_val = getattr(base, field)
                other_val = getattr(other, field)
                if base_val is None and other_val is not None:
                    setattr(base, field, other.model_copy(deep=True).__getattribute__(field))
                elif base_val is not None and other_val is not None and base_val != other_val:
                    raise ValueError(
                        f"Conflict merging plan '{plan_name}' ({country_code}): "
                        f"field '{field}' differs ({base_val!r} vs {other_val!r})"
                    )

        merged_networks_by_id: dict[str, Network] = {}
        for plan in group:
            for net in plan.networks:
                clamped_tariffs = clamp_tariff_dates(net.tariffs, plan.start_date, plan.end_date)
                if net.network_id not in merged_networks_by_id:
                    net_copy = net.model_copy(deep=True)
                    net_copy.tariffs = clamped_tariffs
                    merged_networks_by_id[net.network_id] = net_copy
                else:
                    existing_net = merged_networks_by_id[net.network_id]
                    for field in _STATIC_NETWORK_FIELDS:
                        ex_val = getattr(existing_net, field)
                        new_val = getattr(net, field)
                        if ex_val is None and new_val is not None:
                            setattr(existing_net, field, getattr(net.model_copy(deep=True), field))
                        elif ex_val is not None and new_val is not None and ex_val != new_val:
                            raise ValueError(
                                f"Conflict merging network '{net.network_id}' in plan '{plan_name}' "
                                f"({country_code}): field '{field}' differs ({ex_val!r} vs {new_val!r})"
                            )
                    existing_net.tariffs.extend(clamped_tariffs)

        for net in merged_networks_by_id.values():
            net.tariffs = _merge_contiguous_tariffs(net.tariffs)

        base.networks = list(merged_networks_by_id.values())
        base.start_date, base.end_date = _merge_date_range(group)
        merged_plans.append(base)

    return merged_plans
