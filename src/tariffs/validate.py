import argparse
import glob
import os
import sys

from .validation.tariffs import (
    STALE_CHECK_DAYS,
)
from .validation.tariffs import (
    collect_tariff_warnings as _collect_tariff_warnings,
)
from .validation.tariffs import (
    cross_validate_tariff_doc as _cross_validate_tariff_doc,
)
from .validation.tariffs import (
    validate_file as _validate_file,
)

__all__ = [
    "STALE_CHECK_DAYS",
    "_collect_tariff_warnings",
    "_cross_validate_tariff_doc",
    "_validate_file",
    "main",
]


def main():
    parser = argparse.ArgumentParser(description="Validate tariff YAML files.")
    parser.add_argument(
        "paths",
        nargs="*",
        default=[os.path.join("data")],
        help="Files or directories to validate (default: data/)",
    )
    args = parser.parse_args()

    files_to_validate = set()
    for path in args.paths:
        if os.path.isfile(path):
            if path.endswith((".yaml", ".yml")):
                files_to_validate.add(path)
        elif os.path.isdir(path):
            tariffs_path = os.path.join(path, "**", "*.yaml")
            for f in glob.glob(tariffs_path, recursive=True):
                files_to_validate.add(f)

    # Exclude template.yaml from validation as it's a structural reference
    files = sorted(
        [f for f in files_to_validate if "template.yaml" not in os.path.basename(f)]
    )

    if not files:
        print("No YAML files found to validate.")
        return

    errors = False
    for file_path in files:
        if not _validate_file(file_path):
            errors = True

    if errors:
        print("\nSome files failed validation.")
        sys.exit(1)
    else:
        print("\nAll files passed validation successfully.")


if __name__ == "__main__":
    main()
