# WSF Change Extraction and Clustering

Download the **World Settlement Footprint (WSF) Tracker** for an area, turn its
**most recent built-up change** into polygons and points, and group nearby
changes into **clusters** for review.

| Step | Command (script) | Named examples (script) |
|---|---|---|
| 1. **Download** a WSF tile as GeoTIFF | **wsf-extract** (extract_wsf_dataset.py) | **wsf-extract-example** (run_extract_wsf.py) |
| 2. **Extract** change polygons and points | **wsf-latest-changes** (extract_latest_changes.py) | **wsf-latest-changes-example** (run_extract_latest_changes.py) |
| 3. **Extract and cluster** (includes step 2) | **wsf-cluster** (cluster_latest_changes.py) | **wsf-cluster-example** (run_cluster_latest_changes.py) |

Each **-example** command holds ready-made settings for **queenstown** (and
**wellington**), with **--list-examples** and **--dry-run** options.

## Getting Started

Requirements:

- **Python 3.12** or newer
- [uv](https://docs.astral.sh/uv/) for Python and dependency management
- **Internet access** for step 1 (public data, no credentials needed)

Dependencies come from the **repository root** **pyproject.toml**. Install the
**wsf** extra, then run the commands from **anywhere in the repository**:

```powershell
uv sync --extra wsf
uv run wsf-cluster-example --list-examples
```

**If rasterio reports "The EPSG code is unknown" or "proj.db … comes from another
PROJ installation"**, another program (for example **PostgreSQL / PostGIS**) has
set **PROJ_LIB** and **GDAL_DATA** for the whole machine. Clear them in the
terminal before running:

```powershell
$env:PROJ_LIB = $null; $env:GDAL_DATA = $null
```

## The WSF Tracker Data

The data is a public **GeoZarr** store on Source Cooperative
([source.coop/mindearth/wsf](https://source.coop/mindearth/wsf)): **EPSG:4326**,
about **10 m** pixels, one variable, **wsf_tracker**.

Each pixel holds the **six-month period in which it first became built-up**:

| Value | Meaning |
|---|---|
| **0** | No data / no settlement |
| **1** | Already built-up by **2016-07-01** |
| **2 … N** | First built-up in the six months ending **2016-07-01 + (value − 1) × 6 months** |
| **20** | Six months to **2026-01-01** |
| **21** | Six months to **2026-07-01** (newest in release **2607**) |

**Only the latest release is kept**, and it is **renamed every six months**
(**World_WSF_&lt;YYMM&gt;.zarr**, for example **World_WSF_2607.zarr**). Each release
adds one new value, so **the newest value goes up by one every release**. Steps 2
and 3 therefore use the **highest value in the raster** by default.

## 1. Download: wsf-extract

Opens the **newest release** (found by listing the bucket), clips **group 0**
(full resolution) to a longitude / latitude box, and writes
**&lt;out-dir&gt;/wsf_tracker_&lt;name&gt;.tif**.

```powershell
uv run wsf-extract --name queenstown `
	--min-lon 168.500 --min-lat -45.050 --max-lon 169.500 --max-lat -44.500 `
	--out-dir C:\data\wsf
```

| Option | Default | Description |
|---|---|---|
| **--name** | required | Suffix for the output file name. |
| **--min-lon**, **--min-lat**, **--max-lon**, **--max-lat** | required | Bounding box in degrees (EPSG:4326). |
| **--out-dir** | C:\data\wsf | Output folder (created if missing). |
| **--bucket** | us-west-2.opendata.source.coop | S3 bucket. |
| **--prefix** | **newest release** | A specific Zarr store, for example **mindearth/wsf/World_WSF_2607.zarr**. |
| **--group** | 0 | Zarr group. **Groups 1 to 11 are median overviews** and do not keep the original values; **use 0 for analysis**. |

Named examples:

```powershell
uv run wsf-extract-example --list-examples
uv run wsf-extract-example --example queenstown --dry-run
uv run wsf-extract-example --example queenstown
```

The same class can be used from Python:

```python
from pathlib import Path

from src.world_settlement_footprint.extract_wsf_dataset import (
	BoundingBox,
	WsfDatasetExtractor,
	WsfDatasetExtractorConfig,
)

config = WsfDatasetExtractorConfig(
	name="queenstown",
	bbox=BoundingBox(min_lon=168.500, min_lat=-45.050, max_lon=169.500, max_lat=-44.500),
	out_dir=Path(r"C:\data\wsf"),
)
output_paths = WsfDatasetExtractor(config).run()
```

## 2. Extract Changes: wsf-latest-changes

Selects the pixels equal to **--latest-6months** (by default the **highest value
in the raster**, the newest period), joins touching pixels
(**edge-connected**; diagonal neighbours become separate polygons) into polygons,
and adds one **interior point** per polygon. Both layers stay in the **raster's
CRS (EPSG:4326)**.

```powershell
uv run wsf-latest-changes `
	--data-path C:\Data\wsf\layers --raster-layer wsf_tracker_queenstown.tif `
	--change-path C:\Data\wsf\layers\change `
	--change-db wsf_change.gpkg --layer-prefix queenstown
```

Add **--latest-6months 20** (for example) to extract an **earlier period** instead.
The value used is printed and **included in the layer names**.

| Option | Default | Description |
|---|---|---|
| **--data-path** | C:\Data\wsf\layers | Folder holding the raster. |
| **--raster-layer** | wsf_tracker_queenstown.tif | Raster file name. |
| **--latest-6months** | **highest value in the raster** | WSF value to extract (see the table above). |
| **--change-path** | C:\Data\wsf\layers\change | Output folder (created if missing). |
| **--change-db** | wsf_change.gpkg | Output GeoPackage. |
| **--layer-prefix** | queenstown | Start of each layer name. |

Named examples: **wsf-latest-changes-example** with **--list-examples**,
**--example queenstown** and **--dry-run**.

## 3. Cluster: wsf-cluster

Runs step 2, projects everything to **NZTM2000 (EPSG:2193)** so distances are in
metres, then groups the change points with **DBSCAN**:

- A point is in a cluster when it is part of a **dense group**: at least
  **--dbscan-min-samples** points within **--dbscan-eps-m** metres.
- Other points are **noise**: **cluster_id** is **-1** and **is_noise** is **True**.
- Each cluster gets a **convex hull** polygon around its points.

```powershell
uv run wsf-cluster `
	--data-path C:\Data\wsf\layers --raster-layer wsf_tracker_queenstown.tif `
	--change-path C:\Data\wsf\layers\change `
	--change-db wsf_change.gpkg --layer-prefix queenstown `
	--dbscan-eps-m 250 --dbscan-min-samples 6
```

It takes the **step 2 options** plus:

| Option | Default | Description |
|---|---|---|
| **--nztm2000-epsg** | 2193 | Projected CRS used for clustering and output. |
| **--dbscan-eps-m** | 250 | Neighbourhood distance in metres. |
| **--dbscan-min-samples** | 6 | Points needed to form a dense group. |

Named examples: **wsf-cluster-example** with **--list-examples**,
**--example queenstown** (or **wellington**) and **--dry-run**.

## GeoPackage Output

All layers go to **&lt;change-path&gt;/&lt;change-db&gt;**, named
**&lt;prefix&gt;_…_&lt;value&gt;id**, where **value** is the period actually extracted.
For the **queenstown** example with value **20**:

| Layer | Written by | Geometry | Fields |
|---|---|---|---|
| **queenstown_change_20id** | steps 2 and 3 | Polygon | **change_id**, **value** |
| **queenstown_change_points_20id** | steps 2 and 3 | Point inside each polygon | **change_id**, **value** |
| **queenstown_change_points_clustered_20id** | step 3 | Point | **change_id**, **value**, **cluster_id**, **is_noise**, **cluster_method**, **cluster_eps_m**, **cluster_min_samples** |
| **queenstown_change_clusters_20id** | step 3 | Convex hull | **cluster_id**, **point_count**, **cluster_method**, **cluster_eps_m**, **cluster_min_samples**, **cluster_area_m2** |

- **Rerunning replaces layers** with the same name; other layers are kept. After a
  new WSF release the value (and so the **layer names**) changes, so **earlier
  periods' layers stay** alongside the new ones.
- **Steps 2 and 3 write the same first two layers.** Whichever ran last decides
  their CRS: **EPSG:4326** from step 2, **NZTM2000** from step 3.
- **Noise points** stay in the clustered points layer but get **no cluster polygon**.
- A cluster whose points **all lie in a line** gets a **line**, not a polygon,
  with **cluster_area_m2** of **0**.

Example clustered point:

| change_id | value | cluster_id | is_noise | cluster_method | cluster_eps_m | cluster_min_samples |
|---|---|---|---|---|---|---|
| 141 | 20 | -1 | True | DBSCAN | 250 | 6 |

Change polygon **141** is from period **20**, and fewer than **6** change points
lie within **250 m** of it, so it is **noise** (not in any cluster).
