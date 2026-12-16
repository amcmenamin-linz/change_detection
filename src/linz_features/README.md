# LINZ Features

Scripts that compare the **NZ roads pilot** (address road centrelines) with
**Topo50 road lines**, to find naming differences and missing roads.

| Script | Command | Purpose |
|---|---|---|
| **road_line_compare.py** | **road-line-compare** | Finds **name mismatches** between linked roads and **address roads with no road line**, grouped into review areas. |
| **road_line_names.py** | **road-line-names** | Finds road lines whose **name** does not match their address road's **full_road_name**. |

## Getting Started

Requirements:

- **Python 3.12** or newer
- [uv](https://docs.astral.sh/uv/) for Python and dependency management

These scripts only need the **core dependencies** from the repository root
**pyproject.toml** (no extras):

```bash
uv sync
```

Both commands take their paths as **options**, with the usual locations as
defaults, and **--help** lists them:

```bash
uv run road-line-compare
uv run road-line-compare --road-line-path C:\Data\temp\release67\road_line.parquet
uv run road-line-names
uv run road-line-names --all --output-folder C:\Temp\export\change_detection
```

## Inputs

| Input | Used by | Notes |
|---|---|---|
| **nz-roads-pilot.gpkg**, layer **nz_roads_pilot** | both | Address roads. The GeoPackage **FID** is used as **road_id**. |
| **topographic-data.gpkg**, layer **road_line**, or a **road_line.parquet** file | **road_line_compare.py** | Needs **id**, **t50_fid**, **name**, **metadata** and **geometry**. |
| **topographic-data.gpkg**, layer **road_line** | **road_line_names.py** | Uses **t50_fid**, **name** (null = no name yet) and **metadata**. |

## road_line_compare.py

All geometry is reprojected to **NZTM2000 (EPSG:2193)** so distances are in metres.

1. **Link roads.** Each road line's **road_id** is read from its **metadata** JSON
   (the entry with **source_key_name** of **road_id**).
2. **Name mismatches.** For linked roads, **full_road_name** and the road line
   **name** are compared **case-insensitively** (spaces and punctuation still count).
3. **Missing road lines.** A **15 m buffer** (**--buffer-metres**) around each address road's
   **halfway point** is tested against all road lines; buffers touching none are kept.
4. **Clusters.** Kept roads whose centres are within **100 m**
   (**--cluster-distance-metres**) of each other are
   chained into clusters (**single-linkage**: a long chain of roads can form one cluster).
5. **Review areas.** One **bounding box** per cluster.

| Option | Default | Description |
|---|---|---|
| **--roads-gpkg** | C:\Data\Topo50\kart-source\nz_addresses\nz-roads-pilot\nz-roads-pilot.gpkg | Address roads GeoPackage. |
| **--roads-layer** | nz_roads_pilot | Address roads layer. |
| **--road-line-path** | C:\Data\toposource\topographic-data\topographic-data.gpkg | Topo50 GeoPackage, or a **.parquet** file. |
| **--road-line-layer** | road_line | Road line layer (**GeoPackage input only**). |
| **--output-folder** | C:\Temp\export\road_line_compare | Output folder (created if missing). |
| **--buffer-metres** | 15 | Buffer around each address road's halfway point. |
| **--cluster-distance-metres** | 100 | Distance linking roads into one cluster. |

Outputs, written to **--output-folder**:

| File | Contents |
|---|---|
| **names_mismatch.parquet** | Address road plus road line **id**, **t50_fid** and **name**, where names differ. |
| **no_roadline.parquet** | Address roads with no nearby road line, with **cluster_id** and **cluster_size**. Geometry is the **buffer**, not the road. |
| **no_roadline_review_area.parquet** | One box per cluster, with **cluster_count**. |

From Python:

```python
from src.linz_features.road_line_compare import RoadLineCompareConfig, RoadLineComparer

result = RoadLineComparer(RoadLineCompareConfig(buffer_metres=20)).run()
print(result.name_mismatches, result.address_roads_without_road_lines)
```

## road_line_names.py

Reads every road line from the **road_line** layer of
**C:\Data\toposource\topographic-data\topographic-data.gpkg**. Its **source_id** is
taken from the **metadata** JSON: the **source_key_value** of the entry whose
**source_key_name** is **road_id**, for example:

```json
[{"source":"linz_aims","source_table":"roads","source_key_name":"road_id","source_key_value":1839203,"source_column":"name","table_column":"name"}]
```

Road lines are **joined** to the address roads on **source_id = road_id** (the
address road **FID**), so each road line's **name** sits beside the address
road's **full_road_name**, in **upper case** with macrons kept. **Null means no
name**; blank names are treated as null.

**name_matches** compares the two **ignoring case**. A road line with **no name**
joined to a named address road **does not match**. Road lines that were **not
joined** have no **name_matches**.

By **default only mismatches are exported**: joined road lines whose
**name_matches** is **False**. Use **--all** to export every road line.

| Option | Default | Description |
|---|---|---|
| **--road-line-gpkg** | C:\Data\toposource\topographic-data\topographic-data.gpkg | Topo50 GeoPackage. |
| **--road-line-layer** | road_line | Road line layer. |
| **--roads-gpkg** | C:\Data\Topo50\kart-source\nz_addresses\nz-roads-pilot\nz-roads-pilot.gpkg | Address roads GeoPackage. |
| **--roads-layer** | nz_roads_pilot | Address roads layer. |
| **--output-folder** | C:\Temp\export\change_detection | Output folder (created if missing). |
| **--all** | off | Export **every** road line instead of only mismatches. |

Outputs, all with **t50_fid**, **source_id**, **name**, **road_id**,
**full_road_name** and **name_matches**:

| File | Mode | Contents |
|---|---|---|
| **road_line_names_mismatch.csv** | default | Joined road lines whose name **does not match**. |
| **road_line_names_mismatch.parquet** | default | The same rows, with the **address road geometry**. |
| **road_line_names_export.csv** | **--all** | **Every** road line. **road_id** is null when there is no **source_id** or no address road with that id. |
| **road_line_names_export.parquet** | **--all** | **Only joined road lines**, with the **address road geometry**. |

From Python:

```python
from src.linz_features.road_line_names import RoadLineNameComparer, RoadLineNamesConfig

result = RoadLineNameComparer(RoadLineNamesConfig(mismatches_only=True)).run()
print(result.mismatches, result.output_csv)
```
