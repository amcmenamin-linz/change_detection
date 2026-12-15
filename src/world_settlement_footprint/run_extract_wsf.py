"""Named example runs for the WSF extraction workflow (``extract_wsf_dataset.py``)."""

from __future__ import annotations

import argparse
from pathlib import Path

from .extract_wsf_dataset import BoundingBox, WsfDatasetExtractor, WsfDatasetExtractorConfig


EXAMPLE_RUNS: dict[str, WsfDatasetExtractorConfig] = {
    "wellington": WsfDatasetExtractorConfig(
        name="wellington",
        bbox=BoundingBox(
            min_lon=174.578,
            min_lat=-41.383,
            max_lon=175.219,
            max_lat=-41.000,
        ),
        out_dir=Path(r"C:\data\wsf"),
    ),
    "queenstown": WsfDatasetExtractorConfig(
        name="queenstown",
        bbox=BoundingBox(
            min_lon=168.500,
            min_lat=-45.050,
            max_lon=169.500,
            max_lat=-44.500,
        ),
        out_dir=Path(r"C:\data\wsf"),
    ),
}


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line interface for named example runs."""

    parser = argparse.ArgumentParser(
        description="Run named WSF extraction examples.",
    )
    parser.add_argument(
        "--example",
        choices=sorted(EXAMPLE_RUNS.keys()),
        help="Named example extraction to run.",
    )
    parser.add_argument(
        "--list-examples",
        action="store_true",
        help="Print available examples and exit.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the selected configuration without running extraction.",
    )
    return parser


def print_examples() -> None:
    """Print the available named example configurations."""

    for name, config in EXAMPLE_RUNS.items():
        bbox = config.bbox
        print(
            f"{name}: min_lon={bbox.min_lon}, min_lat={bbox.min_lat}, "
            f"max_lon={bbox.max_lon}, max_lat={bbox.max_lat}, out_dir={config.out_dir}"
        )


def run_example(example_name: str, dry_run: bool = False) -> None:
    """Run one named example, or just print its configuration in dry-run mode."""

    config = EXAMPLE_RUNS[example_name]
    print(f"Selected example: {example_name}")
    print(config)

    if dry_run:
        return

    extractor = WsfDatasetExtractor(config)
    extractor.run()


def main() -> None:
    """Parse CLI arguments and dispatch the requested controller action."""

    parser = build_parser()
    args = parser.parse_args()

    if args.list_examples:
        print_examples()
        return

    if not args.example:
        parser.error("--example is required unless --list-examples is used.")

    run_example(example_name=args.example, dry_run=args.dry_run)


if __name__ == "__main__":
    main()