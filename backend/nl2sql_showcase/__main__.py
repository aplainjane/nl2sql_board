"""python -m nl2sql_showcase [--config path] [--host H] [--port P]   (run from backend/)"""

import argparse
from pathlib import Path

from .config import load
from .server import serve


def main():
    parser = argparse.ArgumentParser(prog="nl2sql_showcase")
    parser.add_argument("--config", type=Path, default=None, help="默认是项目根目录的 config.toml")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    settings = load(args.config)
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port
    serve(settings)


if __name__ == "__main__":
    main()
