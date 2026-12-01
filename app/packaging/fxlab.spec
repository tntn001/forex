# PyInstaller spec of the FX Lab release (M10). Build from app/ with tools/build-release.ps1:
#   uv run --group release pyinstaller --noconfirm --clean packaging/fxlab.spec
# One folder, two programs sharing it: fxlab-ui.exe (desktop, no console) and fxlab.exe (CLI),
# the same names as the uv scripts. (Windows file names ignore case: they must differ by more.)
# ruff: noqa
# mypy: ignore-errors
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

APP = Path(SPECPATH).parent  # noqa: F821 - provided by PyInstaller
SRC = APP / "src"

# Alembic loads the migration scripts as source files at start-up: ship them as data.
datas = collect_data_files("fxlab", include_py_files=True, subdir="infra/storage/migrations")
build_info = SRC / "fxlab" / "build_info.json"
if build_info.is_file():
    datas.append((str(build_info), "fxlab"))

hiddenimports = collect_submodules("fxlab") + [
    "sqlalchemy.dialects.sqlite",
    "logging.handlers",
]
excludes = ["tkinter", "pytest", "hypothesis", "mypy", "ruff", "IPython", "matplotlib"]


def analysis(script: str) -> Analysis:  # noqa: F821
    return Analysis(  # noqa: F821
        [str(APP / "packaging" / script)],
        pathex=[str(SRC)],
        datas=datas,
        hiddenimports=hiddenimports,
        excludes=excludes,
        noarchive=False,
    )


ui = analysis("entry_ui.py")
cli = analysis("entry_cli.py")

ui_exe = EXE(  # noqa: F821
    PYZ(ui.pure),  # noqa: F821
    ui.scripts,
    exclude_binaries=True,
    name="fxlab-ui",
    console=False,
    icon=None,
    version=None,
)
cli_exe = EXE(  # noqa: F821
    PYZ(cli.pure),  # noqa: F821
    cli.scripts,
    exclude_binaries=True,
    name="fxlab",
    console=True,
)
COLLECT(  # noqa: F821
    ui_exe,
    ui.binaries,
    ui.datas,
    cli_exe,
    cli.binaries,
    cli.datas,
    name="FxLab",
)
