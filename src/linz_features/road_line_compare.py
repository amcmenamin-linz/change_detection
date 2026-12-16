"""Compare the NZ roads pilot (address roads) with Topo50 road lines.

Reads the address road centrelines from the ``nz-roads-pilot`` GeoPackage and the
Topo50 ``road_line`` layer (a GeoPackage layer or a GeoParquet file), then writes
three GeoParquet outputs:

* ``names_mismatch.parquet`` - road lines linked to an address road (through the
  ``road_id`` stored in the road line ``metadata``) whose names differ.
* ``no_roadline.parquet`` - address roads with no road line within
  ``buffer_metres`` of their halfway point, grouped into clusters.
* ``no_roadline_review_area.parquet`` - one bounding box per cluster, for review.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

# Address roads (NZ roads pilot); the GeoPackage FID is the road_id.
DEFAULT_ROADS_GPKG = Path(r"C:\Data\Topo50\kart-source\nz_addresses\nz-roads-pilot\nz-roads-pilot.gpkg")
DEFAULT_ROADS_LAYER = "nz_roads_pilot"

# Topo50 road lines: a GeoPackage (with --road-line-layer) or a road_line.parquet file.
DEFAULT_ROAD_LINE_PATH = Path(r"C:\Data\toposource\topographic-data\topographic-data.gpkg")
DEFAULT_ROAD_LINE_LAYER = "road_line"

DEFAULT_OUTPUT_FOLDER = Path(r"C:\Temp\export\road_line_compare")

# All geometry is compared in NZTM2000 so buffers and distances are in metres.
TARGET_CRS = "EPSG:2193"
DEFAULT_BUFFER_METRES = 15.0
DEFAULT_CLUSTER_DISTANCE_METRES = 100.0

ROAD_LINE_COLUMNS = ["id", "t50_fid", "name", "metadata"]


def metadata_road_id(metadata):
    """Return the ``road_id`` source key from a road line ``metadata`` JSON string.

    ``metadata`` is a JSON object or list of objects with ``source_key_name`` and
    ``source_key_value``. Returns ``None`` when it is empty, invalid or has no
    ``road_id`` entry.
    """
    if not isinstance(metadata, str) or not metadata.strip():
        return None
    try:
        metadata_items = json.loads(metadata)
    except (json.JSONDecodeError, TypeError):
        return None
    if isinstance(metadata_items, dict):
        metadata_items = [metadata_items]
    if not isinstance(metadata_items, list):
        return None
    for item in metadata_items:
        if isinstance(item, dict) and item.get("source_key_name") == "road_id":
            return item.get("source_key_value")
    return None


@dataclass(frozen=True)
class RoadLineCompareConfig:
    """Inputs, output folder and distances for one comparison run."""

    roads_gpkg: Path = DEFAULT_ROADS_GPKG
    roads_layer: str = DEFAULT_ROADS_LAYER
    road_line_path: Path = DEFAULT_ROAD_LINE_PATH
    # Used only when road_line_path is a GeoPackage.
    road_line_layer: str = DEFAULT_ROAD_LINE_LAYER
    output_folder: Path = DEFAULT_OUTPUT_FOLDER
    buffer_metres: float = DEFAULT_BUFFER_METRES
    cluster_distance_metres: float = DEFAULT_CLUSTER_DISTANCE_METRES

    @property
    def names_mismatch_path(self) -> Path:
        """Name mismatch output."""
        return self.output_folder / "names_mismatch.parquet"

    @property
    def no_roadline_path(self) -> Path:
        """Address roads without road lines output."""
        return self.output_folder / "no_roadline.parquet"

    @property
    def no_roadline_review_path(self) -> Path:
        """Cluster review areas output."""
        return self.output_folder / "no_roadline_review_area.parquet"


@dataclass(frozen=True)
class RoadLineCompareResult:
    """Counts from one comparison run."""

    address_roads: int
    road_lines: int
    road_lines_with_road_id: int
    name_mismatches: int
    address_roads_without_road_lines: int
    review_areas: int


class RoadLineComparer:
    """Find name mismatches and address roads with no road line nearby."""

    def __init__(self, config: RoadLineCompareConfig | None = None) -> None:
        self.config = config or RoadLineCompareConfig()

    def load_address_roads(self) -> gpd.GeoDataFrame:
        """Load address roads with their GeoPackage FID as ``road_id``, in ``TARGET_CRS``."""
        address_roads = pyogrio.read_dataframe(
            self.config.roads_gpkg,
            layer=self.config.roads_layer,
            columns=["full_road_name"],
            read_geometry=True,
            fid_as_index=True,
        )
        address_roads.index.name = "road_id"
        address_roads = address_roads.reset_index()
        if address_roads.geometry.name == "shape":
            address_roads = address_roads.rename_geometry("geometry")
        return address_roads.to_crs(TARGET_CRS)

    def load_road_lines(self) -> gpd.GeoDataFrame:
        """Load Topo50 road lines in ``TARGET_CRS`` with a nullable ``road_id`` column.

        Reads a GeoParquet file when ``road_line_path`` ends in ``.parquet``,
        otherwise ``road_line_layer`` from the GeoPackage. ``road_id`` is parsed from
        ``metadata`` and links a road line to an address road.
        """
        path = self.config.road_line_path
        if path.suffix.lower() == ".parquet":
            road_lines = gpd.read_parquet(path, columns=ROAD_LINE_COLUMNS + ["geometry"])
        else:
            road_lines = pyogrio.read_dataframe(
                path, layer=self.config.road_line_layer, columns=ROAD_LINE_COLUMNS
            )
        road_lines["road_id"] = pd.to_numeric(
            road_lines["metadata"].map(metadata_road_id),
            errors="coerce",
        ).astype("Int64")
        return road_lines.to_crs(TARGET_CRS)

    def find_name_mismatches(
        self, address_roads: gpd.GeoDataFrame, road_lines: gpd.GeoDataFrame
    ) -> gpd.GeoDataFrame:
        """Return linked roads whose names differ (case-insensitive).

        Only road lines with a ``road_id`` matching an address road are compared;
        two missing names count as a match. Geometry is the address road.
        """
        matched_roads = address_roads.merge(
            road_lines[["road_id", "id", "t50_fid", "name"]],
            on="road_id",
            how="inner",
            validate="one_to_many",
        )
        address_names = matched_roads["full_road_name"].astype("string").str.lower()
        road_line_names = matched_roads["name"].astype("string").str.lower()
        names_match = address_names.eq(road_line_names).fillna(
            address_names.isna() & road_line_names.isna()
        )
        return matched_roads.loc[~names_match].copy()

    def find_address_roads_without_road_lines(
        self, address_roads: gpd.GeoDataFrame, road_lines: gpd.GeoDataFrame
    ) -> gpd.GeoDataFrame:
        """Return address roads with no nearby road line, with clusters.

        Each address road is reduced to a ``buffer_metres`` buffer around its
        halfway point; buffers that touch no road line are kept. The output
        geometry is that buffer, not the original road.
        """
        address_road_buffers = address_roads.copy()
        halfway_points = address_road_buffers.geometry.interpolate(0.5, normalized=True)
        address_road_buffers.geometry = halfway_points.buffer(self.config.buffer_metres)
        intersections = gpd.sjoin(
            address_road_buffers,
            road_lines[["geometry"]],
            how="left",
            predicate="intersects",
        )
        no_road_lines = intersections.loc[intersections["index_right"].isna()].drop(
            columns="index_right"
        )
        return self.add_road_clusters(no_road_lines)

    def add_road_clusters(self, roads: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
        """Add ``cluster_id`` and ``cluster_size`` columns grouping nearby roads.

        Roads whose centroids are within ``cluster_distance_metres`` of each other
        are linked, and linked roads form a cluster (single-linkage, using
        union-find). Returns a copy with a fresh ``RangeIndex``.
        """
        clustered_roads = roads.reset_index(drop=True).copy()
        if clustered_roads.empty:
            clustered_roads["cluster_id"] = pd.Series(dtype="Int64")
            clustered_roads["cluster_size"] = pd.Series(dtype="Int64")
            return clustered_roads

        road_centres = gpd.GeoDataFrame(
            geometry=clustered_roads.geometry.centroid,
            crs=clustered_roads.crs,
        )
        road_neighbourhoods = road_centres.copy()
        road_neighbourhoods.geometry = road_centres.buffer(self.config.cluster_distance_metres)
        nearby_roads = gpd.sjoin(
            road_neighbourhoods,
            road_centres,
            how="inner",
            predicate="intersects",
        )

        parents = list(range(len(clustered_roads)))

        def find(road_index):
            while parents[road_index] != road_index:
                parents[road_index] = parents[parents[road_index]]
                road_index = parents[road_index]
            return road_index

        def union(left_index, right_index):
            left_root = find(left_index)
            right_root = find(right_index)
            if left_root != right_root:
                parents[max(left_root, right_root)] = min(left_root, right_root)

        for left_index, right_index in zip(
            nearby_roads.index, nearby_roads["index_right"], strict=True
        ):
            union(int(left_index), int(right_index))

        roots = [find(road_index) for road_index in range(len(clustered_roads))]
        cluster_ids = {root: cluster_id for cluster_id, root in enumerate(sorted(set(roots)), 1)}
        clustered_roads["cluster_id"] = pd.array(
            [cluster_ids[root] for root in roots], dtype="Int64"
        )
        clustered_roads["cluster_size"] = clustered_roads.groupby("cluster_id")[
            "cluster_id"
        ].transform("size").astype("Int64")
        return clustered_roads

    def build_review_areas(self, clustered_roads: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
        """Return one bounding box per cluster, with its ``cluster_count``."""
        review_areas = clustered_roads[
            ["cluster_id", "cluster_size", "geometry"]
        ].dissolve(by="cluster_id", aggfunc="first").reset_index()
        review_areas.geometry = review_areas.geometry.envelope
        return review_areas.rename(columns={"cluster_size": "cluster_count"})

    def run(self) -> RoadLineCompareResult:
        """Run all comparisons, write the three outputs, and return the counts."""
        address_roads = self.load_address_roads()
        road_lines = self.load_road_lines()
        name_mismatches = self.find_name_mismatches(address_roads, road_lines)
        no_road_lines = self.find_address_roads_without_road_lines(address_roads, road_lines)
        review_areas = self.build_review_areas(no_road_lines)

        self.config.output_folder.mkdir(parents=True, exist_ok=True)
        name_mismatches.to_parquet(self.config.names_mismatch_path, index=False)
        no_road_lines.to_parquet(self.config.no_roadline_path, index=False)
        review_areas.to_parquet(self.config.no_roadline_review_path, index=False)

        result = RoadLineCompareResult(
            address_roads=len(address_roads),
            road_lines=len(road_lines),
            road_lines_with_road_id=int(road_lines["road_id"].notna().sum()),
            name_mismatches=len(name_mismatches),
            address_roads_without_road_lines=len(no_road_lines),
            review_areas=len(review_areas),
        )
        print(f"Loaded {result.address_roads} address roads")
        print(f"Loaded {result.road_lines} road lines ({result.road_lines_with_road_id} with road_id)")
        print(f"Exported {result.name_mismatches} name mismatches to {self.config.names_mismatch_path}")
        print(
            f"Exported {result.address_roads_without_road_lines} address roads without road lines "
            f"to {self.config.no_roadline_path}"
        )
        print(f"Exported {result.review_areas} cluster review areas to {self.config.no_roadline_review_path}")
        return result


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line interface."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--roads-gpkg", type=Path, default=DEFAULT_ROADS_GPKG, help="Address roads GeoPackage.")
    parser.add_argument("--roads-layer", default=DEFAULT_ROADS_LAYER, help="Address roads layer.")
    parser.add_argument(
        "--road-line-path",
        type=Path,
        default=DEFAULT_ROAD_LINE_PATH,
        help="Topo50 GeoPackage, or a road_line .parquet file.",
    )
    parser.add_argument(
        "--road-line-layer",
        default=DEFAULT_ROAD_LINE_LAYER,
        help="Road line layer (GeoPackage input only).",
    )
    parser.add_argument("--output-folder", type=Path, default=DEFAULT_OUTPUT_FOLDER, help="Output folder.")
    parser.add_argument(
        "--buffer-metres",
        type=float,
        default=DEFAULT_BUFFER_METRES,
        help="Buffer around each address road's halfway point (default: 15).",
    )
    parser.add_argument(
        "--cluster-distance-metres",
        type=float,
        default=DEFAULT_CLUSTER_DISTANCE_METRES,
        help="Distance linking roads into one cluster (default: 100).",
    )
    return parser


def config_from_args(args: argparse.Namespace) -> RoadLineCompareConfig:
    """Convert parsed arguments into a config."""
    return RoadLineCompareConfig(
        roads_gpkg=args.roads_gpkg,
        roads_layer=args.roads_layer,
        road_line_path=args.road_line_path,
        road_line_layer=args.road_line_layer,
        output_folder=args.output_folder,
        buffer_metres=args.buffer_metres,
        cluster_distance_metres=args.cluster_distance_metres,
    )


def main() -> None:
    """Command-line entry point (``road-line-compare``)."""
    args = build_parser().parse_args()
    RoadLineComparer(config_from_args(args)).run()


if __name__ == "__main__":
    main()
