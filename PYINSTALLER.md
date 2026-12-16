# PyInstaller Builds

The command-line tools can be built into **Windows executables** with
PyInstaller, so they run on a machine **without Python or uv**. Run the commands
below from the repository root, the folder containing `pyproject.toml`.

## Tools In The Build

The spec file **change-detection.spec** builds one executable per tool. They all
go into one folder and share its libraries, so each extra tool adds only about
13 MB.

| Executable | uv command | Purpose |
| --- | --- | --- |
| `road-line-compare.exe` | `uv run road-line-compare` | Road line names vs address roads, and address roads with no road line. See [linz_features](src/linz_features/README.md). |
| `check-multipart-size.exe` | `uv run check-multipart-size` | Multipart, very small and empty line and polygon features. See [linz_features](src/linz_features/README.md#multipart-and-size-check). |
| `compare-geometry.exe` | `uv run compare-geometry` | Current features with no previous feature nearby. |
| `export-gpkg-geoparquet.exe` | `uv run export-gpkg-geoparquet` | GeoPackage layers to GeoParquet. |
| `generate-datachange.exe` | `uv run generate-datachange` | Added / removed / updated changelog between two GeoParquet releases (needs the **parquet** extra to build). |

The core commands are built, plus **generate-datachange** (parquet extra). The
wsf and PostgreSQL commands are not. Each
executable takes **exactly the same options** as its uv command, so a command line
works with either once `uv run road-line-compare` is swapped for
`.\road-line-compare.exe`.

The default paths built into the scripts (for example
`C:\Data\toposource\topographic-data\topographic-data.gpkg`) work as they do
with uv, unlike in Docker.

## Build The Executables

Install the PyInstaller dependency group, then build from the spec file:

```powershell
uv sync --extra parquet --group binary
uv run pyinstaller --clean --noconfirm change-detection.spec
```

The **parquet** extra (duckdb) is needed for **generate-datachange**. If you use
other extras too, sync them in the same command so they are not removed:
`uv sync --all-extras --group binary`.

The build takes **about 5 minutes** and creates (about 420 MB):

```text
dist/change-detection/
  road-line-compare.exe
  check-multipart-size.exe
  compare-geometry.exe
  export-gpkg-geoparquet.exe
  generate-datachange.exe
  ... shared libraries (Python runtime, GDAL via pyogrio, PROJ, pyarrow, pandas, duckdb)
  pyogrio/gdal_data, pyproj/proj_dir/share/proj ...
```

`build/` (work files) and `dist/` (output) are ignored by git.

### Expected build warnings

These are harmless:

| Warning | Why it is harmless |
| --- | --- |
| `WARNING: Datas for pyproj not found` | The PROJ database is still copied to `pyproj/proj_dir/share/proj/proj.db`. |
| `Hidden import "jinja2" not found!` | Only pandas' HTML styling uses it. |
| `Hidden import "scipy.special._cdflib" not found!` | Not used by these tools. |

If uv warns that `VIRTUAL_ENV` does not match the project environment, another
project's environment is active in the shell. uv ignores it and uses this
project's `.venv`.

### How the spec works

- **TOOLS** at the top of the spec lists the command names. The entry point for
  each name is read from **[project.scripts]** in `pyproject.toml`, so the module
  paths are kept in one place.
- The entry-point modules are inside the `src` package and use relative
  imports, so PyInstaller cannot use them as scripts directly. The spec writes a
  two-line launcher for each tool to `build/launchers/` and builds from that.
- **pyogrio is collected in full** (`collect_all("pyogrio")`). Without this, the
  executables fail at startup with `No module named 'pyogrio._geometry'`, and
  GDAL's data files are missing.
- **EXCLUDES** leaves out packages none of the tools import (rasterio, xarray,
  scikit-learn, psycopg and others), to keep the build smaller.

## Check The Build

Run these from the repository root after every build. Each tool should print its
usage and exit code 0:

```powershell
$tools = "road-line-compare", "check-multipart-size", "compare-geometry", "export-gpkg-geoparquet", "generate-datachange"
foreach ($tool in $tools) {
  $out = & ".\dist\change-detection\$tool.exe" --help
  "$tool exit code: $LASTEXITCODE  $($out[0])"
}
```

Then run a real check, writing to a scratch folder. It reads the Topo50
GeoPackage and should take about 10 seconds. Compare the result with the uv
command:

```powershell
$test = "C:\Temp\change-detection-exe-test"

.\dist\change-detection\check-multipart-size.exe `
  --layers road_line `
  --output-csv $test\exe_road_line.csv

uv run check-multipart-size `
  --layers road_line `
  --output-csv $test\uv_road_line.csv

(Get-FileHash $test\exe_road_line.csv).Hash -eq (Get-FileHash $test\uv_road_line.csv).Hash
```

The last line should print `True`.

`export-gpkg-geoparquet` takes the input and output as **positional**
arguments:

```powershell
.\dist\change-detection\export-gpkg-geoparquet.exe `
  C:\Data\toposource\topographic-data\topographic-data.gpkg `
  $test\geoparquet `
  --layers road_line
```

## Run The Executables

From the build folder, or from a copy of it anywhere:

```powershell
.\dist\change-detection\check-multipart-size.exe --layers road_line railway_line
.\dist\change-detection\check-multipart-size.exe --layers road_line --export-geojson
.\dist\change-detection\road-line-compare.exe --reason --output-folder C:\Temp\export\road_line_compare
.\dist\change-detection\generate-datachange.exe `
  --current-release-name release67 --current-release-path C:\Data\temp\release67 `
  --previous-release-name release66 --previous-release-path C:\Data\temp\release66 `
  --output-path C:\Temp\export\data-changes
```

**generate-datachange** reads local folders offline. For `s3://` or `https://`
paths, DuckDB downloads its **httpfs** extension the first time, so it needs
network access; S3 credentials come from the usual `AWS_*` environment
variables.

Add `--help` to any tool to list its options.

## Add Another Tool

1. Make sure the command is in **[project.scripts]** in `pyproject.toml`.
2. Add its name to **TOOLS** in `change-detection.spec`.
3. If it needs an extra, sync that extra too (for example
   `uv sync --extra parquet --extra wsf --group binary`) and remove its packages
   from **EXCLUDES** in the spec.
4. Rebuild, run the checks above with the new tool, and add it to the table at
   the top of this file.

The **wsf-*** commands (rasterio, xarray, zarr) and the PostgreSQL commands
(settings in the script) have not been tried with PyInstaller.

## Release

1. Build and check the executables as above.
2. Copy the **whole `dist/change-detection` folder**, not just the `.exe`
   files; they need the libraries beside them.
3. Zip the folder and share it, or attach it to a GitHub release.

## Clean Build

Remove previous PyInstaller output before a clean rebuild:

```powershell
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
uv run pyinstaller --clean --noconfirm change-detection.spec
```
