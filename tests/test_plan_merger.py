import pytest

from tariffs.legacy.byoe_exporter import _select_active_pt_plan
from tariffs.model import (
    ByoeConfig,
    DimensionType,
    MobieFeeType,
    Network,
    PaymentMethod,
    Plan,
    Tariff,
)
from tariffs.plan_merger import (
    clamp_tariff_dates,
    inherit_lean_plans,
    merge_expanded_plans,
)
from tariffs.regulated_fees import TariffSchedule


def _make_base_plan() -> Plan:
    return Plan(
        name="CEME",
        country_code="PT",
        regions=["PT", "PT::RAA", "PT::RAM"],
        start_date="2026-07-01",
        end_date="2027-01-15",
        byoe=ByoeConfig(
            schedule=TariffSchedule.BIHORARIO,
            cycle="diario",
            includes_vat=True,
            includes_egme=False,
            includes_iec=False,
            includes_tar=False,
            renewable_energy=True,
            activation_fee=0.0,
            vazio=0.12,
            fora_vazio=0.12,
        ),
        payment_methods=[PaymentMethod.RFID_CARD, PaymentMethod.APP],
        networks=[Network(network_id="MOBIE")],
    )


def test_inherit_lean_plans_copies_static_metadata_and_keeps_rates():
    base = _make_base_plan()
    lean_pt = Plan(
        name="CEME",
        regions=["PT"],
        start_date="2027-01-16",
        byoe=ByoeConfig(vazio=0.135, fora_vazio=0.135),
    )

    resolved = inherit_lean_plans([base, lean_pt])
    assert len(resolved) == 2

    r_lean = resolved[1]
    assert r_lean.country_code == "PT"
    assert r_lean.payment_methods == [PaymentMethod.RFID_CARD, PaymentMethod.APP]
    assert len(r_lean.networks) == 1
    assert r_lean.networks[0].network_id == "MOBIE"
    assert r_lean.byoe is not None
    assert r_lean.byoe.schedule == TariffSchedule.BIHORARIO
    assert r_lean.byoe.cycle == "diario"
    assert r_lean.byoe.includes_vat is True
    assert r_lean.byoe.includes_egme is False
    assert r_lean.byoe.renewable_energy is True
    assert r_lean.byoe.vazio == 0.135
    assert r_lean.byoe.fora_vazio == 0.135


def test_inherit_lean_plans_conflict_on_explicit_static_field():
    base = _make_base_plan()
    conflicting = Plan(
        name="CEME",
        regions=["PT"],
        start_date="2027-01-16",
        payment_methods=[PaymentMethod.APP],
        byoe=ByoeConfig(vazio=0.135, fora_vazio=0.135),
    )
    with pytest.raises(ValueError, match="payment_methods"):
        inherit_lean_plans([base, conflicting])


def test_inherit_lean_plans_conflict_on_explicit_includes_vat():
    base = _make_base_plan()
    conflicting = Plan(
        name="CEME",
        regions=["PT"],
        start_date="2027-01-16",
        byoe=ByoeConfig(includes_vat=False, vazio=0.135, fora_vazio=0.135),
    )
    with pytest.raises(ValueError, match="byoe.includes_vat"):
        inherit_lean_plans([base, conflicting])


def test_clamp_tariff_dates():
    tariffs = [
        Tariff(price=0.12, unit=DimensionType.ENERGY, mobie_fee_type=MobieFeeType.CEME),
        Tariff(
            price=0.001,
            unit=DimensionType.ENERGY,
            mobie_fee_type=MobieFeeType.IEC,
            start_date="2026-01-01",
            end_date="2026-12-31",
        ),
        Tariff(
            price=0.002,
            unit=DimensionType.ENERGY,
            mobie_fee_type=MobieFeeType.IEC,
            start_date="2027-01-01",
            end_date=None,
        ),
        Tariff(
            price=0.009,
            unit=DimensionType.ENERGY,
            mobie_fee_type=MobieFeeType.IEC,
            start_date="2025-01-01",
            end_date="2025-12-31",
        ),
    ]
    clamped = clamp_tariff_dates(tariffs, "2026-07-01", "2027-01-15")
    assert len(clamped) == 4
    assert (clamped[0].start_date, clamped[0].end_date) == ("2026-07-01", "2027-01-15")
    assert (clamped[1].start_date, clamped[1].end_date) == ("2026-01-01", "2026-12-31")
    assert (clamped[2].start_date, clamped[2].end_date) == ("2027-01-01", None)
    assert (clamped[3].start_date, clamped[3].end_date) == ("2025-01-01", "2025-12-31")


def test_merge_expanded_plans_clamps_and_collapses_contiguous_tariffs():
    p2026 = Plan(
        name="CEME",
        country_code="PT",
        start_date="2026-07-01",
        end_date="2027-01-15",
        payment_methods=[PaymentMethod.APP],
        byoe=ByoeConfig(schedule=TariffSchedule.BIHORARIO, cycle="diario"),
        networks=[
            Network(
                network_id="MOBIE",
                tariffs=[
                    Tariff(
                        price=0.12,
                        unit=DimensionType.ENERGY,
                        mobie_fee_type=MobieFeeType.CEME,
                    ),
                    Tariff(
                        price=0.001,
                        unit=DimensionType.ENERGY,
                        mobie_fee_type=MobieFeeType.IEC,
                        start_date="2027-01-01",
                        end_date=None,
                    ),
                ],
            )
        ],
    )
    p2027 = Plan(
        name="CEME",
        country_code="PT",
        start_date="2027-01-16",
        end_date=None,
        payment_methods=[PaymentMethod.APP],
        byoe=ByoeConfig(schedule=TariffSchedule.BIHORARIO, cycle="diario"),
        networks=[
            Network(
                network_id="MOBIE",
                tariffs=[
                    Tariff(
                        price=0.135,
                        unit=DimensionType.ENERGY,
                        mobie_fee_type=MobieFeeType.CEME,
                    ),
                    Tariff(
                        price=0.001,
                        unit=DimensionType.ENERGY,
                        mobie_fee_type=MobieFeeType.IEC,
                        start_date="2027-01-01",
                        end_date=None,
                    ),
                ],
            )
        ],
    )

    merged = merge_expanded_plans([p2026, p2027])
    assert len(merged) == 1
    m = merged[0]
    assert m.start_date == "2026-07-01"
    assert m.end_date is None

    tariffs = m.networks[0].tariffs
    ceme = [t for t in tariffs if t.mobie_fee_type == MobieFeeType.CEME]
    iec = [t for t in tariffs if t.mobie_fee_type == MobieFeeType.IEC]

    assert [(t.price, t.start_date, t.end_date) for t in ceme] == [
        (0.12, "2026-07-01", "2027-01-15"),
        (0.135, "2027-01-16", None),
    ]
    assert [(t.price, t.start_date, t.end_date) for t in iec] == [
        (0.001, "2027-01-01", None),
    ]


def test_select_active_pt_plan_respects_date_and_region():
    p2026 = Plan(
        name="CEME",
        regions=["PT", "PT::RAA", "PT::RAM"],
        start_date="2026-07-01",
        end_date="2027-01-15",
        byoe=ByoeConfig(vazio=0.12, fora_vazio=0.12),
    )
    p2027_pt = Plan(
        name="CEME",
        regions=["PT"],
        start_date="2027-01-16",
        byoe=ByoeConfig(vazio=0.135, fora_vazio=0.135),
    )
    p2027_islands = Plan(
        name="CEME",
        regions=["PT::RAA", "PT::RAM"],
        start_date="2027-01-16",
        byoe=ByoeConfig(vazio=0.175, fora_vazio=0.175),
    )

    assert _select_active_pt_plan([p2026, p2027_pt, p2027_islands], "2026-12-21") is p2026
    assert _select_active_pt_plan([p2026, p2027_pt, p2027_islands], "2027-01-16") is p2027_pt


def test_inherit_and_merge_preserves_excluded_periods():
    p1 = Plan(
        name="CEME Casa",
        country_code="PT",
        start_date="2026-07-01",
        end_date="2026-12-31",
        excluded_periods=[{"start_date": "2026-12-21", "end_date": "2026-12-31"}],
        byoe=ByoeConfig(schedule="1H", all_day=0.2142),
        networks=[Network(network_id="MOBIE")],
    )
    p2 = Plan(
        name="CEME Casa",
        start_date="2027-01-01",
        byoe=ByoeConfig(all_day=0.2341),
    )

    resolved = inherit_lean_plans([p1, p2])
    assert resolved[1].excluded_periods == resolved[0].excluded_periods

    merged = merge_expanded_plans(resolved)
    assert len(merged) == 1
    assert merged[0].start_date == "2026-07-01"
    assert merged[0].end_date is None
    assert merged[0].excluded_periods is not None
    assert merged[0].excluded_periods[0].start_date == "2026-12-21"
    assert merged[0].excluded_periods[0].end_date == "2026-12-31"
