"""Flag multipart and very small line and polygon features in a GeoPackage.

Each layer is read and transformed to NZTM2000 (EPSG:2193) so sizes are in metres.
A feature is flagged when its geometry is:

- **multipart**: a MultiLineString or MultiPolygon with more than one part;
- **small**: a line shorter than ``small_threshold`` metres (``line_length_lt_1m``)
  or a polygon smaller than ``small_threshold`` square metres
  (``polygon_area_lt_1m2``), with the default threshold of 1;
- **empty**: a line or polygon geometry with no coordinates.

A feature can have more than one flag; ``geometry_check`` lists them separated by
``;``. Other geometry types (points, collections, curves) and null geometries are
not checked.

The flagged features from every layer are written to one CSV with the columns
``layer, id, t50_fid, type, subtype, created_at, geometry_check, part_count,
length_m, area_m2``. A field the layer does not have is left empty.
With ``--export-geojson``, each flagged feature is also written, with all its
attributes, to its own GeoJSON file named ``<layer>_<t50_fid>_<id>.geojson``,
in EPSG:2193.

With no ``--layers``, every line and polygon layer in the GeoPackage is checked.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio
import shapely

DEFAULT_GPKG_PATH = Path(r"C:\Data\toposource\topographic-data\topographic-data.gpkg")
DEFAULT_OUTPUT_CSV = Path(r"C:\Temp\export\size\multipart_count_features.csv")
DEFAULT_GEOJSON_FOLDER = Path(r"C:\Temp\export\size\multipart_feature_geojson")
DEFAULT_SMALL_THRESHOLD = 1.0

# Checks run in NZTM2000 so lengths are in metres and areas in square metres.
TARGET_CRS = "EPSG:2193"

ATTRIBUTE_FIELDS = ["id", "t50_fid", "type", "subtype", "created_at"]
CHECK_FIELDS = ["geometry_check", "part_count", "length_m", "area_m2"]
OUTPUT_FIELDS = ["layer", *ATTRIBUTE_FIELDS, *CHECK_FIELDS]

LINE_TYPES = {"LineString", "MultiLineString"}
POLYGON_TYPES = {"Polygon", "MultiPolygon"}

# pyogrio layer geometry types, e.g. "MultiPolygon", "LineString Z", "Polygon ZM".
LINE_OR_POLYGON_LAYER_TYPE = re.compile(r"^(multi)?(linestring|polygon)( ?z?m?)?$", re.IGNORECASE)


@dataclass(frozen=True)
class MultipartSizeConfig:
    """Input GeoPackage, layers, outputs and size threshold for one run."""

    gpkg_path: Path = DEFAULT_GPKG_PATH
    # None: check every line and polygon layer in the GeoPackage.
    layers: tuple[str, ...] | None = None
    output_csv: Path = DEFAULT_OUTPUT_CSV
    export_geojson: bool = False
    geojson_folder: Path = DEFAULT_GEOJSON_FOLDER
    # Lines shorter than this many metres, and polygons smaller than this many
    # square metres, are flagged.
    small_threshold: float = DEFAULT_SMALL_THRESHOLD


@dataclass(frozen=True)
class MultipartSizeResult:
    """Counts from one run. A feature with several flags counts once in ``flagged``."""

    layers_checked: int
    features_checked: int
    flagged: int
    multipart: int
    small: int
    empty: int
    geojson_written: int


class MultipartSizeChecker:
    """Find multipart, small and empty line and polygon features, and export them."""

    def __init__(self, config: MultipartSizeConfig | None = None) -> None:
        self.config = config or MultipartSizeConfig()

    # Loading

    def resolve_layers(self) -> tuple[str, ...]:
        """Return the configured layers, or every line and polygon layer in the GeoPackage."""
        if self.config.layers:
            return tuple(self.config.layers)
        layers = tuple(
            str(layer_name)
            for layer_name, geometry_type in pyogrio.list_layers(self.config.gpkg_path)
            if geometry_type and LINE_OR_POLYGON_LAYER_TYPE.match(str(geometry_type).strip())
        )
        if not layers:
            raise ValueError(f"No line or polygon layers found in {self.config.gpkg_path}")
        return layers

    def load_layer(self, layer_name: str) -> gpd.GeoDataFrame:
        """Read a layer with all its attributes and transform it to NZTM2000."""
        features = pyogrio.read_dataframe(self.config.gpkg_path, layer=layer_name, read_geometry=True)
        if features.crs is None:
            raise ValueError(f"Layer {layer_name!r} has no CRS")
        return features.to_crs(TARGET_CRS)

    # Checks

    def geometry_checks(self, features: gpd.GeoDataFrame) -> pd.DataFrame:
        """Return ``geometry_check``, ``part_count``, ``length_m`` and ``area_m2`` for each feature.

        ``geometry_check`` is an empty string for features that pass. ``part_count``
        is 0 for empty, null and unchecked geometries. ``length_m`` is set for lines
        and ``area_m2`` for polygons; the other is null.
        """
        geometry = features.geometry
        geometry_types = geometry.geom_type
        is_line = geometry_types.isin(LINE_TYPES)
        is_polygon = geometry_types.isin(POLYGON_TYPES)
        is_checked = is_line | is_polygon
        is_empty = is_checked & geometry.is_empty

        part_count = pd.Series(
            shapely.get_num_geometries(geometry.values), index=features.index
        ).where(is_checked, 0)
        length_m = geometry.length.where(is_line)
        area_m2 = geometry.area.where(is_polygon)
        threshold = self.config.small_threshold

        flags = pd.DataFrame(
            {
                "multipart": part_count > 1,
                "line_length_lt_1m": is_line & ~is_empty & (length_m < threshold),
                "polygon_area_lt_1m2": is_polygon & ~is_empty & (area_m2 < threshold),
                "empty": is_empty,
            },
            index=features.index,
        )
        geometry_check = pd.Series("", index=features.index, dtype="object")
        for label in flags:
            geometry_check = geometry_check.where(~flags[label], geometry_check + ";" + label)
        geometry_check = geometry_check.str.lstrip(";")
        return pd.DataFrame(
            {
                "geometry_check": geometry_check,
                "part_count": part_count.astype("Int64"),
                "length_m": length_m,
                "area_m2": area_m2,
            },
            index=features.index,
        )

    def check_layer(self, layer_name: str) -> tuple[gpd.GeoDataFrame, int]:
        """Return a layer's flagged features and its feature count.

        The flagged features keep all their attributes, with ``layer`` first and the
        check columns added.
        """
        features = self.load_layer(layer_name)
        checks = self.geometry_checks(features)
        flagged = features.loc[checks["geometry_check"] != ""].copy()
        for field_name in CHECK_FIELDS:
            flagged[field_name] = checks.loc[flagged.index, field_name]
        flagged.insert(0, "layer", layer_name)
        return flagged, len(features)

    @staticmethod
    def csv_rows(flagged: gpd.GeoDataFrame) -> pd.DataFrame:
        """Return the CSV columns, adding missing attribute fields as null.

        ``t50_fid`` is converted to a nullable integer; values that are not
        whole numbers become null.
        """
        rows = pd.DataFrame(flagged.drop(columns=flagged.geometry.name))
        for field_name in OUTPUT_FIELDS:
            if field_name not in rows:
                rows[field_name] = pd.NA
        rows = rows[OUTPUT_FIELDS].copy()
        rows["t50_fid"] = pd.to_numeric(rows["t50_fid"], errors="coerce").astype("Int64")
        return rows

    # Output

    @staticmethod
    def geojson_file_name(layer_name: str, feature: pd.Series, row_label: object) -> str:
        """Return ``<layer>_<t50_fid>_<id>.geojson``.

        A missing ``t50_fid`` is written as ``no-t50fid``, and a missing ``id`` is
        replaced by the feature's row number in the layer, so names stay unique.
        """
        t50_fid = pd.to_numeric(pd.Series([feature.get("t50_fid")]), errors="coerce").iloc[0]
        t50_part = str(int(t50_fid)) if pd.notna(t50_fid) and float(t50_fid).is_integer() else "no-t50fid"
        feature_id = feature.get("id")
        id_part = str(feature_id) if feature_id is not None and pd.notna(feature_id) else f"row{row_label}"
        return f"{layer_name}_{t50_part}_{id_part}.geojson"

    def write_geojson_files(self, flagged: gpd.GeoDataFrame) -> int:
        """Write each flagged feature, with all its attributes, to its own GeoJSON file.

        Returns the number of files written.
        """
        folder = self.config.geojson_folder
        folder.mkdir(parents=True, exist_ok=True)
        features = flagged.drop(columns=["layer", *CHECK_FIELDS])
        for row_label, feature in features.iterrows():
            file_name = self.geojson_file_name(flagged.at[row_label, "layer"], feature, row_label)
            features.loc[[row_label]].to_file(folder / file_name, driver="GeoJSON")
        return len(features)

    # Run

    def run(self) -> MultipartSizeResult:
        """Check every layer, write the CSV (and GeoJSON files), and print and return the counts."""
        config = self.config
        layers = self.resolve_layers()
        csv_parts = []
        features_checked = 0
        geojson_written = 0

        for layer_name in layers:
            flagged, layer_feature_count = self.check_layer(layer_name)
            features_checked += layer_feature_count
            print(f"{layer_name}: {len(flagged)} flagged")
            csv_parts.append(self.csv_rows(flagged))
            if config.export_geojson and not flagged.empty:
                geojson_written += self.write_geojson_files(flagged)

        rows = pd.concat(csv_parts, ignore_index=True)
        config.output_csv.parent.mkdir(parents=True, exist_ok=True)
        rows.to_csv(config.output_csv, index=False, encoding="utf-8")

        checks = rows["geometry_check"].str.split(";")
        result = MultipartSizeResult(
            layers_checked=len(layers),
            features_checked=features_checked,
            flagged=len(rows),
            multipart=int(checks.map(lambda labels: "multipart" in labels).sum()),
            small=int(
                checks.map(
                    lambda labels: "line_length_lt_1m" in labels or "polygon_area_lt_1m2" in labels
                ).sum()
            ),
            empty=int(checks.map(lambda labels: "empty" in labels).sum()),
            geojson_written=geojson_written,
        )
        print(f"Checked {result.features_checked} features in {result.layers_checked} layer(s)")
        print(
            f"Flagged {result.flagged} feature(s): {result.multipart} multipart, "
            f"{result.small} small, {result.empty} empty"
        )
        print(f"Wrote {config.output_csv}")
        if config.export_geojson:
            print(f"Wrote {result.geojson_written} GeoJSON file(s) to {config.geojson_folder}")
        return result


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line interface."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--gpkg", type=Path, default=DEFAULT_GPKG_PATH, help="Input GeoPackage.")
    parser.add_argument(
        "--layers",
        nargs="+",
        default=None,
        help="Layers to check (default: every line and polygon layer).",
    )
    parser.add_argument(
        "--output-csv", type=Path, default=DEFAULT_OUTPUT_CSV, help="CSV of flagged features."
    )
    parser.add_argument(
        "--export-geojson",
        action="store_true",
        help="Also write each flagged feature to its own GeoJSON file.",
    )
    parser.add_argument(
        "--geojson-folder",
        type=Path,
        default=DEFAULT_GEOJSON_FOLDER,
        help="Folder for the GeoJSON files (with --export-geojson).",
    )
    parser.add_argument(
        "--small-threshold",
        type=float,
        default=DEFAULT_SMALL_THRESHOLD,
        help="Flag lines shorter than this many metres and polygons smaller than this many square metres (default: 1).",
    )
    return parser


def config_from_args(args: argparse.Namespace) -> MultipartSizeConfig:
    """Convert parsed arguments into a config."""
    return MultipartSizeConfig(
        gpkg_path=args.gpkg,
        layers=tuple(args.layers) if args.layers else None,
        output_csv=args.output_csv,
        export_geojson=args.export_geojson,
        geojson_folder=args.geojson_folder,
        small_threshold=args.small_threshold,
    )


def main() -> None:
    """Command-line entry point (``check-multipart-size``)."""
    args = build_parser().parse_args()
    MultipartSizeChecker(config_from_args(args)).run()


if __name__ == "__main__":
    main()
