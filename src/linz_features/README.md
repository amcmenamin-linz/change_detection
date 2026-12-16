# LINZ Features

Checks on Topo50 data, one command each:

| Command | Script | What it does |
|---|---|---|
| **road-line-compare** | **road_line_compare.py** | Compares the **NZ roads pilot** (address road centrelines) with **Topo50 road lines**. See below. |
| **check-multipart-size** | **check_multipart_size.py** | Flags **multipart**, **very small** and **empty** line and polygon features. See [Multipart And Size Check](#multipart-and-size-check). |

**road-line-compare** runs two checks:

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
uv run road-line-compare --reason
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
| **--reason** | off | Name check: add a **mismatch_reason** column saying **why** each name differs. |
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

Columns: **t50_fid**, **source_id**, **name**, **road_id**, **full_road_name**,
**name_matches**, and **mismatch_reason** with **--reason**.

| File | Mode | Contents |
|---|---|---|
| **road_line_names_mismatch.csv** | default | Joined road lines whose name **does not match**. |
| **road_line_names_mismatch.parquet** | default | The same rows, with the **road line geometry** (in the road line CRS). |
| **road_line_names_export.csv** | **--all** | **Every** road line. **road_id** is null when the road line was not joined. |
| **road_line_names_export.parquet** | **--all** | The same rows, with the **road line geometry**. |

### Mismatch Reasons

With **--reason**, **mismatch_reason** is filled for rows where **name_matches** is
**False** (and empty elsewhere). When the names become **equal** once some kinds
of difference are allowed for, it lists **each kind that is needed**, separated
by **;**:

| Reason | Example (road line / address road) |
|---|---|
| **no_road_line_name** | *(no name)* / REID ROAD |
| **no_address_name** | KAHU ROAD / *(no name)* |
| **invalid_character** | A control character in a name, e.g. KĀ**U+0080**REAREA WAY / KĀREAREA WAY |
| **macron** | POKAIROA ROAD / PŌKAIROA ROAD |
| **spacing** | STATE HIGHWAY&nbsp;&nbsp;3 / STATE HIGHWAY 3 |
| **punctuation** | BROOKSIDE & IRWELL ROAD / BROOKSIDE AND IRWELL ROAD; T.Y. DUNCAN ROAD / T Y DUNCAN ROAD |
| **abbreviation** | MT CURL ROAD / MOUNT CURL ROAD (RD, ST, AVE, DR, PL, CRES, TCE, MT, ...) |

For example, Taupo Rd / TAUPŌ ROAD gives **macron;abbreviation**. A kind is only
listed when the names still differ without it, so a macron on **both** names is
not reported.

When the names **still differ**, it is one of:

| Reason | Example (road line / address road) |
|---|---|
| **word_order** | RUATOKI VALLEY ROAD / RŪĀTOKI ROAD VALLEY |
| **partial_name** | One name contains the other: HEUHEU STREET / TE HEUHEU STREET |
| **spelling** | At least 80% similar: KEPA ROAD / KEEPA ROAD |
| **different_name** | MAIN ROAD / STATE HIGHWAY 7 |

The run prints a count for each reason.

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

result = RoadLineComparer(RoadLineCompareConfig(add_mismatch_reason=True)).run()
print(result.name_mismatches, result.address_roads_without_road_lines)
```

## Multipart And Size Check

**check-multipart-size** reads line and polygon layers from a GeoPackage
(**topographic-data.gpkg** by default), transforms them to **NZTM2000 (EPSG:2193)**
so sizes are in metres, and flags each feature whose geometry is:

| Flag | Meaning |
|---|---|
| **multipart** | A MultiLineString or MultiPolygon with **more than one part**. |
| **line_length_lt_1m** | A line **shorter than 1 m**. |
| **polygon_area_lt_1m2** | A polygon **smaller than 1 m²**. |
| **empty** | A line or polygon with **no coordinates**. |

A feature can have several flags, separated by **;**. Points, geometry collections,
curves and null geometries are not checked. **--small-threshold** changes the 1 m /
1 m² limit; the flag names stay the same.

```bash
uv run check-multipart-size
uv run check-multipart-size --layers vegetation land_cover railway_line
uv run check-multipart-size --export-geojson --small-threshold 5
```

With no **--layers**, **every line and polygon layer** is checked (2D or 3D).

| Option | Default | Description |
|---|---|---|
| **--gpkg** | C:\Data\toposource\topographic-data\topographic-data.gpkg | Input GeoPackage. |
| **--layers** | every line and polygon layer | Layers to check. |
| **--output-csv** | C:\Temp\export\size\count_features.csv | CSV of flagged features (folder created if missing). |
| **--export-geojson** | off | Also write each flagged feature to its own GeoJSON file. |
| **--geojson-folder** | C:\Temp\export\size\feature_geojson | Folder for the GeoJSON files. |
| **--small-threshold** | 1 | Metres for lines, square metres for polygons. |

### Outputs

**The CSV** has one row per flagged feature, from every layer:

| Column | Contents |
|---|---|
| **layer** | Layer name. |
| **id**, **t50_fid**, **type**, **subtype**, **created_at** | Feature attributes; empty when the layer has no such field. A **t50_fid** that is not a whole number is left empty. |
| **geometry_check** | The flags, e.g. **multipart** or **multipart;polygon_area_lt_1m2**. |
| **part_count** | Number of parts (0 for empty geometries). |
| **length_m** | Length in metres (lines only). |
| **area_m2** | Area in square metres (polygons only). |

**The GeoJSON files** (with **--export-geojson**) hold one feature each, with **all
its attributes**, named **<layer>\_<t50_fid>\_<id>.geojson**. A missing
**t50_fid** is written as **no-t50fid**, and a missing **id** as **row<n>**. The
coordinates are in **EPSG:2193**, not WGS84.

### From Python

```python
from src.linz_features.check_multipart_size import MultipartSizeChecker, MultipartSizeConfig

result = MultipartSizeChecker(MultipartSizeConfig(layers=("vegetation",), export_geojson=True)).run()
print(result.flagged, result.multipart, result.small)
```
