# Running change_detection in a container

The [Dockerfile](Dockerfile) builds **one Linux image with every command** in
this repository (the **[project.scripts]** in **pyproject.toml**). You can build and run it
with either:

- **Docker** on Linux (or Docker Desktop on Windows/macOS), or
- **wslc**, the Windows Subsystem for Linux container CLI, on Windows. It accepts
  the same build and run options as Docker for everything in this guide.

The two tools are interchangeable here: swap **docker** for **wslc** in any command.

## Requirements

| Platform | Needs |
|---|---|
| Linux | Docker Engine (**docker version** works). |
| Windows | WSL 2 with **wslc** (**wslc version** works; it is installed as **C:\Program Files\WSL\wslc.exe**). Docker is not needed. |

The image is built from **ghcr.io/astral-sh/uv:python3.12-bookworm-slim**, so the
first build needs internet access to pull it and the Python packages.

## Build

Run from the **repository root** (the folder containing the Dockerfile).

Linux:

```bash
docker build -t changedetection .
```

Windows (PowerShell):

```powershell
wslc build -t changedetection .
```

By default the image includes **all extras** (parquet, postgres, wsf), which makes it about
2 GB. For a smaller image, choose the extras with **EXTRAS**:

```bash
docker build -t changedetection-parquet --build-arg EXTRAS="--extra parquet" .
```

```powershell
wslc build -t changedetection-parquet --build-arg EXTRAS="--extra parquet" .
```

| EXTRAS value | Commands that work |
|---|---|
| **--all-extras** (default) | all |
| *(empty string)* | core only: road-line-compare, check-multipart-size, compare-geometry, export-gpkg-geoparquet |
| **--extra parquet** | core + generate-datachange |
| **--extra wsf** | core + wsf-* |

**Rebuild after changing code** under **src/**. The dependency layer is cached, so a
code-only rebuild takes seconds. Add **--no-cache** to force a full rebuild.

Check the image exists:

```bash
docker images changedetection
```

```powershell
wslc images
```

## Run

The general form is:

```
docker run --rm [-v host_folder:/container_folder ...] changedetection <command> [options]
wslc   run --rm [-v host_folder:/container_folder ...] changedetection <command> [options]
```

- **<command>** is any command from the table below. With no command, the image
  prints **generate-datachange --help**.
- **--rm** removes the container when the command finishes.
- Add **--help** after a command to list its options. This is safe and reads no data.

```bash
docker run --rm changedetection check-multipart-size --help
```

```powershell
wslc run --rm changedetection check-multipart-size --help
```

### Paths: mount folders and use container paths

The container **cannot see your files** unless you mount them with
**-v host_folder:/container_folder**, and the options must then use the
**container path**.

**The defaults built into the scripts are Windows paths** (for example
**C:\Data\toposource\topographic-data\topographic-data.gpkg**). They do not exist
inside the container, so **always pass the input and output options**. If you don't,
the command fails with **No such file or directory**.

| Host | Mount example | Use in options |
|---|---|---|
| Linux | **-v /data/toposource:/data** | **/data/topographic-data.gpkg** |
| Windows | **-v C:\Data\toposource:/data** | **/data/topographic-data.gpkg** |

Outputs written under a mounted folder appear on the host. Anything written
elsewhere in the container is lost when it stops.

### Example: multipart and size check on road_line

Linux:

```bash
docker run --rm \
  -v /data/toposource/topographic-data:/data \
  -v /tmp/export:/out \
  changedetection check-multipart-size \
    --gpkg /data/topographic-data.gpkg \
    --layers road_line \
    --output-csv /out/road_line_multipart.csv \
    --export-geojson --geojson-folder /out/road_line_geojson
```

Windows (PowerShell; the backtick continues the line):

```powershell
wslc run --rm **
  -v C:\Data\toposource\topographic-data:/data **
  -v C:\Temp\export:/out **
  changedetection check-multipart-size **
    --gpkg /data/topographic-data.gpkg **
    --layers road_line **
    --output-csv /out/road_line_multipart.csv **
    --export-geojson --geojson-folder /out/road_line_geojson
```

The CSV is written to **C:\Temp\export\road_line_multipart.csv** on Windows.

### Example: road line compare (two inputs)

Mount each input folder and the output folder separately:

```powershell
wslc run --rm **
  -v C:\Data\Topo50\kart-source\nz_addresses\nz-roads-pilot:/roads **
  -v C:\Data\toposource\topographic-data:/topo **
  -v C:\Temp\export\road_line_compare:/out **
  changedetection road-line-compare **
    --roads-gpkg /roads/nz-roads-pilot.gpkg **
    --road-line-path /topo/topographic-data.gpkg **
    --output-folder /out
```

On Linux, use **docker** with Linux host paths and **\** line continuations.

### Example: WSF extract

```bash
docker run --rm -v /tmp/wsf:/wsf changedetection wsf-extract --name queenstown \
  --min-lon 168.5 --min-lat -45.05 --max-lon 169.5 --max-lat -44.5 --out-dir /wsf
```

### Running several layers or files from a script

To run the container once per input (as in a batch validation), build the
command as a list and call it with **subprocess**. Pass the Windows path on the
host side of **-v** and container paths in the options:

```python
import subprocess

host_folder = r"C:\Data\toposource\topographic-data"
for layer in ["road_line", "railway_line", "vegetation"]:
    command = [
        "wslc", "run", "--rm",
        "-v", f"{host_folder}:/data",
        "-v", r"C:\Temp\export:/out",
        "changedetection", "check-multipart-size",
        "--gpkg", "/data/topographic-data.gpkg",
        "--layers", layer,
        "--output-csv", f"/out/{layer}_multipart.csv",
    ]
    result = subprocess.run(command, check=False, capture_output=True, text=True)
    print(layer, result.returncode, result.stdout.strip().splitlines()[-1:] )
```

Leave out **-it** when you capture output from a script; it is only needed for an
interactive shell.

## Commands in the image

| Command | Extra | Notes |
|---|---|---|
| **road-line-compare** | core | |
| **check-multipart-size** | core | |
| **compare-geometry** | core | |
| **export-gpkg-geoparquet** | core | |
| **generate-datachange** | parquet | Can also read S3 / HTTPS paths; no mount needed for those. |
| **generate-datachange-postgres** | postgres | **Settings are in the script**. Meant to be run locally, not in a container. |
| **export-postgres-geoparquet** | postgres | **Settings are in the script**. Meant to be run locally, not in a container. |
| **wsf-extract** / **-example** | wsf | Downloads from the WSF Zarr store; needs internet. |
| **wsf-latest-changes** / **-example** | wsf | |
| **wsf-cluster** / **-example** | wsf | |

## Interactive shell

To look around inside the image (for example to check a mount):

```bash
docker run --rm -it -v /data:/data changedetection bash
```

```powershell
wslc run --rm -it -v C:\Data:/data changedetection bash
```

## Troubleshooting

| Problem | Fix |
|---|---|
| **No such file or directory: C:\Data\...** | A default Windows path was used. Mount the folder and pass the container path in the option. |
| Output files on Linux are owned by **root** | The container runs as root. Add **--user "$(id -u):$(id -g)"** to **docker run**. |
| **docker**/**wslc** cannot find the Dockerfile | Run **build** from the repository root, or pass **-f path/to/Dockerfile**. |
| Code changes do not show up | Rebuild the image; the code is copied in at build time, not mounted. |
| Old untagged images use disk space | **docker image prune** / **wslc rmi <image id>** (IDs from **wslc images**). |
| GeoPackages or Parquet files are missing from the image | That's intended: **.dockerignore** keeps ***.gpkg**, ***.parquet**, ***.tif**, **data/** and **output/** out of the build. Mount data at run time instead. |
