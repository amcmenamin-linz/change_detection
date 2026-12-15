#!/usr/bin/env python3
"""Find current features whose buffered comparison point matches no previous feature."""

import argparse
import os
from pathlib import Path
from time import perf_counter

import geopandas as gpd


def parse_args() -> argparse.Namespace:
    """Parse release, layer, and output options."""
    parser = argparse.ArgumentParser(
        description=(
            "Project two GeoParquet layers to EPSG:2193 and export current "
            "features whose comparison buffer intersects no previous feature."
        ),
    )
    parser.add_argument("--current-release-name", required=True)
    parser.add_argument("--previous-release-name", required=True)
    parser.add_argument("--current-release-path", required=True)
    parser.add_argument("--previous-release-path", required=True)
    parser.add_argument(
        "--layer",
        default="road_line",
        help="GeoParquet layer name without the .parquet suffix (default: road_line).",
    )
    parser.add_argument(
        "--id-column",
        default="id",
        help="Identifier column from the current layer (default: id).",
    )
    parser.add_argument(
        "--source-crs",
        default="EPSG:4167",
        help="CRS of both source layers (default: EPSG:4167).",
    )
    parser.add_argument(
        "--buffer-metres",
        type=float,
        default=1.0,
        help="Radius around each current comparison point in metres (default: 1).",
    )
    parser.add_argument(
        "--output-path",
        default=r"C:/Temp/data-changes",
        help="Output directory or .parquet file (default: C:/Temp/data-changes).",
    )
    return parser.parse_args()


def resolve_layer_path(release_path: str, layer: str) -> str:
    """Resolve a layer within a release directory, or accept a Parquet file."""
    if release_path.lower().endswith(".parquet"):
        return release_path
    return os.path.join(release_path, f"{layer}.parquet")


def resolve_output_path(output_path: str, current_release_name: str, layer: str) -> Path:
    """Resolve the output file and create its parent directory."""
    path = Path(output_path)
    if path.suffix.lower() != ".parquet":
        path = path / current_release_name / f"{layer}_unmatched_geometry.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def read_projected_layer(
    path: str,
    columns: list[str],
    source_crs: str,
) -> gpd.GeoDataFrame:
    """Read selected GeoParquet columns and project valid geometry to EPSG:2193."""
    layer = gpd.read_parquet(path, columns=columns)
    if layer.crs is None:
        layer = layer.set_crs(source_crs)
    elif layer.crs != source_crs:
        raise ValueError(
            f"{path} has CRS {layer.crs.to_string()}, expected {source_crs}"
        )

    valid_geometry = layer.geometry.notna() & ~layer.geometry.is_empty
    return layer.loc[valid_geometry].to_crs("EPSG:2193")


def comparison_points(geometry: gpd.GeoSeries) -> gpd.GeoSeries:
    """Create type-specific points used to test for a previous feature."""
    geometry_types = geometry.geom_type
    point_mask = geometry_types.isin({"Point", "MultiPoint"})
    polygon_mask = geometry_types.isin({"Polygon", "MultiPolygon"})
    line_mask = geometry_types.isin({"LineString", "MultiLineString"})
    supported_mask = point_mask | polygon_mask | line_mask

    if not supported_mask.all():
        unsupported = sorted(geometry_types.loc[~supported_mask].unique())
        raise ValueError(f"Unsupported geometry types: {', '.join(unsupported)}")

    points = geometry.copy()
    points.loc[polygon_mask] = geometry.loc[polygon_mask].centroid
    points.loc[line_mask] = geometry.loc[line_mask].interpolate(
        0.5,
        normalized=True,
    )
    return points


def compare_geometry(args: argparse.Namespace) -> tuple[Path, int, int]:
    """Export unmatched current comparison buffers and return output statistics."""
    if args.buffer_metres <= 0:
        raise ValueError("--buffer-metres must be greater than zero")

    current_path = resolve_layer_path(args.current_release_path, args.layer)
    previous_path = resolve_layer_path(args.previous_release_path, args.layer)
    output_path = resolve_output_path(args.output_path, args.current_release_name, args.layer)
    started_at = perf_counter()

    current = read_projected_layer(
        current_path,
        [args.id_column, "geometry"],
        args.source_crs,
    )
    previous = read_projected_layer(
        previous_path,
        ["geometry"],
        args.source_crs,
    )
    current_count = len(current)

    comparison_buffers = comparison_points(current.geometry).buffer(
        args.buffer_metres
    )
    matched_current_positions = previous.sindex.query(
        comparison_buffers,
        predicate="intersects",
    )[0]
    unmatched_mask = ~comparison_buffers.index.isin(
        comparison_buffers.index[matched_current_positions]
    )
    output = gpd.GeoDataFrame(
        {
            "master_id": current.loc[unmatched_mask, args.id_column].astype("string"),
            "geometry": comparison_buffers.loc[unmatched_mask],
        },
        geometry="geometry",
        crs="EPSG:2193",
    )
    output.to_parquet(output_path, index=False, compression="zstd")
    count = len(output)

    print(f"Elapsed seconds: {perf_counter() - started_at:.2f}")
    return output_path, current_count, count


def main() -> None:
    """Run the standalone geometry comparison."""
    args = parse_args()
    output_path, current_count, count = compare_geometry(args)
    print(
        f"Compared {current_count:,} {args.current_release_name} features against "
        f"{args.previous_release_name}."
    )
    print(f"Wrote {count:,} unmatched comparison buffers to {output_path}")


if __name__ == "__main__":
    main()