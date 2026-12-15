"""Compare the NZ roads pilot (address roads) with Topo50 road lines.

Reads the address road centrelines from the ``nz-roads-pilot`` GeoPackage and the
Topo50 ``road_line`` GeoParquet, then writes three GeoParquet outputs:

* ``names_mismatch.parquet`` - road lines linked to an address road (through the
  ``road_id`` stored in the road line ``metadata``) whose names differ.
* ``no_roadline.parquet`` - address roads with no road line within
  ``ADDRESS_ROAD_BUFFER_METRES`` of their halfway point, grouped into clusters.
* ``no_roadline_review_area.parquet`` - one bounding box per cluster, for review.

Input and output paths are set by the module-level constants below.
"""

import argparse

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

# Inputs: NZ roads pilot GeoPackage and the Topo50 GeoParquet release folder.
db_path = Path(r"C:\Data\Topo50\kart-source\nz_addresses\nz-roads-pilot\nz-roads-pilot.gpkg")
address_roads_layer = "nz_roads_pilot"

parquet_path = Path(r"C:\Data\temp\topographic-data-dev")
road_line_layer = "road_line.parquet"

# Outputs
export_folder = Path(r"C:\Temp\export\road_line_compare")

names_mismatch_layer = export_folder / "names_mismatch.parquet"
no_roadline_layer = export_folder / "no_roadline.parquet"
no_roadline_review_layer = export_folder / "no_roadline_review_area.parquet"

# All geometry is compared in NZTM2000 so buffers and distances are in metres.
TARGET_CRS = "EPSG:2193"
ADDRESS_ROAD_BUFFER_METRES = 15
ROAD_CLUSTER_DISTANCE_METRES = 100


def load_address_roads():
    """Load address roads with their GeoPackage FID as ``road_id``, in ``TARGET_CRS``."""
    address_roads = pyogrio.read_dataframe(
        db_path,
        layer=address_roads_layer,
        columns=["full_road_name"],
        read_geometry=True,
        fid_as_index=True,
    )
    address_roads.index.name = "road_id"
    address_roads = address_roads.reset_index()
    if address_roads.geometry.name == "shape":
        address_roads = address_roads.rename_geometry("geometry")
    return address_roads.to_crs(TARGET_CRS)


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


def load_road_lines():
    """Load Topo50 road lines in ``TARGET_CRS`` with a nullable ``road_id`` column.

    ``road_id`` is parsed from ``metadata`` and links a road line to an address road.
    """
    road_lines = gpd.read_parquet(
        parquet_path / road_line_layer,
        columns=["id", "t50_fid", "name", "metadata", "geometry"],
    )
    road_lines["road_id"] = pd.to_numeric(
        road_lines["metadata"].map(metadata_road_id),
        errors="coerce",
    ).astype("Int64")
    return road_lines.to_crs(TARGET_CRS)


def export_name_mismatches(address_roads, road_lines):
    """Write and return linked roads whose names differ (case-insensitive).

    Only road lines with a ``road_id`` matching an address road are compared;
    two missing names count as a match.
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
    name_mismatches = matched_roads.loc[~names_match].copy()
    name_mismatches.to_parquet(names_mismatch_layer, index=False)
    return name_mismatches


def add_road_clusters(roads):
    """Add ``cluster_id`` and ``cluster_size`` columns grouping nearby roads.

    Roads whose centroids are within ``ROAD_CLUSTER_DISTANCE_METRES`` of each
    other are linked, and linked roads form a cluster (single-linkage, using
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
    road_neighbourhoods.geometry = road_centres.buffer(ROAD_CLUSTER_DISTANCE_METRES)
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


def export_address_roads_without_road_lines(address_roads, road_lines):
    """Write and return address roads with no nearby road line, with clusters.

    Each address road is reduced to a ``ADDRESS_ROAD_BUFFER_METRES`` buffer around
    its halfway point; buffers that touch no road line are kept. The output
    geometry is that buffer, not the original road line.
    """
    address_road_buffers = address_roads.copy()
    halfway_points = address_road_buffers.geometry.interpolate(0.5, normalized=True)
    address_road_buffers.geometry = halfway_points.buffer(ADDRESS_ROAD_BUFFER_METRES)
    intersections = gpd.sjoin(
        address_road_buffers,
        road_lines[["geometry"]],
        how="left",
        predicate="intersects",
    )
    no_road_lines = intersections.loc[intersections["index_right"].isna()].drop(
        columns="index_right"
    )
    no_road_lines = add_road_clusters(no_road_lines)
    no_road_lines.to_parquet(no_roadline_layer, index=False)
    return no_road_lines


def export_no_roadline_review_areas(clustered_roads):
    """Write and return one bounding box per cluster, with its ``cluster_count``."""
    review_areas = clustered_roads[
        ["cluster_id", "cluster_size", "geometry"]
    ].dissolve(by="cluster_id", aggfunc="first").reset_index()
    review_areas.geometry = review_areas.geometry.envelope
    review_areas = review_areas.rename(columns={"cluster_size": "cluster_count"})
    review_areas.to_parquet(no_roadline_review_layer, index=False)
    return review_areas


def main():
    """Run all comparisons and write the outputs to ``export_folder``."""
    # No options: settings are in this file. Parsing still gives a safe --help.
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    export_folder.mkdir(parents=True, exist_ok=True)
    address_roads = load_address_roads()
    road_lines = load_road_lines()
    name_mismatches = export_name_mismatches(address_roads, road_lines)
    no_road_lines = export_address_roads_without_road_lines(
        address_roads, road_lines
    )
    review_areas = export_no_roadline_review_areas(no_road_lines)
    print(f"Loaded {len(address_roads)} address roads")
    print(f"Loaded {len(road_lines)} road lines")
    print(f"Road lines with road_id: {road_lines['road_id'].notna().sum()}")
    print(f"Exported {len(name_mismatches)} name mismatches to {names_mismatch_layer}")
    print(
        f"Exported {len(no_road_lines)} address roads without road lines "
        f"to {no_roadline_layer}"
    )
    print(
        f"Exported {len(review_areas)} cluster review areas "
        f"to {no_roadline_review_layer}"
    )


if __name__ == "__main__":
    main()
