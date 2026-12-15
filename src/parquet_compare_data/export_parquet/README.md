# GeoParquet Export Scripts

Export spatial data from **GeoPackage** files or **PostgreSQL** tables to
**GeoParquet**, one file per layer or table.

| Script | Command | Purpose |
|---|---|---|
| **run_export_gkpg.py** | **export-gpkg-geoparquet** | Command line: export one GeoPackage, or every GeoPackage in a folder tree. |
| **export_from_gpkg_geoparquet.py** | | The reusable **GeoPackageGeoParquetExporter** class. |
| **export_to_geoparquet_geopandas.py** | **export-postgres-geoparquet** | Export PostgreSQL schemas; settings are in the script. |

## Prerequisites

Dependencies come from the **repository root** **pyproject.toml**. The GeoPackage
export needs only the **core dependencies**; the PostgreSQL export also needs the
**postgres** extra and a reachable database:

```powershell
uv sync
uv sync --extra postgres
```

Run the commands below from **anywhere in the repository**.

## GeoPackage Export

Each layer is written to **&lt;layer&gt;.parquet** with:

- **Zstandard** compression
- A GeoParquet **covering bbox** column
- **50,000 rows** per row group
- Geometry and **CRS** metadata from GeoPandas

**Existing files with the same name are replaced.**

### Export One GeoPackage

```powershell
uv run export-gpkg-geoparquet `
  C:\Data\toposource\topographic-data\topographic-data.gpkg `
  C:\Data\temp\topo-parquet\topographic-data
```

The output folder holds one Parquet file per layer:

```text
C:\Data\temp\topo-parquet\topographic-data\
  landuse.parquet
  road_cl.parquet
  structure_point.parquet
```

### Export Selected Layers

```powershell
uv run export-gpkg-geoparquet `
  C:\Data\toposource\topographic-data\topographic-data.gpkg `
  C:\Data\temp\topo-parquet\topographic-data `
  --layers landuse road_cl
```

**Layer names must exist in every GeoPackage processed**, or the run stops.

### Export a Folder Tree

```powershell
uv run export-gpkg-geoparquet `
  C:\Data\toposource `
  C:\Data\temp\topo-parquet
```

Every **.gpkg** below the input folder is found. Each one gets its **own output
folder**, keeping its relative path and dropping the **.gpkg** suffix:

```text
Input:  C:\Data\toposource\release\topographic-data.gpkg
Output: C:\Data\temp\topo-parquet\release\topographic-data\<layer>.parquet
```

### Command Line Reference

```text
export-gpkg-geoparquet INPUT_PATH OUTPUT_PATH [--layers LAYER [LAYER ...]]
```

| Argument | Description |
|---|---|
| **INPUT_PATH** | One **.gpkg** file, or a folder searched recursively. |
| **OUTPUT_PATH** | Folder to write GeoParquet files into (created if missing). |
| **--layers** | Optional layer names; **all layers** by default. |

## Python API

Use the exporter class from other code in the project:

```python
from src.parquet_compare_data.export_parquet.export_from_gpkg_geoparquet import (
    GeoPackageGeoParquetExporter,
)

exporter = GeoPackageGeoParquetExporter(
    gpkg_path=r"C:\Data\toposource\topographic-data.gpkg",
    output_path=r"C:\Data\temp\topo-parquet\topographic-data",
    layers=["landuse", "road_cl"],
    row_group_size=50_000,
)
exported_paths = exporter.export()
```

**export()** returns the paths of the files it wrote.

## PostgreSQL Export

**export-postgres-geoparquet** has **no command-line options**. Before running,
edit the settings in **main()** of **export_to_geoparquet_geopandas.py**:

- **export_topo_data** and **export_carto_data**: which schemas to export
- **DB_PARAMS** and **db_connection_url**: the connection
- **schema**, **release_date** and **export_folder**
- Geometry assumptions: topo tables use column **geom** and **EPSG:4167**;
  carto tables use column **geometry**

Output goes to **&lt;export_folder&gt;/&lt;release_date&gt;/&lt;table&gt;.parquet**,
with **Zstandard level 19** compression. **topo_id** is exported as text.

```powershell
uv run export-postgres-geoparquet
```

**The script currently contains a database password.** Read credentials from
environment variables before sharing or automating it.

## Notes

- Layers are **not merged**; each becomes its own file.
- A **missing input path** raises an error.
- A folder with **no GeoPackages** prints a message and exits.
- An **export error stops the run**; files from earlier layers stay in the output folder.
