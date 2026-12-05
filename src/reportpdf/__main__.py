"""Command line: ``python -m reportpdf FILE [options]``; see ``--help``."""

from __future__ import annotations

import argparse
import sys

from . import Error, convert, render_region


def _region(text: str) -> tuple[int, tuple[float, float, float, float]]:
    page, _, coords = text.partition(":")
    values = tuple(float(v) for v in coords.split(","))
    if len(values) != 4:
        raise argparse.ArgumentTypeError("expected PAGE:X0,Y0,X1,Y1")
    return int(page), values  # type: ignore[return-value]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m reportpdf", description="Convert a report PDF to Markdown."
    )
    parser.add_argument("file", help="the PDF to read")
    parser.add_argument("--json", action="store_true", help="print the document model as JSON")
    parser.add_argument("--no-tags", action="store_true", help="ignore the structure tree")
    parser.add_argument(
        "--escape",
        choices=("all", "structure"),
        default="all",
        help="'structure' writes prose verbatim, escaping only line-start block markers",
    )
    parser.add_argument(
        "--render",
        nargs=2,
        metavar=("PAGE:X0,Y0,X1,Y1", "OUT.png"),
        help="render a region of a page to a PNG file instead of converting",
    )
    parser.add_argument("--password", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.render:
            page, box = _region(args.render[0])
            image = render_region(args.file, page, box, password=args.password)
            image.save(args.render[1], format="PNG")
            return 0
        document = convert(
            args.file, password=args.password, use_tags="never" if args.no_tags else "auto"
        )
        out = document.to_json() if args.json else document.markdown(escape=args.escape)
        sys.stdout.write(out if out.endswith("\n") or not out else out + "\n")
    except Error as exc:
        print(f"reportpdf: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    except (ValueError, argparse.ArgumentTypeError) as exc:
        print(f"reportpdf: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
