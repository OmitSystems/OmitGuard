import argparse
import hashlib
import importlib.metadata as md
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parents[1]
MODEL_FILE = "en_core_web_md-3.8.0-py3-none-any.whl"
PLATFORM_TAGS = {
    "win32": [("lib", "win_amd64")],
    "darwin": [("lib", "macosx_11_0_arm64"), ("lib-x86_64", "macosx_10_13_x86_64")],
}

NOTICE = PACKAGE / "NOTICE"
Installer = Callable[[Path, str, str], None]


def pip_install(target: Path, tag: str, python_version: str) -> None:
    with tempfile.TemporaryDirectory() as wheels:
        subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "-w", wheels, str(PACKAGE)], check=True)
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--target", str(target), "--platform", tag,
             "--python-version", python_version, "--only-binary=:all:", "--find-links", wheels, "omit-guard"],
            check=True,
        )


def verified_model(path: Path) -> Path:
    from omit_guard.names import MODEL_SHA256
    if hashlib.sha256(path.read_bytes()).hexdigest() != MODEL_SHA256:
        raise SystemExit("model wheel does not match the pinned SHA-256")
    return path


def fetch_model(dest: Path) -> Path:
    from omit_guard.names import MODEL_URL
    out = dest / MODEL_FILE
    with urllib.request.urlopen(MODEL_URL) as r, open(out, "wb") as f:
        shutil.copyfileobj(r, f)
    return verified_model(out)


def _license(dist) -> str:
    m = dist.metadata
    text = m.get("License-Expression") or m.get("License") or ""
    if not text or len(text) > 80 or "\n" in text:
        classifiers = [c.split("::")[-1].strip() for c in m.get_all("Classifier") or [] if c.startswith("License ::")]
        text = ", ".join(classifiers) or "see package metadata"
    return text


LICENSE_FILE = re.compile(r"(^|/)(LICEN[CS]E|COPYING|NOTICE)[^/]*$", re.I)


def _license_texts(dist) -> list[tuple[str, str]]:
    out = []
    for f in dist.files or []:
        if LICENSE_FILE.search(f.as_posix()) and ".dist-info/" in f.as_posix():
            try:
                out.append((f.name, dist.locate_file(f).read_text(encoding="utf-8", errors="replace")))
            except OSError:
                pass
    return sorted(out)


def third_party_listing(libs: list[Path]) -> str:
    dists = {(d.metadata["Name"], d.version): d for d in md.distributions(path=[str(p) for p in libs])}
    parts = []
    for (name, version), d in sorted(dists.items(), key=lambda kv: kv[0][0].lower()):
        parts.append(f"{'=' * 72}\n{name} {version} ({_license(d)})\n{'=' * 72}")
        texts = _license_texts(d)
        if not texts:
            parts.append("No licence file shipped by this package.")
        for fname, text in texts:
            parts.append(f"--- {fname} ---\n{text.rstrip()}")
    return "\n\n".join(parts) + "\n"


def build_bundle(dest: Path, *, platform: str = "win32", model_wheel: Path, python_version: str = "3.11",
                 installer: Installer = pip_install) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / "manifest.json", dest / "manifest.json")
    server = dest / "server"
    (server / "model").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / "main.py", server / "main.py")
    shutil.copyfile(model_wheel, server / "model" / MODEL_FILE)
    for lib, tag in PLATFORM_TAGS[platform]:
        installer(server / lib, tag, python_version)
    shutil.copyfile(NOTICE, dest / "NOTICE")
    shutil.copyfile(PACKAGE / "LICENSE", dest / "LICENSE")
    (dest / "THIRD_PARTY_LICENSES.txt").write_text(
        third_party_listing([server / lib for lib, _ in PLATFORM_TAGS[platform]]), encoding="utf-8")
    return dest


def pack(stage: Path, out: Path) -> int:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(stage).as_posix())
    return out.stat().st_size


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", choices=sorted(PLATFORM_TAGS), required=True)
    ap.add_argument("--model-wheel", type=Path)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    out = a.out or Path(f"omit-guard-{a.platform}.mcpb")
    with tempfile.TemporaryDirectory() as tmp:
        model = verified_model(a.model_wheel) if a.model_wheel else fetch_model(Path(tmp))
        stage = build_bundle(Path(tmp) / "stage", platform=a.platform, model_wheel=model)
        size = pack(stage, out)
        model_size = model.stat().st_size
    print(f"{out}: {size / 1e6:.1f} MB (model wheel {model_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
