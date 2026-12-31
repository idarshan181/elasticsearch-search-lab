import os
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    if argv[:1] == ["generate"]:
        from app import dataset  # imported here so `python -m app` does not load the dataset module for nothing

        try:
            n = int(argv[1])
        except (IndexError, ValueError):
            print("usage: python -m app generate N (1..1000000)", file=sys.stderr)
            return 2
        path = Path(os.getenv("DATA_DIR", "./data")) / "products.json"
        try:
            dataset.generate(n, path)
        except ValueError as exc:  # generate's own range error
            print(f"usage: python -m app generate N: {exc}", file=sys.stderr)
            return 2
        print(f"wrote {n} products to {path}")
        return 0
    import uvicorn  # lazy: the generate command does not need the web stack

    # 0.0.0.0 so Docker's port mapping can reach the container; compose publishes it on 127.0.0.1 only
    uvicorn.run("app.main:build", factory=True, host="0.0.0.0", port=8006)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
