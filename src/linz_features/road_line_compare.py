"""Compare Topo50 road lines with the NZ roads pilot (address roads).

Reads the address roads from the ``nz-roads-pilot`` GeoPackage (the FID is the
``road_id``) and the Topo50 ``road_line`` layer (a GeoPackage layer or a GeoParquet
file), then runs two checks.

**Names.** Each road line's ``source_id`` is the ``source_key_value`` of its
``metadata`` entry with ``source_key_name`` of ``road_id``. Road lines are joined to
the address roads on ``source_id`` = ``road_id``, and the road line ``name`` is set
beside the address road ``full_road_name`` (upper case). ``name_matches`` compares
them ignoring case; a null (or blank) name means no name, so a road line with no
name joined to a named road does not match. By default only joined road lines that
do not match are written, to ``road_line_names_mismatch.csv`` / ``.parquet``; with
``--all`` every road line is written to ``road_line_names_export.csv`` and the
joined ones to ``road_line_names_export.parquet``. The GeoParquet files have the
address road geometry.

**Missing road lines.** In NZTM2000, a ``buffer_metres`` buffer around each address
road's halfway point is tested against the road lines. Buffers touching none are
written to ``no_roadline.parquet``, grouped into clusters of roads within
``cluster_distance_metres``, and ``no_roadline_review_area.parquet`` has one
bounding box per cluster.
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

# The missing road line check runs in NZTM2000 so buffers and distances are in metres.
TARGET_CRS = "EPSG:2193"
DEFAULT_BUFFER_METRES = 15.0
DEFAULT_CLUSTER_DISTANCE_METRES = 100.0

ROAD_LINE_COLUMNS = ["t50_fid", "name", "metadata"]
NAME_OUTPUT_COLUMNS = ["t50_fid", "source_id", "name", "road_id", "full_road_name", "name_matches"]

ABOUT_FILE_NAME = "about_data.txt"
# Written to the output folder only when the file is not already there, so local
# edits are kept.
ABOUT_TEXT = """\
Road line compare - output files
================================

Created by the road-line-compare command (src/linz_features/road_line_compare.py).
It compares Topo50 road lines with the NZ roads pilot (address roads).

Road lines are linked to address roads on source_id = road_id. source_id comes
from the road line metadata (source_key_value where source_key_name = road_id);
road_id is the address road's GeoPackage FID.

Name check
----------
road_line_names_mismatch.csv
    Road lines whose name does not match the address road's full_road_name
    (ignoring case). A road line with no name counts as a mismatch.
road_line_names_mismatch.parquet
    The same rows, with the address road geometry.
road_line_names_export.csv / .parquet  (only when run with --all)
    Every road line (CSV), or every linked road line (GeoParquet).

Columns: t50_fid, source_id, name (road line), road_id, full_road_name
(address road, upper case), name_matches (True / False; empty when the road
line has no linked address road).

Missing road line check
-----------------------
no_roadline.parquet
    Address roads with no road line within 15 m of their halfway point
    (default). Geometry is that buffer, not the road. cluster_id and
    cluster_size group roads within 100 m of each other (default).
no_roadline_review_area.parquet
    One bounding box per cluster, with cluster_count, for review.

Distances are in metres (NZTM2000, EPSG:2193). The buffer and cluster
distances can be changed with --buffer-metres and --cluster-distance-metres.
"""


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


def blank_to_null(names: pd.Series) -> pd.Series:
    """Return names as strings, with blank or whitespace-only names as null."""
    names = names.astype("string").str.strip()
    return names.where(names.ne(""))


@dataclass(frozen=True)
class RoadLineCompareConfig:
    """Inputs, output folder, name export mode and distances for one run."""

    roads_gpkg: Path = DEFAULT_ROADS_GPKG
    roads_layer: str = DEFAULT_ROADS_LAYER
    road_line_path: Path = DEFAULT_ROAD_LINE_PATH
    # Used only when road_line_path is a GeoPackage.
    road_line_layer: str = DEFAULT_ROAD_LINE_LAYER
    output_folder: Path = DEFAULT_OUTPUT_FOLDER
    # True (default): name outputs hold only joined road lines whose name does not match.
    name_mismatches_only: bool = True
    buffer_metres: float = DEFAULT_BUFFER_METRES
    cluster_distance_metres: float = DEFAULT_CLUSTER_DISTANCE_METRES

    @property
    def names_stem(self) -> str:
        """Name output file name without extension, by export mode."""
        return "road_line_names_mismatch" if self.name_mismatches_only else "road_line_names_export"

    @property
    def names_csv_path(self) -> Path:
        """Name check CSV output."""
        return self.output_folder / f"{self.names_stem}.csv"

    @property
    def names_geoparquet_path(self) -> Path:
        """Name check GeoParquet output (joined road lines only)."""
        return self.output_folder / f"{self.names_stem}.parquet"

    @property
    def no_roadline_path(self) -> Path:
        """Address roads without road lines output."""
        return self.output_folder / "no_roadline.parquet"

    @property
    def no_roadline_review_path(self) -> Path:
        """Cluster review areas output."""
        return self.output_folder / "no_roadline_review_area.parquet"

    @property
    def about_path(self) -> Path:
        """Description of the output files."""
        return self.output_folder / ABOUT_FILE_NAME


@dataclass(frozen=True)
class RoadLineCompareResult:
    """Counts from one run."""

    address_roads: int
    road_lines: int
    road_lines_with_source_id: int
    joined: int
    name_mismatches: int
    names_exported: int
    address_roads_without_road_lines: int
    review_areas: int


class RoadLineComparer:
    """Compare road line names with address roads, and find address roads with no road line."""

    def __init__(self, config: RoadLineCompareConfig | None = None) -> None:
        self.config = config or RoadLineCompareConfig()

    # Loading

    def load_address_roads(self) -> gpd.GeoDataFrame:
        """Load address roads with ``road_id`` (GeoPackage FID) and ``full_road_name``, in their own CRS."""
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
        return address_roads

    def load_road_lines(self) -> gpd.GeoDataFrame:
        """Load road lines with ``t50_fid``, ``name`` and a nullable ``source_id``.

        Reads a GeoParquet file when ``road_line_path`` ends in ``.parquet``,
        otherwise ``road_line_layer`` from the GeoPackage. ``source_id`` is parsed
        from ``metadata``; it is missing when ``metadata`` is null, invalid, or has no
        ``road_id`` entry.
        """
        path = self.config.road_line_path
        if path.suffix.lower() == ".parquet":
            road_lines = gpd.read_parquet(path, columns=ROAD_LINE_COLUMNS + ["geometry"])
        else:
            road_lines = pyogrio.read_dataframe(
                path, layer=self.config.road_line_layer, columns=ROAD_LINE_COLUMNS
            )
        road_lines["source_id"] = pd.to_numeric(
            road_lines["metadata"].map(metadata_road_id),
            errors="coerce",
        ).astype("Int64")
        return road_lines.drop(columns="metadata")

    # Name check

    def compare_names(
        self, road_lines: gpd.GeoDataFrame, address_roads: gpd.GeoDataFrame
    ) -> gpd.GeoDataFrame:
        """Left-join road lines to address roads on ``source_id`` = ``road_id`` and add ``name_matches``.

        ``name_matches`` compares ``name`` with ``full_road_name`` ignoring case; a
        missing name on one side only is a mismatch. It is null for road lines that
        were not joined. Geometry is the address road's.
        """
        joined = pd.DataFrame(road_lines.drop(columns=road_lines.geometry.name)).merge(
            address_roads,
            left_on="source_id",
            right_on="road_id",
            how="left",
            validate="many_to_one",
        )
        joined["road_id"] = joined["road_id"].astype("Int64")
        joined["name"] = blank_to_null(joined["name"])
        joined["full_road_name"] = blank_to_null(joined["full_road_name"]).str.upper()

        same = joined["name"].str.upper().fillna("") == joined["full_road_name"].fillna("")
        joined["name_matches"] = same.astype("boolean").where(joined["road_id"].notna())
        return gpd.GeoDataFrame(joined, geometry="geometry", crs=address_roads.crs)

    def select_name_rows(self, names: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
        """Return the name rows to export: mismatches only, or every road line."""
        if self.config.name_mismatches_only:
            return names.loc[names["name_matches"].eq(False).fillna(False)]
        return names

    # Missing road line check

    def find_address_roads_without_road_lines(
        self, address_roads: gpd.GeoDataFrame, road_lines: gpd.GeoDataFrame
    ) -> gpd.GeoDataFrame:
        """Return address roads with no nearby road line, with clusters, in NZTM2000.

        Each address road is reduced to a ``buffer_metres`` buffer around its
        halfway point; buffers that touch no road line are kept. The output
        geometry is that buffer, not the original road.
        """
        address_road_buffers = address_roads.to_crs(TARGET_CRS)
        halfway_points = address_road_buffers.geometry.interpolate(0.5, normalized=True)
        address_road_buffers.geometry = halfway_points.buffer(self.config.buffer_metres)
        intersections = gpd.sjoin(
            address_road_buffers,
            road_lines[["geometry"]].to_crs(TARGET_CRS),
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

    # Run

    def write(
        self,
        name_rows: gpd.GeoDataFrame,
        no_road_lines: gpd.GeoDataFrame,
        review_areas: gpd.GeoDataFrame,
    ) -> None:
        """Write the name CSV and GeoParquet, the two missing road line outputs, and about_data.txt."""
        config = self.config
        config.output_folder.mkdir(parents=True, exist_ok=True)
        self.write_about_file()
        name_rows[NAME_OUTPUT_COLUMNS].to_csv(config.names_csv_path, index=False, encoding="utf-8")
        joined_rows = name_rows.loc[name_rows["road_id"].notna(), NAME_OUTPUT_COLUMNS + ["geometry"]]
        joined_rows.to_parquet(config.names_geoparquet_path, index=False)
        no_road_lines.to_parquet(config.no_roadline_path, index=False)
        review_areas.to_parquet(config.no_roadline_review_path, index=False)

    def write_about_file(self) -> bool:
        """Write ``about_data.txt`` if it is not already in the output folder.

        Returns True when the file was written; an existing file is left unchanged.
        """
        if self.config.about_path.exists():
            return False
        self.config.about_path.write_text(ABOUT_TEXT, encoding="utf-8")
        print(f"Wrote {self.config.about_path}")
        return True

    def run(self) -> RoadLineCompareResult:
        """Run both checks, write the outputs, and print and return the counts."""
        address_roads = self.load_address_roads()
        road_lines = self.load_road_lines()

        names = self.compare_names(road_lines, address_roads)
        name_rows = self.select_name_rows(names)
        no_road_lines = self.find_address_roads_without_road_lines(address_roads, road_lines)
        review_areas = self.build_review_areas(no_road_lines)
        self.write(name_rows, no_road_lines, review_areas)

        result = RoadLineCompareResult(
            address_roads=len(address_roads),
            road_lines=len(road_lines),
            road_lines_with_source_id=int(road_lines["source_id"].notna().sum()),
            joined=int(names["road_id"].notna().sum()),
            name_mismatches=int(names["name_matches"].eq(False).sum()),
            names_exported=len(name_rows),
            address_roads_without_road_lines=len(no_road_lines),
            review_areas=len(review_areas),
        )
        config = self.config
        print(f"Loaded {result.address_roads} address roads")
        print(
            f"Loaded {result.road_lines} road lines ({result.road_lines_with_source_id} with source_id, "
            f"{result.joined} joined to an address road)"
        )
        print(f"Name mismatches: {result.name_mismatches}")
        print(f"Exported {result.names_exported} name rows to {config.names_csv_path}")
        print(f"Exported {config.names_geoparquet_path}")
        print(
            f"Exported {result.address_roads_without_road_lines} address roads without road lines "
            f"to {config.no_roadline_path}"
        )
        print(f"Exported {result.review_areas} cluster review areas to {config.no_roadline_review_path}")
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
        "--all",
        action="store_true",
        help="Name check: export every road line, not only joined road lines whose name does not match.",
    )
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
        name_mismatches_only=not args.all,
        buffer_metres=args.buffer_metres,
        cluster_distance_metres=args.cluster_distance_metres,
    )


def main() -> None:
    """Command-line entry point (``road-line-compare``)."""
    args = build_parser().parse_args()
    RoadLineComparer(config_from_args(args)).run()


if __name__ == "__main__":
    main()
