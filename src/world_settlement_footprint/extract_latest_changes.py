"""Extract latest-change polygons and points from a WSF tracker raster.

Each WSF tracker pixel holds the six-monthly period index in which it first became
built-up (1 = by 2016-07-01, then +6 months per index; 0 = nodata). Pixels equal to
``latest_6months`` (by default the highest value in the raster, i.e. the newest
period) are polygonised (4-connected) and each polygon also gets an interior point.
Both layers are written to a GeoPackage in the raster's CRS.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from pathlib import Path
import sqlite3

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import shapes
from shapely.geometry import shape


DEFAULT_DATA_PATH = Path(r"C:\Data\wsf\layers")
DEFAULT_RASTER_LAYER = "wsf_tracker_queenstown.tif"
# None = use the highest WSF period index found in the raster (the newest period).
DEFAULT_LATEST_6MONTHS: int | None = None
DEFAULT_CHANGE_PATH = Path(r"C:\Data\wsf\layers\change")
DEFAULT_CHANGE_DB = "wsf_change.gpkg"
DEFAULT_LAYER_PREFIX = "queenstown"


@dataclass(frozen=True)
class LatestChangesConfig:
	"""Configuration for extracting latest-change polygons and points."""

	data_path: Path = DEFAULT_DATA_PATH
	raster_layer: str = DEFAULT_RASTER_LAYER
	latest_6months: int | None = DEFAULT_LATEST_6MONTHS
	change_path: Path = DEFAULT_CHANGE_PATH
	change_db: str = DEFAULT_CHANGE_DB
	layer_prefix: str = DEFAULT_LAYER_PREFIX

	def resolved(self) -> LatestChangesConfig:
		"""Return this config with ``latest_6months`` set, reading the raster if it is None."""
		if self.latest_6months is not None:
			return self
		return replace(self, latest_6months=highest_raster_value(self.raster_path))

	def _value(self) -> int:
		if self.latest_6months is None:
			raise ValueError("latest_6months is not set yet; call resolved() first")
		return self.latest_6months

	@property
	def raster_path(self) -> Path:
		"""Input GeoTIFF path."""
		return self.data_path / self.raster_layer

	@property
	def gpkg_path(self) -> Path:
		"""Output GeoPackage path."""
		return self.change_path / self.change_db

	@property
	def change_layer(self) -> str:
		"""Polygon layer name, e.g. ``queenstown_change_20id``."""
		return f"{self.layer_prefix}_change_{self._value()}id"

	@property
	def change_layer_points(self) -> str:
		"""Point layer name, e.g. ``queenstown_change_points_20id``."""
		return f"{self.layer_prefix}_change_points_{self._value()}id"


@dataclass(frozen=True)
class LatestChangesResult:
	"""Output metadata for one latest-change extraction run."""

	gpkg_path: Path
	change_layer: str
	change_layer_points: str
	polygon_count: int
	point_count: int


def highest_raster_value(raster_path: Path) -> int:
	"""Return the highest valid value (above 0) in band 1: the newest WSF period index."""
	if not raster_path.exists():
		raise FileNotFoundError(f"Raster not found: {raster_path}")
	with rasterio.open(raster_path) as src:
		band = src.read(1, masked=True)
	valid = band.compressed()
	valid = valid[valid > 0]
	if valid.size == 0:
		raise ValueError(f"No values above 0 in {raster_path}")
	return int(valid.max())


def drop_layer_if_exists(gpkg_path: Path, layer_name: str) -> None:
	"""Drop an existing layer in a GeoPackage so writes are idempotent."""
	if not gpkg_path.exists():
		return

	with sqlite3.connect(gpkg_path) as conn:
		cur = conn.cursor()
		cur.execute(
			"SELECT name FROM sqlite_master WHERE type='table' AND name=?",
			(layer_name,),
		)
		if cur.fetchone() is None:
			return

		sanitized_layer = layer_name.replace('"', '""')
		quoted_layer = f'"{sanitized_layer}"'
		cur.execute(f"DROP TABLE {quoted_layer}")
		cur.execute("DELETE FROM gpkg_contents WHERE table_name=?", (layer_name,))
		cur.execute("DELETE FROM gpkg_geometry_columns WHERE table_name=?", (layer_name,))
		cur.execute("DELETE FROM gpkg_extensions WHERE table_name=?", (layer_name,))
		conn.commit()


class LatestChangesExtractor:
	"""Extract latest-change polygons and representative points from a raster."""

	def __init__(self, config: LatestChangesConfig) -> None:
		"""Store the config; an automatic ``latest_6months`` is resolved when building outputs."""
		self.config = config

	def build_change_polygons(self) -> gpd.GeoDataFrame:
		"""Polygonize cells whose raster value matches the configured change class."""
		self.config = self.config.resolved()
		print(f"Extracting WSF value {self.config.latest_6months} from {self.config.raster_path}")
		with rasterio.open(self.config.raster_path) as src:
			band = src.read(1, masked=True)

			value_mask = (~band.mask) & (band.data == self.config.latest_6months)
			mask_as_uint8 = value_mask.astype(np.uint8)

			geoms = list(shapes(mask_as_uint8, mask=value_mask, transform=src.transform))

			records = []
			for geom, val in geoms:
				if int(val) != 1:
					continue
				records.append({"value": self.config.latest_6months, "geometry": shape(geom)})

			if not records:
				return gpd.GeoDataFrame(
					{"change_id": [], "value": [], "geometry": []},
					geometry="geometry",
					crs=src.crs,
				)

			polygons = gpd.GeoDataFrame(records, geometry="geometry", crs=src.crs)
			polygons.insert(0, "change_id", range(1, len(polygons) + 1))
			return polygons

	def build_change_points(self, change_polygons: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
		"""Create one interior representative point for each change polygon."""
		change_points = change_polygons.copy()
		change_points.geometry = change_points.geometry.representative_point()
		return change_points

	def run(self) -> LatestChangesResult:
		"""Write polygon and point outputs to the configured GeoPackage."""
		self.config.change_path.mkdir(parents=True, exist_ok=True)

		if not self.config.raster_path.exists():
			raise FileNotFoundError(f"Raster not found: {self.config.raster_path}")

		change_polygons = self.build_change_polygons()
		change_points = self.build_change_points(change_polygons)

		drop_layer_if_exists(self.config.gpkg_path, self.config.change_layer)
		change_polygons.to_file(self.config.gpkg_path, layer=self.config.change_layer, driver="GPKG")

		drop_layer_if_exists(self.config.gpkg_path, self.config.change_layer_points)
		change_points.to_file(self.config.gpkg_path, layer=self.config.change_layer_points, driver="GPKG")

		print(
			f"Saved {len(change_polygons)} polygons to {self.config.gpkg_path} "
			f"layer '{self.config.change_layer}'"
		)
		print(
			f"Saved {len(change_points)} points to {self.config.gpkg_path} "
			f"layer '{self.config.change_layer_points}'"
		)

		return LatestChangesResult(
			gpkg_path=self.config.gpkg_path,
			change_layer=self.config.change_layer,
			change_layer_points=self.config.change_layer_points,
			polygon_count=len(change_polygons),
			point_count=len(change_points),
		)


def build_parser() -> argparse.ArgumentParser:
	"""Build the command-line interface for latest-change extraction."""
	parser = argparse.ArgumentParser(
		description="Extract latest-change polygons and points from a WSF tracker raster.",
	)
	parser.add_argument("--data-path", default=str(DEFAULT_DATA_PATH), help="Folder containing the raster.")
	parser.add_argument("--raster-layer", default=DEFAULT_RASTER_LAYER, help="Raster filename to process.")
	parser.add_argument(
		"--latest-6months",
		default=DEFAULT_LATEST_6MONTHS,
		type=int,
		help="WSF period index to extract, e.g. 20 = to 2026-01-01 (default: highest value in the raster).",
	)
	parser.add_argument("--change-path", default=str(DEFAULT_CHANGE_PATH), help="Folder for GeoPackage output.")
	parser.add_argument("--change-db", default=DEFAULT_CHANGE_DB, help="GeoPackage filename.")
	parser.add_argument("--layer-prefix", default=DEFAULT_LAYER_PREFIX, help="Prefix used for output layer names.")
	return parser


def config_from_args(args: argparse.Namespace) -> LatestChangesConfig:
	"""Convert parsed CLI arguments into a latest-change extraction config."""
	return LatestChangesConfig(
		data_path=Path(args.data_path),
		raster_layer=args.raster_layer,
		latest_6months=args.latest_6months,
		change_path=Path(args.change_path),
		change_db=args.change_db,
		layer_prefix=args.layer_prefix,
	)


def main() -> None:
	"""Parse CLI arguments and execute the extraction workflow."""
	parser = build_parser()
	args = parser.parse_args()
	extractor = LatestChangesExtractor(config_from_args(args))
	extractor.run()


if __name__ == "__main__":
	main()


