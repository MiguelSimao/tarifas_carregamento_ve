import argparse
import datetime
import glob
import os
import sys

import yaml

from .byoe_generator import expand_byoe_plans, find_matching_vat_rate
from .legacy.compile import DEFAULT_LEGACY_CSV_OUTPUT_PATH, compile_legacy_ceme_csv
from .model import Plan, Provider, Source, TariffDocument
from .plan_merger import inherit_lean_plans, merge_expanded_plans
from .regulated_fees import (
    RegulatedFeesDocument,
    TimeRestrictionsDocument,
    VatRatesDocument,
)
from .validation.tariffs import cross_validate_tariff_doc as _cross_validate_tariff_doc
from .validation.urls import check_provider_urls

DEFAULT_OUTPUT_PATH = os.path.join("data", "tariffs_main.json")


def main():
    parser = argparse.ArgumentParser(
        description="Compile multiple tariff YAML files into a master JSON file."
    )
    parser.add_argument(
        "-i",
        "--input",
        nargs="*",
        default=[os.path.join("data")],
        help="Files or directories to compile (default: data/)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=DEFAULT_OUTPUT_PATH,
        help=f"Path for the output master JSON file (default: {DEFAULT_OUTPUT_PATH})",
    )
    parser.add_argument(
        "--legacy-csv-output",
        default=DEFAULT_LEGACY_CSV_OUTPUT_PATH,
        help=f"Path for the output legacy CEME CSV file (default: {DEFAULT_LEGACY_CSV_OUTPUT_PATH})",
    )
    parser.add_argument(
        "--no-legacy-csv",
        action="store_true",
        help="Disable legacy CEME CSV export",
    )
    parser.add_argument(
        "--no-check-urls",
        action="store_true",
        help="Skip HTTP reachability checks for provider URLs",
    )
    args = parser.parse_args()

    files_to_compile = set()
    for path in args.input:
        if os.path.isfile(path):
            if path.endswith((".yaml", ".yml")):
                files_to_compile.add(path)
        elif os.path.isdir(path):
            tariffs_path = os.path.join(path, "**", "*.yaml")
            for f in glob.glob(tariffs_path, recursive=True):
                files_to_compile.add(f)

    # Exclude template.yaml from compilation as it's a structural reference
    files = sorted(
        [f for f in files_to_compile if "template.yaml" not in os.path.basename(f)]
    )

    if not files:
        print("No YAML files found to compile.")
        sys.exit(1)

    raw_providers = []
    master_regulated_fees = []
    master_vat_rates = []
    master_time_restrictions = []
    errors = False

    for file_path in files:
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)

            if not isinstance(data, dict):
                raise ValueError("YAML content must be a dictionary")

            if "regulated_fees" in data:
                fees_doc = RegulatedFeesDocument.model_validate(data)
                master_regulated_fees.extend(fees_doc.regulated_fees)
            elif "vat_rates" in data:
                vat_doc = VatRatesDocument.model_validate(data)
                master_vat_rates.extend(vat_doc.vat_rates)
            elif "time_restrictions_definitions" in data or "time_restrictions" in data:
                tr_doc = TimeRestrictionsDocument.model_validate(data)
                master_time_restrictions.extend(tr_doc.time_restrictions_definitions)
            else:
                doc = TariffDocument.model_validate(data)
                _cross_validate_tariff_doc(doc, file_path)
                for prov in doc.providers:
                    raw_providers.append((file_path, prov))

            print(f"[OK] Read {file_path}")
        except Exception as e:
            print(f"[ERROR] Failed to process {file_path}: {e}")
            errors = True

    if errors:
        print("\nCompilation aborted due to validation or parsing errors.")
        sys.exit(1)

    # Merge providers by name across files and check for metadata conflicts
    merged_providers_dict = {}
    provider_sources = {}

    for file_path, prov in raw_providers:
        name = prov.name
        published_plans = [p for p in prov.plans if p.publish]

        if name not in merged_providers_dict:
            merged_providers_dict[name] = Provider(
                name=prov.name,
                publish=prov.publish,
                url=prov.url,
                app_url=prov.app_url,
                app_id=prov.app_id,
                adhoc_url_whitelist=prov.adhoc_url_whitelist,
                updated_at=prov.updated_at,
                source=prov.source,
                plans=published_plans,
            )
            provider_sources[name] = [file_path]
        else:
            existing = merged_providers_dict[name]
            sources = provider_sources[name]

            if not prov.publish:
                existing.publish = False

            if prov.source is not None and existing.source is None:
                existing.source = prov.source

            # Check url conflict
            if prov.url is not None:
                if existing.url is not None and existing.url != prov.url:
                    print(
                        f"[ERROR] Conflict for provider '{name}': field 'url' differs "
                        f"between '{sources[0]}' ({existing.url}) and '{file_path}' ({prov.url})"
                    )
                    errors = True
                elif existing.url is None:
                    existing.url = prov.url

            # Check app_url conflict
            if prov.app_url is not None:
                if existing.app_url is not None and existing.app_url != prov.app_url:
                    print(
                        f"[ERROR] Conflict for provider '{name}': field 'app_url' differs "
                        f"between '{sources[0]}' ({existing.app_url}) and '{file_path}' ({prov.app_url})"
                    )
                    errors = True
                elif existing.app_url is None:
                    existing.app_url = prov.app_url

            # Check app_id conflict
            if prov.app_id is not None:
                if existing.app_id is not None and existing.app_id != prov.app_id:
                    print(
                        f"[ERROR] Conflict for provider '{name}': field 'app_id' differs "
                        f"between '{sources[0]}' ({existing.app_id}) and '{file_path}' ({prov.app_id})"
                    )
                    errors = True
                elif existing.app_id is None:
                    existing.app_id = prov.app_id

            # Check adhoc_url_whitelist conflict
            if prov.adhoc_url_whitelist is not None:
                if (
                    existing.adhoc_url_whitelist is not None
                    and existing.adhoc_url_whitelist != prov.adhoc_url_whitelist
                ):
                    print(
                        f"[ERROR] Conflict for provider '{name}': field 'adhoc_url_whitelist' differs "
                        f"between '{sources[0]}' ({existing.adhoc_url_whitelist}) and '{file_path}' ({prov.adhoc_url_whitelist})"
                    )
                    errors = True
                elif existing.adhoc_url_whitelist is None:
                    existing.adhoc_url_whitelist = prov.adhoc_url_whitelist

            # Check updated_at conflict
            if prov.updated_at is not None:
                if (
                    existing.updated_at is not None
                    and existing.updated_at != prov.updated_at
                ):
                    print(
                        f"[ERROR] Conflict for provider '{name}': field 'updated_at' differs "
                        f"between '{sources[0]}' ({existing.updated_at}) and '{file_path}' ({prov.updated_at})"
                    )
                    errors = True
                elif existing.updated_at is None:
                    existing.updated_at = prov.updated_at

            existing.plans.extend(published_plans)
            sources.append(file_path)

    if errors:
        print("\nCompilation aborted due to metadata conflicts across provider files.")
        sys.exit(1)

    master_providers = [
        prov for prov in merged_providers_dict.values()
        if prov.publish and len(prov.plans) > 0
    ]

    # Resolve lean plans (inherit omitted static metadata from the first plan with the same name)
    for prov in master_providers:
        prov.plans = inherit_lean_plans(prov.plans)

    compile_today = datetime.date.today().isoformat()

    # Export legacy CEME comparison CSV if requested
    if not args.no_legacy_csv and args.legacy_csv_output:
        compile_legacy_ceme_csv(
            providers=master_providers,
            regulated_fees=master_regulated_fees if master_regulated_fees else None,
            output_path=args.legacy_csv_output,
            reference_date=compile_today,
            vat_rates=master_vat_rates if master_vat_rates else None,
        )

    # Expand BYOE plans using master regulated fees, VAT rates, and time restrictions
    for prov in master_providers:
        expanded_plans: list[Plan] = []
        for plan in prov.plans:
            if not plan.publish:
                continue
            if plan.is_byoe and master_regulated_fees:
                regional_plans = expand_byoe_plans(
                    plan,
                    master_regulated_fees,
                    time_restrictions_list=master_time_restrictions if master_time_restrictions else None,
                    reference_date=compile_today,
                    vat_rates_list=master_vat_rates if master_vat_rates else None,
                )
                expanded_plans.extend(regional_plans)
            else:
                if plan.vat is None and master_vat_rates and plan.country_code:
                    matched_vat = find_matching_vat_rate(
                        master_vat_rates,
                        country_code=plan.country_code,
                        effective_date=compile_today,
                    )
                    if matched_vat is not None:
                        plan.vat = matched_vat.rate
                expanded_plans.append(plan)
        prov.plans = merge_expanded_plans(expanded_plans)

    # Exclude any provider that ended up with no plans after expansion
    master_providers = [prov for prov in master_providers if prov.plans]

    # Check provider URLs before stripping source.urls (warn only, continue on failure)
    if not args.no_check_urls:
        check_provider_urls(master_providers)

    # Strip non-date fields from provider source for JSON export
    for prov in master_providers:
        if prov.source is not None:
            if prov.source.last_updated is None and prov.source.last_checked is None:
                prov.source = None
            else:
                prov.source = Source(
                    last_updated=prov.source.last_updated,
                    last_checked=prov.source.last_checked,
                )

    # Create the master document
    master_doc = TariffDocument(
        providers=master_providers,
        regulated_fees=master_regulated_fees if master_regulated_fees else None,
        vat_rates=master_vat_rates if master_vat_rates else None,
    )

    # Ensure output directory exists
    output_dir = os.path.dirname(os.path.abspath(args.output))
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    # Dump the master document to JSON
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(master_doc.model_dump_json(indent=2, exclude_none=True) + "\n")

    print(f"\nSuccessfully compiled {len(files)} files into {args.output}")


if __name__ == "__main__":
    main()
