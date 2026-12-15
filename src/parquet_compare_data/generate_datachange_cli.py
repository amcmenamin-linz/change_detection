#!/usr/bin/env python3
"""CLI wrapper for running GeoParquet release comparison with explicit arguments."""

import argparse

from .generate_datachange import GeoParquetTableDiffComparer


def parse_cli_args() -> argparse.Namespace:
    """Parse command line arguments for release comparison and changelog output."""
    parser = argparse.ArgumentParser(
        description="Compare two GeoParquet releases and export added/removed/updated changelogs.",
    )
    parser.add_argument(
        "--current-release-name",
        "--crn",
        default="release64",
        help="Current release name used in output paths/files (default: release64).",
    )
    parser.add_argument(
        "--previous-release-name",
        "--prn",
        default="release62",
        help="Previous release name for metadata/reference (default: release62).",
    )
    parser.add_argument(
        "--release-date",
        "--rd",
        default="2025-09-25",
        help="Release date in YYYY-MM-DD format added to changelog records.",
    )
    parser.add_argument(
        "--current-release-path",
        "--crp",
        default=r"C:/temp/release64",
        help="Folder, S3 prefix, or HTTPS parquet file URL for current release.",
    )
    parser.add_argument(
        "--previous-release-path",
        "--prp",
        default=r"C:/temp/release62",
        help="Folder, S3 prefix, or HTTPS parquet file URL for previous release.",
    )
    parser.add_argument(
        "--output-path",
        "--op",
        default=r"c:/temp/data-changes",
        help="Destination root path for changelog parquet output.",
    )
    parser.add_argument(
        "--use-hive-partitioning",
        "--uhp",
        action="store_true",
        help="Write changelogs using hive partitions (year/month/day/change_type).",
    )
    parser.add_argument(
        "--include-bbox",
        "--ib",
        action="store_true",
        help="Include source bounding boxes and GeoParquet bbox metadata in the output.",
    )
    parser.add_argument(
        "--export-per-layer",
        "--epl",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write one changelog parquet per layer (default: enabled; use --no-export-per-layer for aggregate files).",
    )
    return parser.parse_args()


def main() -> None:
    """CLI entry point for running the release comparison."""
    args = parse_cli_args()
    comparator = GeoParquetTableDiffComparer(
        current_release_name=args.current_release_name,
        previous_release_name=args.previous_release_name,
        release_date=args.release_date,
        current_release_path=args.current_release_path,
        previous_release_path=args.previous_release_path,
        use_hive_partitioning=args.use_hive_partitioning,
        change_logs_path=args.output_path,
        include_bbox=args.include_bbox,
        export_per_layer=args.export_per_layer,
    )
    comparator.run()


if __name__ == "__main__":
    main()
