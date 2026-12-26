from pathlib import Path
from typing import Mapping
from uuid import uuid4


def new_seed() -> str:
    return f"leak{uuid4().hex[:12]}@example.test"


def variants(seed: str) -> tuple[bytes, ...]:
    return (
        seed.encode("utf-8"),
        seed.encode("utf-16-le"),
        seed.lower().encode("utf-8"),
        seed.split("@")[0].encode("utf-8"),
    )


def _hit(data: bytes, seed: str) -> bool:
    low = data.lower()
    return any(v in data or v.lower() in low for v in variants(seed))


def scan(channels: Mapping[str, str | bytes], seed: str) -> list[str]:
    return [
        name for name, v in channels.items()
        if _hit(v.encode("utf-8") if isinstance(v, str) else v, seed)
    ]


def scan_tree(root: Path, seed: str) -> list[Path]:
    return [p for p in sorted(Path(root).rglob("*")) if p.is_file() and _hit(p.read_bytes(), seed)]
