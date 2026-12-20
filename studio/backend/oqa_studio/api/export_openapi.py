import argparse
import json
from pathlib import Path

from .contract import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Export the OQA Studio REST/SSE contract")
    parser.add_argument("output", type=Path)
    parser.add_argument("--check", action="store_true", help="Fail if the committed contract needs regeneration")
    args = parser.parse_args()
    serialized = json.dumps(create_app().openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.check:
        if not args.output.exists() or args.output.read_text(encoding="utf-8") != serialized:
            parser.exit(1, f"{args.output} is not up to date\n")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
