# change_detection

Example code sets to identify **areas of change** in geospatial data: Topo50
road names, **GeoParquet release changelogs**, and new settlement from the
**World Settlement Footprint (WSF) Tracker**.

## Layout

| Package | What it does | Details |
|---|---|---|
| **src/linz_features** | Compares the **NZ roads pilot** with **Topo50 road lines**, and flags **multipart and very small** Topo50 features. | [README](src/linz_features/README.md) |
| **src/parquet_compare_data** | **Added / removed / updated** changelogs between GeoParquet (or PostgreSQL) releases, geometry checks, and GeoParquet exports. | [README](src/parquet_compare_data/README.md) |
| **src/world_settlement_footprint** | Downloads **WSF** data, extracts the newest built-up change and **clusters** it. | [README](src/world_settlement_footprint/README.md) |

## Getting Started

Requirements:

- **Python 3.12** or newer
- [uv](https://docs.astral.sh/uv/) for Python and dependency management

Install the **core dependencies** plus the **extras** you need, or everything:

```bash
uv sync --all-extras
uv sync --extra parquet
```

| Extra | Adds | Needed by |
|---|---|---|
| (core) | geopandas, pandas, pyarrow, pyogrio, pyproj, shapely, numpy | everything |
| **parquet** | duckdb | **generate-datachange** |
| **postgres** | psycopg, sqlalchemy | **generate-datachange-postgres**, **export-postgres-geoparquet** |
| **wsf** | rasterio, rioxarray, xarray, zarr, obstore, scikit-learn | all **wsf-*** commands |

## Commands

Each command is defined in **[project.scripts]** in **pyproject.toml**. Run any of
them from anywhere in the repository with **uv run**, and add **--help** for its
options:

```bash
uv run generate-datachange --help
```

| Command | Extra | Purpose |
|---|---|---|
| **road-line-compare** | core | Road lines whose **name** does not match their address road's **full_road_name** (**--all** for every road line, **--reason** for why), and address roads with no road line, grouped into review areas. |
| **check-multipart-size** | core | Line and polygon features that are **multipart**, **smaller than 1 m / 1 m²**, or **empty**, to CSV (and GeoJSON with **--export-geojson**). |
| **generate-datachange** | parquet | Changelog of added, removed and updated features between two GeoParquet releases. |
| **compare-geometry** | core | Current features with no previous feature nearby. |
| **generate-datachange-postgres** | postgres | Changelog between two PostgreSQL schemas. **Settings are in the script.** |
| **export-gpkg-geoparquet** | core | GeoPackage layers to GeoParquet. |
| **export-postgres-geoparquet** | postgres | PostgreSQL tables to GeoParquet. **Settings are in the script.** |
| **wsf-extract** / **wsf-extract-example** | wsf | Download a WSF area as GeoTIFF. |
| **wsf-latest-changes** / **wsf-latest-changes-example** | wsf | Newest-period change polygons and points. |
| **wsf-cluster** / **wsf-cluster-example** | wsf | Change extraction plus DBSCAN clusters. |

The **-example** commands run saved settings (**--list-examples**, **--example
queenstown**, **--dry-run**).

**The two PostgreSQL commands** (marked "Settings are in the script") run straight away
with the values written in their file, so edit those first. Their **--help** is
safe and only describes them.

## Docker

The [Dockerfile](Dockerfile) builds **one image with every command**. See **[README_DOCKER.md](README_DOCKER.md)** for full build and run instructions with **Docker** (Linux) and **wslc** (Windows). Build it from
the repository root with Docker (or **wslc build**, which takes the same options):

```bash
docker build -t changedetection .
```

By default it installs **all extras**. For a smaller image, choose them with
**EXTRAS**:

```bash
docker build -t changedetection-parquet --build-arg EXTRAS="--extra parquet" .
```

Run a command by name; its options follow. With no command, the image shows
**generate-datachange --help**.

```bash
docker run --rm changedetection compare-geometry --help
docker run --rm -v /tmp/wsf:/wsf changedetection wsf-extract --name queenstown \
	--min-lon 168.5 --min-lat -45.05 --max-lon 169.5 --max-lat -44.5 --out-dir /wsf
```

**Mount folders** for inputs and outputs (**-v host_folder:/container_folder**) and
use the **container paths** in the options. The **PostgreSQL** commands, whose
settings are **in the script**, are meant to run **locally**, not in Docker.

## Windows Executables

The core commands can also be built into **Windows executables** with
PyInstaller, to run without Python or uv. See **[PYINSTALLER.md](PYINSTALLER.md)**.

## Troubleshooting

**rasterio reports "The EPSG code is unknown"**: another program (for example
**PostgreSQL / PostGIS**) has set **PROJ_LIB** and **GDAL_DATA** for the whole
machine. Clear them in the terminal first (PowerShell:
**$env:PROJ_LIB = $null; $env:GDAL_DATA = $null**).
