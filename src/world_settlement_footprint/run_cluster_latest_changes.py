"""Named example runs for latest-change clustering (``cluster_latest_changes.py``)."""

from __future__ import annotations

import argparse
from pathlib import Path

from .cluster_latest_changes import LatestChangesClusterConfig, LatestChangesClusterer
from .extract_latest_changes import LatestChangesConfig

EXAMPLE_RUNS: dict[str, LatestChangesClusterConfig] = {
    "queenstown": LatestChangesClusterConfig(
        extraction_config=LatestChangesConfig(
            data_path=Path(r"C:\Data\wsf\layers"),
            raster_layer="wsf_tracker_queenstown.tif",
            latest_6months=None,  # newest period in the raster
            change_path=Path(r"C:\Data\wsf\layers\change"),
            change_db="wsf_change.gpkg",
            layer_prefix="queenstown",
        ),
        nztm2000_epsg=2193,
        dbscan_eps_m=250,
        dbscan_min_samples=6,
    ),
    "wellington": LatestChangesClusterConfig(
        extraction_config=LatestChangesConfig(
            data_path=Path(r"C:\Data\wsf\layers"),
            raster_layer="wsf_tracker_wellington.tif",
            latest_6months=None,  # newest period in the raster
            change_path=Path(r"C:\Data\wsf\layers\change"),
            change_db="wsf_change.gpkg",
            layer_prefix="wellington",
        ),
        nztm2000_epsg=2193,
        dbscan_eps_m=250,
        dbscan_min_samples=6,
    ),
}


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line interface for named latest-change clustering runs."""
    parser = argparse.ArgumentParser(description="Run named latest-change clustering examples.")
    parser.add_argument("--example", choices=sorted(EXAMPLE_RUNS.keys()), help="Named example to run.")
    parser.add_argument("--list-examples", action="store_true", help="Print available examples and exit.")
    parser.add_argument("--dry-run", action="store_true", help="Print the selected configuration without running it.")
    return parser


def print_examples() -> None:
    """Print available example configurations."""
    for name, config in EXAMPLE_RUNS.items():
        print(name)
        print(config)


def run_example(example_name: str, dry_run: bool = False) -> None:
    """Run one named example, or just print it in dry-run mode."""
    config = EXAMPLE_RUNS[example_name]
    print(f"Selected example: {example_name}")
    print(config)

    if dry_run:
        return

    LatestChangesClusterer(config).run()


def main() -> None:
    """Parse CLI arguments and dispatch the requested controller action."""
    parser = build_parser()
    args = parser.parse_args()

    if args.list_examples:
        print_examples()
        return

    if not args.example:
        parser.error("--example is required unless --list-examples is used.")

    run_example(args.example, dry_run=args.dry_run)


if __name__ == "__main__":
    main()