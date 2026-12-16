"""Compare Topo50 road line names with the NZ roads pilot (address roads).

Reads the ``road_line`` layer of the Topo50 ``topographic-data`` GeoPackage
(``t50_fid``, ``name`` and the ``metadata`` JSON). Each road line's ``source_id`` is
the ``source_key_value`` of its ``metadata`` entry with ``source_key_name`` of
``road_id``. Road lines are joined to the address roads on
``source_id`` = ``road_id`` (the address road FID in the ``nz-roads-pilot``
GeoPackage), and the road line ``name`` is set beside the address road
``full_road_name`` (upper case). A null name means no name.

By default only joined road lines whose ``name`` does not match ``full_road_name``
(ignoring case; a missing ``name`` counts as not matching) are written, to
``road_line_names_mismatch.csv`` / ``.parquet``. With ``--all`` every road line is
written to ``road_line_names_export.csv`` and the joined ones to
``road_line_names_export.parquet``.

Columns: ``t50_fid``, ``source_id``, ``name``, ``road_id``, ``full_road_name`` and
``name_matches`` (null when the road line was not joined). The GeoParquet file has
the address road geometry.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

from .road_line_compare import metadata_road_id

# Address roads (NZ roads pilot); the GeoPackage FID is the road_id.
DEFAULT_ROADS_GPKG = Path(r"C:\Data\Topo50\kart-source\nz_addresses\nz-roads-pilot\nz-roads-pilot.gpkg")
DEFAULT_ROADS_LAYER = "nz_roads_pilot"

# Topo50 road lines.
DEFAULT_ROAD_LINE_GPKG = Path(r"C:\Data\toposource\topographic-data\topographic-data.gpkg")
DEFAULT_ROAD_LINE_LAYER = "road_line"

DEFAULT_OUTPUT_FOLDER = Path(r"C:\Temp\export\road_line_compare")

OUTPUT_COLUMNS = ["t50_fid", "source_id", "name", "road_id", "full_road_name", "name_matches"]


@dataclass(frozen=True)
class RoadLineNamesConfig:
	"""Inputs, output folder and export mode for one comparison run."""

	roads_gpkg: Path = DEFAULT_ROADS_GPKG
	roads_layer: str = DEFAULT_ROADS_LAYER
	road_line_gpkg: Path = DEFAULT_ROAD_LINE_GPKG
	road_line_layer: str = DEFAULT_ROAD_LINE_LAYER
	output_folder: Path = DEFAULT_OUTPUT_FOLDER
	# True (default): only joined road lines whose name does not match.
	mismatches_only: bool = True

	@property
	def output_stem(self) -> str:
		"""Output file name without extension, by export mode."""
		return "road_line_names_mismatch" if self.mismatches_only else "road_line_names_export"

	@property
	def output_csv(self) -> Path:
		"""CSV output path."""
		return self.output_folder / f"{self.output_stem}.csv"

	@property
	def output_geoparquet(self) -> Path:
		"""GeoParquet output path."""
		return self.output_folder / f"{self.output_stem}.parquet"


@dataclass(frozen=True)
class RoadLineNamesResult:
	"""Counts and output paths from one run."""

	road_line_count: int
	with_source_id: int
	joined: int
	mismatches: int
	exported: int
	output_csv: Path
	output_geoparquet: Path


def blank_to_null(names: pd.Series) -> pd.Series:
	"""Return names as strings, with blank or whitespace-only names as null."""
	names = names.astype("string").str.strip()
	return names.where(names.ne(""))


class RoadLineNameComparer:
	"""Join road lines to address roads on ``source_id`` = ``road_id`` and compare names."""

	def __init__(self, config: RoadLineNamesConfig | None = None) -> None:
		self.config = config or RoadLineNamesConfig()

	def load_roads(self) -> gpd.GeoDataFrame:
		"""Load address roads with ``road_id`` (GeoPackage FID) and ``full_road_name``."""
		roads = pyogrio.read_dataframe(
			self.config.roads_gpkg,
			layer=self.config.roads_layer,
			columns=["full_road_name"],
			read_geometry=True,
			fid_as_index=True,
		)
		roads.index.name = "road_id"
		return roads.reset_index()

	def load_road_lines(self) -> pd.DataFrame:
		"""Load road line ``t50_fid`` and ``name``, with ``source_id`` from ``metadata``.

		``source_id`` is a nullable integer; it is missing when ``metadata`` is null,
		invalid, or has no ``road_id`` entry.
		"""
		road_lines = pyogrio.read_dataframe(
			self.config.road_line_gpkg,
			layer=self.config.road_line_layer,
			columns=["t50_fid", "name", "metadata"],
			read_geometry=False,
		)
		road_lines["source_id"] = pd.to_numeric(
			road_lines["metadata"].map(metadata_road_id),
			errors="coerce",
		).astype("Int64")
		return road_lines.drop(columns="metadata")

	def join(self, road_lines: pd.DataFrame, roads: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
		"""Left-join road lines to address roads and add ``name_matches``.

		``name_matches`` compares ``name`` with ``full_road_name`` ignoring case; a
		missing name on one side only is a mismatch. It is null for road lines that
		were not joined.
		"""
		joined = road_lines.merge(
			roads,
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
		return gpd.GeoDataFrame(joined, geometry="geometry", crs=roads.crs)

	def select_output(self, joined: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
		"""Return the rows to export: mismatches only, or every road line."""
		if self.config.mismatches_only:
			return joined.loc[joined["name_matches"].eq(False).fillna(False)]
		return joined

	def write(self, rows: gpd.GeoDataFrame) -> None:
		"""Write all rows to CSV and the joined rows (with geometry) to GeoParquet."""
		self.config.output_folder.mkdir(parents=True, exist_ok=True)
		rows[OUTPUT_COLUMNS].to_csv(self.config.output_csv, index=False, encoding="utf-8")
		joined_rows = rows.loc[rows["road_id"].notna(), OUTPUT_COLUMNS + ["geometry"]]
		joined_rows.to_parquet(self.config.output_geoparquet, index=False)

	def run(self) -> RoadLineNamesResult:
		"""Load, join, select and write; print and return the counts."""
		road_lines = self.load_road_lines()
		joined = self.join(road_lines, self.load_roads())
		rows = self.select_output(joined)
		self.write(rows)

		result = RoadLineNamesResult(
			road_line_count=len(joined),
			with_source_id=int(joined["source_id"].notna().sum()),
			joined=int(joined["road_id"].notna().sum()),
			mismatches=int(joined["name_matches"].eq(False).sum()),
			exported=len(rows),
			output_csv=self.config.output_csv,
			output_geoparquet=self.config.output_geoparquet,
		)
		print(
			f"Road lines: {result.road_line_count}, with source_id: {result.with_source_id}, "
			f"joined: {result.joined}, name mismatches: {result.mismatches}"
		)
		print(f"Wrote {result.exported} rows to {result.output_csv}")
		print(f"Wrote {result.output_geoparquet}")
		return result


def build_parser() -> argparse.ArgumentParser:
	"""Build the command-line interface."""
	parser = argparse.ArgumentParser(
		description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
	)
	parser.add_argument("--road-line-gpkg", type=Path, default=DEFAULT_ROAD_LINE_GPKG, help="Topo50 GeoPackage.")
	parser.add_argument("--road-line-layer", default=DEFAULT_ROAD_LINE_LAYER, help="Road line layer.")
	parser.add_argument("--roads-gpkg", type=Path, default=DEFAULT_ROADS_GPKG, help="Address roads GeoPackage.")
	parser.add_argument("--roads-layer", default=DEFAULT_ROADS_LAYER, help="Address roads layer.")
	parser.add_argument("--output-folder", type=Path, default=DEFAULT_OUTPUT_FOLDER, help="Output folder.")
	parser.add_argument(
		"--all",
		action="store_true",
		help="Export every road line, not only joined road lines whose name does not match.",
	)
	return parser


def config_from_args(args: argparse.Namespace) -> RoadLineNamesConfig:
	"""Convert parsed arguments into a config."""
	return RoadLineNamesConfig(
		roads_gpkg=args.roads_gpkg,
		roads_layer=args.roads_layer,
		road_line_gpkg=args.road_line_gpkg,
		road_line_layer=args.road_line_layer,
		output_folder=args.output_folder,
		mismatches_only=not args.all,
	)


def main() -> None:
	"""Command-line entry point (``road-line-names``)."""
	args = build_parser().parse_args()
	RoadLineNameComparer(config_from_args(args)).run()


if __name__ == "__main__":
	main()
