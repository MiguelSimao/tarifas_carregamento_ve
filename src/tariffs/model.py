from __future__ import annotations

import datetime
from enum import Enum
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field, field_validator, model_validator

from .regulated_fees import (
    RegulatedFees,
    TariffPeriod,
    TariffSchedule,
    TimeRestriction,
    VatRate,
)


class MobieVoltageLevel(str, Enum):
    BT = "BT"
    MT = "MT"
    BTE = "BTE"
    BTN = "BTN"
    AT = "AT"
    MAT = "MAT"


class MobieFeeType(str, Enum):
    CEME = "CEME"
    EGME = "EGME"
    TAR = "TAR"
    IEC = "IEC"
    CPO_TOTAL = "CPO_TOTAL"
    CEME_TOTAL = "CEME_TOTAL"
    TOTAL = "TOTAL"


class DimensionType(str, Enum):
    ENERGY = "energy"
    TIME = "time"
    FLAT = "flat"
    PARKING = "parking"


class PaymentMethod(str, Enum):
    ADHOC = "ADHOC"
    ADHOC_BANK_CARD = "ADHOC_BANK_CARD"
    RFID_CARD = "RFID_CARD"
    APP = "APP"


class ContractCondition(str, Enum):
    ENERGY_AT_HOME = "ENERGY_AT_HOME"
    PARTNERSHIP = "PARTNERSHIP"
    APP_ACTIVATION = "APP_ACTIVATION"
    CARD_ACTIVATION = "CARD_ACTIVATION"
    LOYALTY_PROGRAM = "LOYALTY_PROGRAM"


class AppType(str, Enum):
    WEB = "web"
    ANDROID = "android"
    IOS = "ios"


class AppUrl(BaseModel):
    web: str | None = None
    android: str | None = None
    ios: str | None = None

    @model_validator(mode="before")
    @classmethod
    def parse_str_or_dict(cls, value):
        if isinstance(value, str):
            return {"web": value}
        return value


class AppId(BaseModel):
    android: str | None = None
    ios: str | None = None


class DisplayText(BaseModel):
    language: str
    text: str


class TariffTier(BaseModel):
    min: float | None = None
    max: float | None = None
    min_power_avg: float | None = Field(
        default=None,
        description="Minimum observed/average session power in kW",
    )
    max_power_avg: float | None = Field(
        default=None,
        description="Maximum observed/average session power in kW",
    )
    price: float
    unit: DimensionType | None = None
    start_after: float | None = Field(
        default=None,
        description="Threshold offset / grace period in minutes before the fee applies",
    )

    @model_validator(mode="after")
    def validate_power_bounds(self) -> "TariffTier":
        has_nominal = self.min is not None or self.max is not None
        has_avg = self.min_power_avg is not None or self.max_power_avg is not None
        if has_nominal and has_avg:
            raise ValueError(
                'Cannot specify both "min"/"max" and "min_power_avg"/"max_power_avg" in a tariff tier'
            )
        return self


class Tariff(BaseModel):
    type: Literal["AC", "DC"] | None = None
    price: float | None = None
    unit: DimensionType = DimensionType.ENERGY
    mobie_fee_type: MobieFeeType | None = None
    mobie_voltage_level: MobieVoltageLevel | None = None
    min: float | None = None
    max: float | None = None
    min_power_avg: float | None = Field(
        default=None,
        description="Minimum observed/average session power in kW",
    )
    max_power_avg: float | None = Field(
        default=None,
        description="Maximum observed/average session power in kW",
    )
    start_after: float | None = Field(
        default=None,
        description="Threshold offset / grace period in minutes before the fee applies",
    )
    tiers: list[TariffTier] | None = None
    time_restrictions: list[TimeRestriction] | None = None
    tou_period: TariffPeriod | None = None
    start_date: str | None = None
    end_date: str | None = None
    byoe: bool | None = Field(
        default=None,
        description="Placeholder indicator for BYOE tariff expansion",
    )

    @property
    def is_byoe_placeholder(self) -> bool:
        return bool(self.byoe)

    @field_validator("tou_period", mode="before")
    @classmethod
    def parse_tou_period(cls, v):
        if isinstance(v, str):
            return v.lower()
        return v

    @model_validator(mode="after")
    def validate_and_propagate_tariff(self) -> "Tariff":
        if not self.is_byoe_placeholder and self.price is None and self.tiers is None:
            raise ValueError('Either "price" or "tiers" must be provided in a tariff')
        if self.price is not None and self.tiers is not None:
            raise ValueError('Cannot specify both "price" and "tiers" in a tariff')

        has_nominal = self.min is not None or self.max is not None
        has_avg = self.min_power_avg is not None or self.max_power_avg is not None
        if has_nominal and has_avg:
            raise ValueError(
                'Cannot specify both "min"/"max" and "min_power_avg"/"max_power_avg" in a tariff'
            )

        if self.tiers:
            for tier in self.tiers:
                tier_has_nominal = tier.min is not None or tier.max is not None
                tier_has_avg = (
                    tier.min_power_avg is not None or tier.max_power_avg is not None
                )
                if (has_nominal and tier_has_avg) or (has_avg and tier_has_nominal):
                    raise ValueError(
                        'Cannot mix "min"/"max" and "min_power_avg"/"max_power_avg" between a tariff and its tiers'
                    )
                if tier.unit is None:
                    tier.unit = self.unit
                if tier.start_after is None and self.start_after is not None:
                    tier.start_after = self.start_after
            if self.start_after is not None:
                self.start_after = None
        return self


class Discount(BaseModel):
    percentage: float | None = Field(
        default=None,
        description="Percentage discount as a decimal (e.g. 0.20 for 20%)",
    )
    flat: float | None = Field(
        default=None,
        description="Flat discount amount per kWh (e.g. 0.02 for 0.02 €/kWh)",
    )
    cashback: bool = Field(
        default=False,
        description="True if refunded as cashback/credit; False if applied directly to price",
    )
    applies_to: MobieFeeType | None = Field(
        default=MobieFeeType.CEME,
        validation_alias=AliasChoices("applies_to", "applied_to"),
        description="Mobi.E fee component the discount applies to (e.g. CEME, TAR, EGME, IEC, CPO_TOTAL, CEME_TOTAL, TOTAL). Defaults to CEME.",
    )

    @model_validator(mode="before")
    @classmethod
    def parse_number_or_dict(cls, value):
        if isinstance(value, (int, float)):
            return {"percentage": float(value)}
        return value

    @property
    def effective_percentage(self) -> float | None:
        """Calculate effective percentage discount rate. For cashback, effective rate is x / (1 + x)."""
        if self.percentage is None:
            return None
        if self.cashback:
            return self.percentage / (1.0 + self.percentage)
        return self.percentage

    @model_validator(mode="after")
    def validate_discount_values(self) -> "Discount":
        if self.percentage is None and self.flat is None:
            raise ValueError(
                'Either "percentage" or "flat" must be specified for a discount.'
            )
        if self.percentage is not None and self.flat is not None:
            raise ValueError(
                'Cannot specify both "percentage" and "flat" in the same discount.'
            )
        return self


class Network(BaseModel):
    network_id: str
    display_name: str | None = None
    discount: Discount | None = Field(
        default=None,
        description="Discount/cashback configuration for the network",
    )
    included_cpos: list[str] | None = None
    excluded_cpos: list[str] | None = None
    included_locations: list[str] | None = None
    excluded_locations: list[str] | None = None
    tariffs: list[Tariff] = Field(default_factory=list)


class ByoeVoltageRates(BaseModel):
    all_day: float | None = None
    vazio: float | None = None
    cheias: float | None = None
    fora_vazio: float | None = None
    ponta: float | None = None


def _normalize_tou_rates(
    schedule: TariffSchedule | None, obj: ByoeVoltageRates | "ByoeConfig"
) -> None:
    if schedule == TariffSchedule.BIHORARIO:
        if obj.ponta is not None:
            raise ValueError("Schedule '2H' does not support 'ponta' rate.")
        if obj.cheias is not None:
            if obj.fora_vazio is None:
                obj.fora_vazio = obj.cheias
            obj.cheias = None
    elif schedule == TariffSchedule.SIMPLES:
        if obj.ponta is not None:
            raise ValueError("Schedule '1H' does not support 'ponta' rate.")
        if obj.vazio is not None and obj.cheias is not None and obj.vazio != obj.cheias:
            raise ValueError("Schedule '1H' requires a single rate (use 'all_day').")
        if obj.all_day is None:
            if obj.fora_vazio is not None:
                obj.all_day = obj.fora_vazio
            elif obj.cheias is not None:
                obj.all_day = obj.cheias
            elif obj.vazio is not None:
                obj.all_day = obj.vazio
        obj.cheias = None
        obj.vazio = None
        obj.fora_vazio = None


class ByoeConfig(BaseModel):
    start_date: str | None = Field(
        default=None,
        deprecated=True,
        description="Deprecated: use Plan.start_date instead",
    )
    cycle: Literal["diario", "semanal"] | None = None
    schedule: TariffSchedule | None = Field(
        default=None,
        description="Tariff schedule, e.g. '2H' (Bi-horário), '3H' (Tri-horário)",
    )
    includes_vat: bool = Field(
        default=False,
        validation_alias=AliasChoices("includes_vat", "vat_included"),
        description="Whether VAT (IVA) is included in the BYOE rates",
    )
    includes_tar: bool | None = None
    includes_iec: bool | None = None
    includes_egme: bool | None = None
    activation_fee: float | None = None
    opc_commission_pct: float | None = None
    renewable_energy: bool | None = None

    # TOU / single rate prices (global across voltage levels)
    all_day: float | None = None
    vazio: float | None = None
    cheias: float | None = None
    fora_vazio: float | None = None
    ponta: float | None = None

    # TOU / single rate prices split by voltage level (e.g. BT, MT)
    rates_by_voltage: dict[MobieVoltageLevel, ByoeVoltageRates] | None = Field(
        default=None,
        validation_alias=AliasChoices("rates_by_voltage", "rates"),
        description="Energy rates split by voltage level (e.g. BT, MT)",
    )

    @property
    def rates(self) -> dict[MobieVoltageLevel, ByoeVoltageRates] | None:
        return self.rates_by_voltage

    @property
    def has_rates(self) -> bool:
        return (
            self.all_day is not None
            or self.vazio is not None
            or self.cheias is not None
            or self.fora_vazio is not None
            or self.ponta is not None
            or bool(self.rates_by_voltage)
        )

    @field_validator("rates_by_voltage", mode="before")
    @classmethod
    def parse_rates_by_voltage(cls, v):
        if isinstance(v, dict):
            return {
                (k.upper() if isinstance(k, str) else k): val for k, val in v.items()
            }
        return v

    @model_validator(mode="after")
    def validate_byoe_rates(self) -> "ByoeConfig":
        has_flat_rates = (
            self.all_day is not None
            or self.vazio is not None
            or self.cheias is not None
            or self.fora_vazio is not None
            or self.ponta is not None
        )
        if self.rates_by_voltage and has_flat_rates:
            raise ValueError(
                "Cannot specify both top-level rates and 'rates_by_voltage'/'rates' in ByoeConfig."
            )

        if self.rates_by_voltage:
            for rate_item in self.rates_by_voltage.values():
                _normalize_tou_rates(self.schedule, rate_item)
        else:
            _normalize_tou_rates(self.schedule, self)

        return self


class Source(BaseModel):
    urls: list[str] | None = Field(
        default=None,
        validation_alias=AliasChoices("urls", "url"),
        description="Direct links to the information source (not necessarily the provider URL)",
    )
    last_checked: str | None = Field(
        default=None,
        description="Last time the source was checked for changes",
    )
    last_updated: str | None = Field(
        default=None,
        description="Last time changes from the source were implemented",
    )
    notes: str | None = Field(
        default=None,
        description="General purpose notes about the source",
    )

    @field_validator("urls", mode="before")
    @classmethod
    def parse_urls(cls, v):
        if isinstance(v, str):
            return [v]
        return v

    @field_validator("last_checked", "last_updated", mode="before")
    @classmethod
    def parse_date_str(cls, v):
        if v is not None and not isinstance(v, str):
            return v.isoformat() if hasattr(v, "isoformat") else str(v)
        return v


class ExcludedPeriod(BaseModel):
    start_date: str = Field(
        description="Inclusive start date (ISO 8601, e.g. '2026-12-21') of the excluded period",
    )
    end_date: str = Field(
        description="Inclusive end date (ISO 8601, e.g. '2026-12-31') of the excluded period",
    )

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def parse_date_str(cls, v):
        if v is not None and not isinstance(v, str):
            return v.isoformat() if hasattr(v, "isoformat") else str(v)
        return v

    @model_validator(mode="after")
    def validate_date_order(self) -> "ExcludedPeriod":
        start = datetime.date.fromisoformat(self.start_date)
        end = datetime.date.fromisoformat(self.end_date)
        if start > end:
            raise ValueError(
                f"ExcludedPeriod start_date '{self.start_date}' must not be after end_date '{self.end_date}'."
            )
        return self


class Plan(BaseModel):
    name: str
    display_name: list[DisplayText] | None = Field(
        default=None,
        description="Display name for the plan in various languages",
    )
    publish: bool = Field(
        default=True,
        description="Whether this plan should be published and included in compilation",
    )
    country_code: str | None = None
    regions: list[str] | None = Field(
        default=None,
        validation_alias=AliasChoices("regions", "applicable_regions"),
        description="List of regional country codes where this plan is applicable (e.g. ['PT', 'PT::RAA', 'PT::RAM'])",
    )
    start_date: str | None = None
    end_date: str | None = None
    excluded_periods: list[ExcludedPeriod] | None = Field(
        default=None,
        description="Date ranges during which this plan is excluded/superseded (e.g. during a promotional period)",
    )
    cost: float | None = None
    months: int | None = None
    period: str | None = None
    payment_methods: list[PaymentMethod] | None = None
    includes_vat: bool | None = Field(
        default=None,
        validation_alias=AliasChoices("includes_vat", "vat_included"),
        description="Whether VAT (IVA) is included in the plan prices",
    )
    vat: float | None = Field(
        default=None,
        validation_alias=AliasChoices("vat", "vat_rate"),
        description="Applicable VAT rate for the plan and region (e.g. 0.23 for 23%, 0.16 for 16%, 0.22 for 22%)",
    )
    contract_conditions: list[ContractCondition] | None = Field(
        default=None,
        validation_alias=AliasChoices("contract_conditions", "conditions"),
        description="Collection of contract conditions required for the plan",
    )
    notes: list[DisplayText] | None = Field(
        default=None,
        description="Collection of notes for the plan in various languages",
    )
    byoe: ByoeConfig | None = Field(
        default=None,
        description="BYOE (CEME) specifics. If omitted or null, the plan is treated as a standard plan.",
    )
    networks: list[Network] = Field(default_factory=list)

    @property
    def is_byoe(self) -> bool:
        return self.byoe is not None

    @field_validator("byoe", mode="before")
    @classmethod
    def parse_byoe(cls, v):
        if isinstance(v, bool):
            return {} if v else None
        return v

    @field_validator("notes", "display_name", mode="before")
    @classmethod
    def parse_display_text(cls, v):
        if isinstance(v, str):
            return [{"language": "pt", "text": v}]
        if isinstance(v, dict):
            return [v]
        return v

    @model_validator(mode="after")
    def validate_plan_tariffs(self) -> "Plan":
        if not self.is_byoe:
            for network in self.networks or []:
                for tariff in network.tariffs or []:
                    if tariff.mobie_fee_type is not None:
                        raise ValueError(
                            f"Plan '{self.name}' is not a BYOE plan, but defines tariff with mobie_fee_type '{tariff.mobie_fee_type.value if hasattr(tariff.mobie_fee_type, 'value') else tariff.mobie_fee_type}'."
                        )
                    if tariff.is_byoe_placeholder:
                        raise ValueError(
                            f"Plan '{self.name}' is not a BYOE plan, but defines tariff with byoe placeholder."
                        )
        schedule = self.byoe.schedule if self.byoe else None
        if schedule == TariffSchedule.BIHORARIO:
            for network in self.networks or []:
                for tariff in network.tariffs or []:
                    if tariff.tou_period is not None:
                        if tariff.tou_period == TariffPeriod.CHEIAS:
                            tariff.tou_period = TariffPeriod.FORA_VAZIO
                        elif tariff.tou_period not in (
                            TariffPeriod.VAZIO,
                            TariffPeriod.FORA_VAZIO,
                        ):
                            raise ValueError(
                                f"Invalid tou_period '{tariff.tou_period.value}' for schedule '2H'. "
                                f"Allowed periods are '{TariffPeriod.VAZIO.value}' and '{TariffPeriod.FORA_VAZIO.value}' "
                                f"(or '{TariffPeriod.CHEIAS.value}' mapped to '{TariffPeriod.FORA_VAZIO.value}')."
                            )
        return self


class Provider(BaseModel):
    name: str
    publish: bool = Field(
        default=True,
        description="Whether this provider should be published and included in compilation",
    )
    url: str | None = Field(default=None, description="The provider's main URL")
    app_url: AppUrl | None = Field(
        default=None,
        validation_alias=AliasChoices("app_url", "app_urls"),
        description="Provider application URLs (web, android, ios)",
    )
    app_id: AppId | None = Field(
        default=None,
        validation_alias=AliasChoices("app_id", "app_ids"),
        description="Provider application IDs (android, ios)",
    )
    adhoc_url_whitelist: list[str] | None = None
    updated_at: str | None = Field(
        default=None,
        deprecated=True,
        description="Deprecated: use Provider.source.last_updated instead",
    )
    source: Source | None = Field(
        default=None,
        description="Data source metadata for this provider",
    )
    plans: list[Plan]

    @model_validator(mode="after")
    def autofill_app_url(self) -> "Provider":
        if self.app_id:
            android_url = (
                f"https://play.google.com/store/apps/details?id={self.app_id.android}"
                if self.app_id.android
                else None
            )
            ios_url = None
            if self.app_id.ios:
                ios_id = (
                    self.app_id.ios
                    if self.app_id.ios.startswith("id")
                    else f"id{self.app_id.ios}"
                )
                ios_url = f"https://apps.apple.com/app/{ios_id}"

            if android_url or ios_url:
                if self.app_url is None:
                    self.app_url = AppUrl(android=android_url, ios=ios_url)
                else:
                    if self.app_url.android is None and android_url:
                        self.app_url.android = android_url
                    if self.app_url.ios is None and ios_url:
                        self.app_url.ios = ios_url
        return self


class TariffDocument(BaseModel):
    schema_version: str = "2.0"
    providers: list[Provider]
    regulated_fees: list[RegulatedFees] | None = None
    vat_rates: list[VatRate] | None = None


class Connector(BaseModel):
    id: str
    type: Literal["AC", "DC"]
    max_power_kw: float


class Location(BaseModel):
    id: str
    cpo_name: str
    network_name: str = "MOBIE"
    connectors: list[Connector]
