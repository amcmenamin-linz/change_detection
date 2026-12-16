"""Build command-line tools into one PyInstaller onedir folder.

Build from the repository root:

    uv sync --group binary
    uv run pyinstaller --clean --noconfirm change-detection.spec

Each name in TOOLS becomes its own executable in dist/change-detection, sharing
one set of libraries. The entry point for each name is read from
[project.scripts] in pyproject.toml, so the executables take exactly the same
options as `uv run <name>`.

The entry-point modules are inside the ``src`` package and use relative
imports, so they cannot be given to PyInstaller as scripts directly. A small
launcher script is written for each tool under build/launchers instead.
"""

import tomllib
from pathlib import Path

from PyInstaller.building.build_main import Analysis, COLLECT, EXE, PYZ
from PyInstaller.utils.hooks import collect_all

project_root = Path(SPECPATH)

# Commands to build. Every name must be in [project.scripts], and its extra
# (if any) must be installed when building.
TOOLS = (
    # core
    "road-line-compare",
    "check-multipart-size",
    "compare-geometry",
    "export-gpkg-geoparquet",
    # parquet extra (duckdb): uv sync --extra parquet --group binary
    "generate-datachange",
)

# Modules none of the tools use. Excluding them keeps the build smaller.
EXCLUDES = [
    "psycopg",
    "sqlalchemy",
    "rasterio",
    "rioxarray",
    "xarray",
    "zarr",
    "obstore",
    "sklearn",
    "matplotlib",
    "tkinter",
    "IPython",
    "pytest",
]

# PyInstaller's analysis misses pyogrio's compiled submodules (pyogrio._geometry
# and others) and its bundled GDAL / PROJ data, so collect all of it.
pyogrio_datas, pyogrio_binaries, pyogrio_hiddenimports = collect_all("pyogrio")

scripts = tomllib.loads((project_root / "pyproject.toml").read_text(encoding="utf-8"))[
    "project"
]["scripts"]
launcher_folder = project_root / "build" / "launchers"
launcher_folder.mkdir(parents=True, exist_ok=True)

collected = []
for name in TOOLS:
    module_name, function_name = scripts[name].split(":")
    launcher = launcher_folder / f"{name.replace('-', '_')}.py"
    launcher.write_text(
        f"from {module_name} import {function_name}\n\n{function_name}()\n",
        encoding="utf-8",
    )
    analysis = Analysis(
        [str(launcher)],
        pathex=[str(project_root)],
        binaries=pyogrio_binaries,
        datas=pyogrio_datas,
        hiddenimports=pyogrio_hiddenimports,
        hookspath=[],
        hooksconfig={},
        runtime_hooks=[],
        excludes=EXCLUDES,
        noarchive=False,
    )
    pyz = PYZ(analysis.pure)
    executable = EXE(
        pyz,
        analysis.scripts,
        [],
        exclude_binaries=True,
        name=name,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=True,
        contents_directory=".",
    )
    collected += [executable, analysis.binaries, analysis.datas]

COLLECT(
    *collected,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="change-detection",
)
