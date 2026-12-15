"""Cluster latest-change points derived from a WSF tracker raster.

Runs the ``extract_latest_changes`` polygon/point extraction, projects the results
to NZTM2000 (so distances are metres) and groups the points with DBSCAN. Writes four
GeoPackage layers: change polygons, change points, clustered points (``cluster_id``,
``-1`` = noise) and one convex-hull polygon per cluster.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from pathlib import Path

import geopandas as gpd
import numpy as np
from sklearn.cluster import DBSCAN

from .extract_latest_changes import LatestChangesConfig, LatestChangesExtractor, drop_layer_if_exists


DEFAULT_NZTM2000_EPSG = 2193
DEFAULT_DBSCAN_EPS_M = 250
DEFAULT_DBSCAN_MIN_SAMPLES = 6


@dataclass(frozen=True)
class LatestChangesClusterConfig:
    """Configuration for clustering latest-change points."""

    extraction_config: LatestChangesConfig = LatestChangesConfig()
    nztm2000_epsg: int = DEFAULT_NZTM2000_EPSG
    dbscan_eps_m: int = DEFAULT_DBSCAN_EPS_M
    dbscan_min_samples: int = DEFAULT_DBSCAN_MIN_SAMPLES

    @property
    def clustered_points_layer(self) -> str:
        """Clustered point layer name, e.g. ``queenstown_change_points_clustered_20id``."""
        return (
            f"{self.extraction_config.layer_prefix}_change_points_clustered_"
            f"{self.extraction_config.latest_6months}id"
        )

    @property
    def cluster_polygons_layer(self) -> str:
        """Cluster hull layer name, e.g. ``queenstown_change_clusters_20id``."""
        return (
            f"{self.extraction_config.layer_prefix}_change_clusters_"
            f"{self.extraction_config.latest_6months}id"
        )


@dataclass(frozen=True)
class LatestChangesClusterResult:
    """Output metadata for one clustering run."""

    clustered_points_layer: str
    cluster_polygons_layer: str
    point_count: int
    cluster_count: int
    noise_count: int


class LatestChangesClusterer:
    """Project latest-change points to NZTM2000 and cluster them with DBSCAN."""

    def __init__(self, config: LatestChangesClusterConfig) -> None:
        self.config = config
        self.extractor = LatestChangesExtractor(config.extraction_config)

    def cluster_points_dbscan(self, points_nztm: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
        """Assign DBSCAN cluster labels to projected change points.

        A cluster needs ``dbscan_min_samples`` points within ``dbscan_eps_m`` metres
        of a core point; other points get ``cluster_id`` -1 and ``is_noise`` True.
        """
        clustered = points_nztm.copy()

        if clustered.empty:
            clustered["cluster_id"] = []
            clustered["is_noise"] = []
            clustered["cluster_method"] = []
            clustered["cluster_eps_m"] = []
            clustered["cluster_min_samples"] = []
            return clustered

        coords = np.column_stack((clustered.geometry.x.to_numpy(), clustered.geometry.y.to_numpy()))
        model = DBSCAN(eps=self.config.dbscan_eps_m, min_samples=self.config.dbscan_min_samples)
        labels = model.fit_predict(coords)

        clustered["cluster_id"] = labels.astype(int)
        clustered["is_noise"] = clustered["cluster_id"] == -1
        clustered["cluster_method"] = "DBSCAN"
        clustered["cluster_eps_m"] = float(self.config.dbscan_eps_m)
        clustered["cluster_min_samples"] = int(self.config.dbscan_min_samples)
        return clustered

    def cluster_polygons_from_points(self, clustered_points: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
        """Build one convex-hull summary polygon per non-noise cluster."""
        cluster_members = clustered_points.loc[clustered_points["cluster_id"] >= 0].copy()

        if cluster_members.empty:
            return gpd.GeoDataFrame(
                {
                    "cluster_id": [],
                    "point_count": [],
                    "cluster_method": [],
                    "cluster_eps_m": [],
                    "cluster_min_samples": [],
                    "geometry": [],
                },
                geometry="geometry",
                crs=clustered_points.crs,
            )

        records = []
        for cluster_id, group in cluster_members.groupby("cluster_id"):
            hull = group.union_all().convex_hull
            records.append(
                {
                    "cluster_id": int(cluster_id),
                    "point_count": int(len(group)),
                    "cluster_method": "DBSCAN",
                    "cluster_eps_m": float(self.config.dbscan_eps_m),
                    "cluster_min_samples": int(self.config.dbscan_min_samples),
                    "geometry": hull,
                }
            )

        clusters = gpd.GeoDataFrame(records, geometry="geometry", crs=clustered_points.crs)
        clusters["cluster_area_m2"] = clusters.geometry.area
        return clusters

    def run(self) -> LatestChangesClusterResult:
        """Extract, project, cluster, and write all latest-change outputs.

        An automatic ``latest_6months`` is read from the raster first, so the layer
        names carry the value actually used.

        Existing layers with the same names are replaced. The change polygon and
        point layers share names with ``extract_latest_changes.py``, which writes
        them in the raster CRS instead of NZTM2000.
        """
        extraction_config = self.config.extraction_config
        extraction_config.change_path.mkdir(parents=True, exist_ok=True)

        if not extraction_config.raster_path.exists():
            raise FileNotFoundError(f"Raster not found: {extraction_config.raster_path}")

        self.config = replace(self.config, extraction_config=extraction_config.resolved())
        extraction_config = self.config.extraction_config
        self.extractor = LatestChangesExtractor(extraction_config)

        change_polygons = self.extractor.build_change_polygons()
        change_points = self.extractor.build_change_points(change_polygons)

        change_polygons_nztm = change_polygons.to_crs(epsg=self.config.nztm2000_epsg)
        change_points_nztm = change_points.to_crs(epsg=self.config.nztm2000_epsg)

        clustered_points = self.cluster_points_dbscan(change_points_nztm)
        cluster_polygons = self.cluster_polygons_from_points(clustered_points)

        drop_layer_if_exists(extraction_config.gpkg_path, extraction_config.change_layer)
        drop_layer_if_exists(extraction_config.gpkg_path, extraction_config.change_layer_points)
        drop_layer_if_exists(extraction_config.gpkg_path, self.config.clustered_points_layer)
        drop_layer_if_exists(extraction_config.gpkg_path, self.config.cluster_polygons_layer)

        change_polygons_nztm.to_file(extraction_config.gpkg_path, layer=extraction_config.change_layer, driver="GPKG")
        change_points_nztm.to_file(extraction_config.gpkg_path, layer=extraction_config.change_layer_points, driver="GPKG")
        clustered_points.to_file(extraction_config.gpkg_path, layer=self.config.clustered_points_layer, driver="GPKG")
        cluster_polygons.to_file(extraction_config.gpkg_path, layer=self.config.cluster_polygons_layer, driver="GPKG")

        noise_count = int((clustered_points["cluster_id"] == -1).sum()) if not clustered_points.empty else 0
        cluster_count = int(cluster_polygons["cluster_id"].nunique()) if not cluster_polygons.empty else 0

        print(f"Projection: EPSG:{self.config.nztm2000_epsg} (NZTM2000)")
        print(f"Saved {len(change_polygons_nztm)} polygons to layer '{extraction_config.change_layer}'")
        print(f"Saved {len(change_points_nztm)} points to layer '{extraction_config.change_layer_points}'")
        print(
            "DBSCAN cluster identification: "
            f"eps={self.config.dbscan_eps_m}m, min_samples={self.config.dbscan_min_samples}; "
            "cluster_id=-1 denotes noise"
        )
        print(
            f"Saved {len(clustered_points)} clustered points to layer '{self.config.clustered_points_layer}' "
            f"({cluster_count} clusters, {noise_count} noise points)"
        )
        print(f"Saved {len(cluster_polygons)} cluster polygons to layer '{self.config.cluster_polygons_layer}'")

        return LatestChangesClusterResult(
            clustered_points_layer=self.config.clustered_points_layer,
            cluster_polygons_layer=self.config.cluster_polygons_layer,
            point_count=len(clustered_points),
            cluster_count=cluster_count,
            noise_count=noise_count,
        )


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line interface for clustering latest-change points."""
    parser = argparse.ArgumentParser(
        description="Cluster latest-change points derived from a WSF tracker raster.",
    )
    parser.add_argument("--data-path", default=str(LatestChangesConfig().data_path), help="Folder containing the raster.")
    parser.add_argument("--raster-layer", default=LatestChangesConfig().raster_layer, help="Raster filename to process.")
    parser.add_argument(
        "--latest-6months",
        default=LatestChangesConfig().latest_6months,
        type=int,
        help="WSF period index to extract, e.g. 20 = to 2026-01-01 (default: highest value in the raster).",
    )
    parser.add_argument("--change-path", default=str(LatestChangesConfig().change_path), help="Folder for GeoPackage output.")
    parser.add_argument("--change-db", default=LatestChangesConfig().change_db, help="GeoPackage filename.")
    parser.add_argument("--layer-prefix", default=LatestChangesConfig().layer_prefix, help="Prefix used for output layer names.")
    parser.add_argument("--nztm2000-epsg", default=DEFAULT_NZTM2000_EPSG, type=int, help="Projected CRS EPSG code used for clustering.")
    parser.add_argument("--dbscan-eps-m", default=DEFAULT_DBSCAN_EPS_M, type=int, help="DBSCAN neighborhood distance in meters.")
    parser.add_argument("--dbscan-min-samples", default=DEFAULT_DBSCAN_MIN_SAMPLES, type=int, help="DBSCAN minimum samples for a core point.")
    return parser


def config_from_args(args: argparse.Namespace) -> LatestChangesClusterConfig:
    """Convert parsed CLI arguments into a clustering config."""
    extraction_config = LatestChangesConfig(
        data_path=Path(args.data_path),
        raster_layer=args.raster_layer,
        latest_6months=args.latest_6months,
        change_path=Path(args.change_path),
        change_db=args.change_db,
        layer_prefix=args.layer_prefix,
    )
    return LatestChangesClusterConfig(
        extraction_config=extraction_config,
        nztm2000_epsg=args.nztm2000_epsg,
        dbscan_eps_m=args.dbscan_eps_m,
        dbscan_min_samples=args.dbscan_min_samples,
    )


def main() -> None:
    """Parse CLI arguments and execute the clustering workflow."""
    parser = build_parser()
    args = parser.parse_args()
    LatestChangesClusterer(config_from_args(args)).run()


if __name__ == "__main__":
    main()
