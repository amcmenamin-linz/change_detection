# Data Change

Compare two **GeoParquet releases** and write Parquet changelogs of **added**,
**removed** and **updated** features. A **geometry comparison** tool finds current
features with no matching feature in another release, and the **export_parquet**
folder converts GeoPackage or PostgreSQL data to GeoParquet.

| Script | Command | Purpose |
|---|---|---|
| **generate_datachange_cli.py** | **generate-datachange** | Command line for the release comparison (the **Docker** image's default command). |
| **generate_datachange.py** | | The comparison itself (**GeoParquetTableDiffComparer**), using DuckDB. |
| **compare_geometry.py** | **compare-geometry** | Finds current features whose location matches **no previous feature**. |
| **generate_datachange_postgres.py** | **generate-datachange-postgres** | The same comparison between two **PostgreSQL schemas**. |
| **export_parquet/** | **export-gpkg-geoparquet**, **export-postgres-geoparquet** | GeoPackage and PostgreSQL to GeoParquet exporters (see its [README](export_parquet/README.md)). |

## Getting Started

Requirements:

- **Python 3.12** or newer
- [uv](https://docs.astral.sh/uv/) for Python and dependency management
- **Docker**, or a compatible **wslc** command, for container builds

Dependencies come from the shared **pyproject.toml** and **uv.lock** at the
**repository root**. Install the **parquet** extra, and add **postgres** for the
PostgreSQL scripts:

```bash
uv sync --extra parquet
uv sync --extra parquet --extra postgres
```

The commands are defined in **[project.scripts]** of the root **pyproject.toml**.
Run them from **anywhere in the repository**:

```bash
uv run generate-datachange --help
uv run compare-geometry --help
```

Inputs can be **local folders**, **local Parquet files**, **S3 prefixes** or
**HTTPS Parquet URLs**.

## Check Adds, Deletes and Updates

**generate-datachange** compares every layer found in **both** releases
(except **collections**). Each release is a folder with one **&lt;layer&gt;.parquet**
per layer, or a single Parquet file.

Features are matched on **id**, or **topo_id** if there is no **id**:

| Change | Meaning |
|---|---|
| **added** | The id is only in the **current** release. |
| **removed** | The id is only in the **previous** release. |
| **updated** | The id is in both and at least one compared column differs. **change_reason** lists the changed columns. |

**Only listed columns are compared.** Updates are found only in columns named in
**all_ordered_columns** in **generate_datachange.py** (including **geometry**).
**created_at** and **updated_at** are never compared. Add any new attribute
column to that list, or changes to it are **not reported**.

### Options

| Option | Alias | Default | Description |
| --- | --- | --- | --- |
| **--current-release-name** | **--crn** | release64 | Name used for the output folder and file names. |
| **--previous-release-name** | **--prn** | release62 | Name written to the change log. |
| **--release-date** | **--rd** | 2025-09-25 | **YYYY-MM-DD**; adds **year**, **month** and **day** columns. |
| **--current-release-path** | **--crp** | C:/temp/release64 | Current release folder, S3 prefix or Parquet file / URL. |
| **--previous-release-path** | **--prp** | C:/temp/release62 | Previous release folder, S3 prefix or Parquet file / URL. |
| **--output-path** | **--op** | c:/temp/data-changes | Root folder for the outputs. |
| **--use-hive-partitioning** | **--uhp** | off | Partition output by **year/month/day/change_type**. |
| **--include-bbox** | **--ib** | off | Keep the source **bbox** column and its GeoParquet covering metadata. |
| **--export-per-layer** | **--epl** | on | One file per layer and change type; **--no-export-per-layer** (**--no-epl**) writes one file per change type. |

### Windows PowerShell

```powershell
uv run generate-datachange `
	--current-release-name release67 `
	--previous-release-name release66 `
	--release-date 2026-10-01 `
	--current-release-path "C:\Data\temp\topographic-data-dev-67" `
	--previous-release-path "C:\Data\temp\topographic-data-dev-66" `
	--output-path "C:\Temp\data-changes"
```

### Windows CMD

```cmd
uv run generate-datachange ^
	--current-release-name release67 ^
	--previous-release-name release66 ^
	--release-date 2026-10-01 ^
	--current-release-path "C:\Data\temp\topographic-data-dev-67" ^
	--previous-release-path "C:\Data\temp\topographic-data-dev-66" ^
	--output-path "C:\Temp\data-changes"
```

### Linux or WSL

```bash
uv run generate-datachange \
	--current-release-name release67 \
	--previous-release-name release66 \
	--release-date 2026-10-01 \
	--current-release-path /data/topographic-data-dev-67 \
	--previous-release-path /data/topographic-data-dev-66 \
	--output-path /tmp/data-changes
```

### Outputs

Everything is written to **&lt;output path&gt;/&lt;current release name&gt;/**:

| Output | When |
|---|---|
| **&lt;release&gt;_changelog.log** | Always: per-layer **CHANGES** / **NO CHANGES** with added, removed and updated counts. |
| **&lt;release&gt;_&lt;layer&gt;_&lt;change&gt;_changelog.parquet** | Default (per layer). Only written when there are changes. |
| **&lt;release&gt;_&lt;change&gt;_changelog.parquet** | With **--no-export-per-layer**. |
| **&lt;layer&gt;/year=…/month=…/day=…/change_type=…/** | With **--use-hive-partitioning** (per layer), or directly under the release folder with **--no-export-per-layer**. |

Each changelog row has **id**, **table_name**, **type** (from **type** or
**feature_type**), **geometry**, **change_reason**, **change_type**, **year**,
**month** and **day**. Geometry is from the **current** release, except for
**removed** rows, which use the **previous** release.

Outputs are **GeoParquet** with the source **CRS**. Their **geometry_types** are
left empty (unknown) and the source **bbox** is dropped, because a changelog can
mix layers and hold removed features.

### Remote inputs

**HTTPS** and **S3** paths load DuckDB's **httpfs** extension, which is downloaded
on first use. For S3, these environment variables are used when set:
**AWS_REGION** / **AWS_DEFAULT_REGION**, **AWS_ACCESS_KEY_ID**,
**AWS_SECRET_ACCESS_KEY**, **AWS_SESSION_TOKEN** and **AWS_ENDPOINT_URL**.

## Find Geometry Inserts

**compare-geometry** finds features in the current layer with **no previous
feature nearby**. It does not use ids. Both layers are projected to **NZTM2000
(EPSG:2193)**, and a buffer is drawn around one **comparison point** per current
feature:

| Geometry | Comparison point |
|---|---|
| **Point / MultiPoint** | The geometry itself. |
| **LineString / MultiLineString** | The **halfway point** along the line. |
| **Polygon / MultiPolygon** | The **centroid**, which can fall outside an irregular polygon. |

Features whose buffer touches **no previous feature** are written to
**&lt;output path&gt;/&lt;current release name&gt;/&lt;layer&gt;_unmatched_geometry.parquet**,
with **master_id** and the **buffer** as geometry. Give a path ending in
**.parquet** to choose the file name.

```powershell
uv run compare-geometry `
	--current-release-name release67 `
	--previous-release-name release66 `
	--current-release-path "C:\Data\temp\topographic-data-dev-67" `
	--previous-release-path "C:\Data\temp\topographic-data-dev-66" `
	--output-path "C:\Temp\data-changes"
```

| Option | Default | Description |
|---|---|---|
| **--layer** | road_line | Layer file name without **.parquet**. |
| **--id-column** | id | Identifier column, written as **master_id**. |
| **--source-crs** | EPSG:4167 | Expected CRS of both layers; a **different CRS stops the run**. |
| **--buffer-metres** | 1 | Matching tolerance in metres. |

The geometry column must be named **geometry**. **Other geometry types** (for
example GeometryCollection) **stop the run**.

## Find Geometry Deletes

The geometry tool only reports unmatched features from its **current** input, so
**swap the releases** to find features in the old release with no match in the
new one:

```powershell
uv run compare-geometry `
	--current-release-name release66 `
	--previous-release-name release67 `
	--current-release-path "C:\Data\temp\topographic-data-dev-66" `
	--previous-release-path "C:\Data\temp\topographic-data-dev-67" `
	--output-path "C:\Temp\data-changes\reverse"
```

This is a **geometry-based** check, separate from the **id-based removed**
records of the main changelog.

## Docker

The **repository root** [Dockerfile](../../Dockerfile) builds one image with every
command; see the [root README](../../README.md#docker). **generate-datachange** is
its default command. For local folders, mount the release parent folder at
**/data** and the output folder at **/output**:

```bash
docker run --rm \
	-v /data/releases:/data:ro \
	-v /tmp/data-changes:/output \
	changedetection generate-datachange \
	--current-release-name release67 \
	--previous-release-name release66 \
	--release-date 2026-10-01 \
	--current-release-path /data/topographic-data-dev-67 \
	--previous-release-path /data/topographic-data-dev-66 \
	--output-path /output
```

HTTPS and S3 inputs can be passed directly. For S3, pass the AWS environment
variables, for example **-e AWS_REGION=ap-southeast-2**.

## Other Scripts

**run_generate_datachange_example.bat** is a complete Windows example comparing
two **HTTPS** building files with **uv run generate-datachange**.

```cmd
run_generate_datachange_example.bat
```

**generate-datachange-postgres** (**generate_datachange_postgres.py**) runs the same comparison between two
**PostgreSQL schemas**, matching on **topo_id**. Set **DB_PARAMS** and the schema
names in **main**, install the **postgres** extra, then run:

```bash
uv run generate-datachange-postgres
```

Its output is **plain Parquet**: geometry is stored as returned by PostgreSQL,
**without GeoParquet metadata**.

**config/main.yaml** and **config/local-run.yaml** hold release and layer
settings, but **no script reads them yet**.
