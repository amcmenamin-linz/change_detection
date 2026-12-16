# LINZ Features

Compare the **NZ roads pilot** (address road centrelines) with **Topo50 road
lines**, in one command, **road-line-compare** (**road_line_compare.py**). It runs
two checks:

| Check | Finds | Outputs |
|---|---|---|
| **Names** | Road lines whose **name** does not match their address road's **full_road_name** | **road_line_names_mismatch.csv** and **.parquet** |
| **Missing road lines** | Address roads with **no road line nearby**, grouped into review areas | **no_roadline.parquet** and **no_roadline_review_area.parquet** |

## Getting Started

Requirements:

- **Python 3.12** or newer
- [uv](https://docs.astral.sh/uv/) for Python and dependency management

It only needs the **core dependencies** from the repository root
**pyproject.toml** (no extras):

```bash
uv sync
```

Paths are **options**, with the usual locations as defaults; **--help** lists them:

```bash
uv run road-line-compare
uv run road-line-compare --all
uv run road-line-compare --road-line-path C:\Data\temp\release67\road_line.parquet
```

## Inputs

| Input | Notes |
|---|---|
| **nz-roads-pilot.gpkg**, layer **nz_roads_pilot** | Address roads. The GeoPackage **FID** is used as **road_id**; the name is **full_road_name**. |
| **topographic-data.gpkg**, layer **road_line**, or a **road_line.parquet** file | Road lines. Uses **t50_fid**, **name** (null = no name) and **metadata**. |

Each road line's **source_id** comes from its **metadata** JSON: the
**source_key_value** of the entry whose **source_key_name** is **road_id**, for
example:

```json
[{"source":"linz_aims","source_table":"roads","source_key_name":"road_id","source_key_value":1839203,"source_column":"name","table_column":"name"}]
```

## Options

| Option | Default | Description |
|---|---|---|
| **--roads-gpkg** | C:\Data\Topo50\kart-source\nz_addresses\nz-roads-pilot\nz-roads-pilot.gpkg | Address roads GeoPackage. |
| **--roads-layer** | nz_roads_pilot | Address roads layer. |
| **--road-line-path** | C:\Data\toposource\topographic-data\topographic-data.gpkg | Topo50 GeoPackage, or a **.parquet** file. |
| **--road-line-layer** | road_line | Road line layer (**GeoPackage input only**). |
| **--output-folder** | C:\Temp\export\road_line_compare | Output folder (created if missing). |
| **--all** | off | Name check: export **every** road line instead of only mismatches. |
| **--buffer-metres** | 15 | Buffer around each address road's halfway point. |
| **--cluster-distance-metres** | 100 | Distance linking roads into one cluster. |

## Name Check

Road lines are **joined** to the address roads on **source_id = road_id**, so each
road line's **name** sits beside the address road's **full_road_name**, in **upper
case** with macrons kept. **Null means no name**; blank names are treated as null.

**name_matches** compares the two **ignoring case**. A road line with **no name**
joined to a named address road **does not match**. Road lines that were **not
joined** (no **source_id**, or no address road with that id) have no
**name_matches**.

By **default only mismatches are exported**: joined road lines whose
**name_matches** is **False**. Use **--all** to export every road line.

Columns: **t50_fid**, **source_id**, **name**, **road_id**, **full_road_name** and
**name_matches**.

| File | Mode | Contents |
|---|---|---|
| **road_line_names_mismatch.csv** | default | Joined road lines whose name **does not match**. |
| **road_line_names_mismatch.parquet** | default | The same rows, with the **address road geometry** (in its own CRS). |
| **road_line_names_export.csv** | **--all** | **Every** road line. **road_id** is null when the road line was not joined. |
| **road_line_names_export.parquet** | **--all** | **Only joined road lines**, with the **address road geometry**. |

## Missing Road Line Check

Runs in **NZTM2000 (EPSG:2193)** so distances are in metres.

1. **Buffer.** A **15 m buffer** (**--buffer-metres**) is drawn around each
   address road's **halfway point**.
2. **Test.** Buffers touching **no road line** are kept. A long road whose
   midpoint is away from the road line is reported even if the rest is covered.
3. **Clusters.** Kept roads whose centres are within **100 m**
   (**--cluster-distance-metres**) of each other are chained into clusters
   (**single-linkage**: a long chain of roads can form one cluster).
4. **Review areas.** One **bounding box** per cluster.

| File | Contents |
|---|---|
| **no_roadline.parquet** | Address roads with no nearby road line, with **road_id**, **full_road_name**, **cluster_id** and **cluster_size**. Geometry is the **buffer**, not the road. |
| **no_roadline_review_area.parquet** | One box per cluster, with **cluster_count**. |

## About File

Each run also writes **about_data.txt** to the output folder, a short plain-text
description of the files and columns, **only if it is not already there**. Delete
it to get a fresh copy; **edits to it are kept**.

## From Python

```python
from src.linz_features.road_line_compare import RoadLineCompareConfig, RoadLineComparer

result = RoadLineComparer(RoadLineCompareConfig(name_mismatches_only=False)).run()
print(result.name_mismatches, result.address_roads_without_road_lines)
```
