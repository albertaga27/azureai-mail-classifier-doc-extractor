import argparse
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED, ZipFile


def source_files():
    root = Path(__file__).resolve().parents[3]
    for name in ("function_app.py", "host.json", "requirements.txt"):
        yield root / "src" / "claims" / name, Path(name)
    for directory in (root / "src/claims/claim_assessment", root / "src/backend/common"):
        for source in sorted(directory.rglob("*.py")):
            if "__pycache__" not in source.parts and source.resolve().is_relative_to(directory.resolve()):
                yield source, Path(directory.name) / source.relative_to(directory)


def package(output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for source, relative in source_files():
            archive.write(source, str(relative))
    return output


def stage(output: Path) -> Path:
    if output.parent.name != ".azd-package" or output.name not in {"intake", "simulator"}:
        raise ValueError("Claims staging requires a dedicated .azd-package/intake or .azd-package/simulator directory")
    marker = output / ".claims-stage"
    if output.exists():
        if not marker.is_file() or marker.read_text() != "azd-claims-package\n":
            raise ValueError("Refusing to overwrite an unmarked claims staging directory")
        shutil.rmtree(output)
    output.mkdir(parents=True)
    marker.write_text("azd-claims-package\n")
    (output / ".funcignore").write_text(".claims-stage\n")
    for source, relative in source_files():
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Package claims Functions without credentials, data or FNOL entry points")
    parser.add_argument("--output", type=Path, default=Path(".claims-data/packages/claims-functions.zip"))
    parser.add_argument("--stage", type=Path)
    arguments = parser.parse_args()
    print(stage(arguments.stage) if arguments.stage else package(arguments.output))