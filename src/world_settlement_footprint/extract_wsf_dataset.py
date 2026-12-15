"""Download and clip WSF layers for a configured bounding box.

WSF - World Settlement Footprint Tracker - https://source.coop/mindearth/wsf

The dataset is a public GeoZarr store (EPSG:4326, ~10 m) on Source Cooperative's S3
bucket. Only the latest release is kept and it is renamed every six months
(``World_WSF_<YYMM>.zarr``), so by default the newest release is found by listing
the bucket. Each variable (currently ``wsf_tracker``) is written to one GeoTIFF.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

import obstore
import rioxarray  # noqa: F401 - registers the .rio accessor
import xarray as xr
from zarr.storage import ObjectStore


DEFAULT_BUCKET = "us-west-2.opendata.source.coop"
DEFAULT_REGION = "us-west-2"
# Folder holding the release; the release name itself changes every six months.
DEFAULT_DATASET_ROOT = "mindearth/wsf"
RELEASE_PATTERN = re.compile(r"World_WSF_(\d{4})\.zarr$")
# Group "0" is native resolution; groups 1-11 are median overviews, not for analysis.
DEFAULT_GROUP = "0"
DEFAULT_OUT_DIR = Path(r"C:\data\wsf")


@dataclass(frozen=True)
class BoundingBox:
    """Geographic extent in longitude/latitude coordinates."""

    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float


@dataclass(frozen=True)
class WsfDatasetExtractorConfig:
    """Configuration for one WSF extraction run."""

    name: str
    bbox: BoundingBox
    out_dir: Path = DEFAULT_OUT_DIR
    bucket: str = DEFAULT_BUCKET
    # None finds the newest World_WSF_<YYMM>.zarr under DEFAULT_DATASET_ROOT.
    prefix: str | None = None
    group: str = DEFAULT_GROUP


def _s3_store(bucket: str, prefix: str) -> obstore.store.S3Store:
    """Return an anonymous (unsigned) S3 store for the public bucket."""

    return obstore.store.S3Store(
        bucket=bucket,
        prefix=prefix,
        config={"aws_skip_signature": "true", "aws_region": DEFAULT_REGION},
    )


def find_latest_release_prefix(bucket: str = DEFAULT_BUCKET, dataset_root: str = DEFAULT_DATASET_ROOT) -> str:
    """Return the S3 prefix of the newest ``World_WSF_<YYMM>.zarr`` release."""

    listing = obstore.list_with_delimiter(_s3_store(bucket, dataset_root))
    releases = {
        match.group(1): name
        for name in listing["common_prefixes"]
        if (match := RELEASE_PATTERN.search(name.rstrip("/")))
    }
    if not releases:
        raise FileNotFoundError(f"No World_WSF_<YYMM>.zarr release found in s3://{bucket}/{dataset_root}")
    return f"{dataset_root}/{releases[max(releases)]}"


class WsfDatasetExtractor:
    """Download WSF variables, clip them to a bounding box, and save GeoTIFF outputs."""

    def __init__(self, config: WsfDatasetExtractorConfig) -> None:
        self.config = config

    def _open_dataset(self) -> xr.Dataset:
        """Open the configured (or newest) WSF Zarr release from the public object store."""

        prefix = self.config.prefix or find_latest_release_prefix(self.config.bucket)
        print(f"Opening s3://{self.config.bucket}/{prefix} group {self.config.group}")
        zarr_store = ObjectStore(_s3_store(self.config.bucket, prefix), read_only=True)
        return xr.open_zarr(zarr_store, group=self.config.group, decode_coords="all")

    def run(self) -> list[Path]:
        """Write one clipped raster per dataset variable and return the output paths.

        Outputs are ``<out_dir>/<variable>_<name>.tif``; existing files are replaced.
        """

        self.config.out_dir.mkdir(parents=True, exist_ok=True)

        dataset = self._open_dataset()
        print(dataset)

        outputs: list[Path] = []
        for var in dataset.data_vars:
            data_array = dataset[var]
            subset = data_array.rio.clip_box(
                minx=self.config.bbox.min_lon,
                miny=self.config.bbox.min_lat,
                maxx=self.config.bbox.max_lon,
                maxy=self.config.bbox.max_lat,
            )

            out_path = self.config.out_dir / f"{var}_{self.config.name}.tif"
            subset.rio.to_raster(out_path)
            outputs.append(out_path)
            print(f"Saved {var} -> {out_path}")

        return outputs


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line interface for ad hoc extraction runs."""

    parser = argparse.ArgumentParser(
        description="Download and clip WSF layers for a bounding box.",
    )
    parser.add_argument("--name", required=True, help="Name suffix for output rasters.")
    parser.add_argument("--min-lon", required=True, type=float, help="Minimum longitude.")
    parser.add_argument("--min-lat", required=True, type=float, help="Minimum latitude.")
    parser.add_argument("--max-lon", required=True, type=float, help="Maximum longitude.")
    parser.add_argument("--max-lat", required=True, type=float, help="Maximum latitude.")
    parser.add_argument(
        "--out-dir",
        default=str(DEFAULT_OUT_DIR),
        help="Output directory for GeoTIFF rasters.",
    )
    parser.add_argument("--bucket", default=DEFAULT_BUCKET, help="S3 bucket name.")
    parser.add_argument(
        "--prefix",
        default=None,
        help=f"S3 prefix of the Zarr store (default: newest World_WSF_<YYMM>.zarr under {DEFAULT_DATASET_ROOT}).",
    )
    parser.add_argument("--group", default=DEFAULT_GROUP, help="Zarr group to open.")
    return parser


def config_from_args(args: argparse.Namespace) -> WsfDatasetExtractorConfig:
    """Convert parsed CLI arguments into an extractor configuration."""

    return WsfDatasetExtractorConfig(
        name=args.name,
        bbox=BoundingBox(
            min_lon=args.min_lon,
            min_lat=args.min_lat,
            max_lon=args.max_lon,
            max_lat=args.max_lat,
        ),
        out_dir=Path(args.out_dir),
        bucket=args.bucket,
        prefix=args.prefix,
        group=args.group,
    )


def main() -> None:
    """Parse CLI arguments and execute the configured extraction."""

    parser = build_parser()
    args = parser.parse_args()
    config = config_from_args(args)
    extractor = WsfDatasetExtractor(config)
    extractor.run()


if __name__ == "__main__":
    main()