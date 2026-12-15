# LINZ Features

Scripts that compare the **NZ roads pilot** (address road centrelines) with
**Topo50 road lines**, to find naming differences and missing roads.

| Script | Command | Purpose |
|---|---|---|
| **road_line_compare.py** | **road-line-compare** | Finds **name mismatches** between linked roads and **address roads with no road line**, grouped into review areas. |
| **road_line_names.py** | **road-line-names** | Fills Topo50 road line **names** from the address roads, for a list of road lines in a CSV. |

## Getting Started

Requirements:

- **Python 3.12** or newer
- [uv](https://docs.astral.sh/uv/) for Python and dependency management

These scripts only need the **core dependencies** from the repository root
**pyproject.toml** (no extras):

```bash
uv sync
```

Both scripts read and write **fixed paths** set as constants at the top of each
file. **Edit those paths before running.** There are no other command-line options
(**--help** only describes the script).

```bash
uv run road-line-compare
uv run road-line-names
```

## Inputs

| Input | Used by | Notes |
|---|---|---|
| **nz-roads-pilot.gpkg**, layer **nz_roads_pilot** | both | Address roads. The GeoPackage **FID** is used as **road_id**. |
| **road_line.parquet** in the Topo50 release folder | **road_line_compare.py** | Needs **id**, **t50_fid**, **name**, **metadata** and **geometry**. |
| **road_line_names.csv** | **road_line_names.py** | Columns must be exactly **t50_fid,rns_sufi,name**; **rns_sufi** is the address **road_id**. |

## road_line_compare.py

All geometry is reprojected to **NZTM2000 (EPSG:2193)** so distances are in metres.

1. **Link roads.** Each road line's **road_id** is read from its **metadata** JSON
   (the entry with **source_key_name** of **road_id**).
2. **Name mismatches.** For linked roads, **full_road_name** and the road line
   **name** are compared **case-insensitively** (spaces and punctuation still count).
3. **Missing road lines.** A **15 m buffer** around each address road's
   **halfway point** is tested against all road lines; buffers touching none are kept.
4. **Clusters.** Kept roads whose centres are within **100 m** of each other are
   chained into clusters (**single-linkage**: a long chain of roads can form one cluster).
5. **Review areas.** One **bounding box** per cluster.

Settings: **ADDRESS_ROAD_BUFFER_METRES** (15) and **ROAD_CLUSTER_DISTANCE_METRES** (100).

Outputs, written to **export_folder** (created if missing):

| File | Contents |
|---|---|
| **names_mismatch.parquet** | Address road plus road line **id**, **t50_fid** and **name**, where names differ. |
| **no_roadline.parquet** | Address roads with no nearby road line, with **cluster_id** and **cluster_size**. Geometry is the **15 m buffer**, not the road. |
| **no_roadline_review_area.parquet** | One box per cluster, with **cluster_count**. |

## road_line_names.py

For each CSV row, the address road with FID **rns_sufi** is looked up and its name
written into **name** in **upper case**. The name is **road_name_body**, unless
that is only digits, when **full_road_name** is used instead.

Outputs, written to **base_folder** (which must already exist):

| File | Contents |
|---|---|
| **road_line_names_export.csv** | **Every** input row. **name** is **no road name** when the road is not found or has no name. |
| **road_line_names_export.parquet** | **Only rows whose road was found**, with the address road geometry. |

A blank or non-numeric **rns_sufi** stops the script with an error.
