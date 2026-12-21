"""Generate one offline HTML snapshot from a local manifest."""

import argparse
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from .importer import ImportProblem, load_snapshot
from .report import render


def _write_report(output: Path, content: str) -> None:
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=".observatory-",
            dir=output.parent,
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        temporary.replace(output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if (
            args.output.suffix != ".html"
            or args.output.resolve() == args.manifest.resolve()
        ):
            raise ImportProblem("output must be a separate .html file")
        snapshot = load_snapshot(args.manifest)
        _write_report(args.output, render(snapshot))
    except ImportProblem as error:
        print(f"Observatory: {error}", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, UnicodeError):
        print(
            "Observatory: could not write the HTML output; check its directory and permissions",
            file=sys.stderr,
        )
        return 1
    print(f"Observatory: wrote a local snapshot of {len(snapshot.runs)} runs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
