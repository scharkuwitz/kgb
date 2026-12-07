"""Pack the local data for a server: one .tar.gz that unpacks to `data/` next to compose.yaml.

    uv run python -m kgb.bundle [dest_dir] [--with-contracts]     # default dest_dir: dist/ (git-ignored)

The container (see Dockerfile, compose.yaml) bind-mounts `./data` at /app/data and reads exactly this layout:

    data/kgb.sqlite       the index, as a consistent copy (`Store.export`, VACUUM INTO: includes what still sits
                          in the WAL file, which a plain file copy can miss)
    data/work/<sha12>/    every work folder (source copy, readings, embeddings), the source of truth:
                          `python -m kgb.ingest --reindex` rebuilds the index from it with no model call
    data/probe/           probe output, as is
    data/contracts/       only with --with-contracts (the API never reads it; work/ holds a copy of each source)
    data/BUNDLE.json      manifest: when, from which commit, index counts, embedding model and dimension, files

Nothing in the archive depends on where it was made: work folders and the index hold no absolute paths.
Temp files (`*.tmp`) of an interrupted write are left out. Owners are reset (uid/gid 0, no names) and modes
normalised to 644/755, so the files belong to whoever unpacks them on the server.

The archive holds the supplier contracts: copy it to the server directly (scp/rsync), never into git.
"""

import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime
from pathlib import Path

from kgb import config, ingest, store

SKIP_SUFFIXES = (".tmp",)


def _files(root: Path) -> list[Path]:
    """Every file and directory under root, sorted, without temp files."""
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*") if not p.name.endswith(SKIP_SUFFIXES))


def _commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=config.ROOT, capture_output=True,
                             text=True, timeout=10)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _normalise(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mode = 0o755 if info.isdir() else 0o644
    return info


def check_work(work: Path) -> tuple[list[str], list[str]]:
    """(complete work folder ids, 'id: reason' for incomplete or stale ones). No model call."""
    ok, bad = [], []
    for wd in sorted(p for p in work.iterdir() if p.is_dir()) if work.is_dir() else []:
        try:
            ingest.load_record(wd)
            ok.append(wd.name)
        except Exception as e:
            bad.append(f"{wd.name}: {e}")
    return ok, bad


def build(dest_dir: str | Path = config.ROOT / "dist", *, data: Path | None = None, db: Path | None = None,
          work: Path | None = None, with_contracts: bool = False) -> tuple[Path, dict]:
    """Write the archive into dest_dir. Returns (archive path, manifest). Refuses a missing index."""
    data, db, work = Path(data or config.DATA), Path(db or config.DB), Path(work or config.WORK)
    if not db.is_file():
        raise FileNotFoundError(f"no index at {db}; run `python -m kgb.ingest --reindex` first")
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive = dest_dir / f"kgb-data-{stamp}.tar.gz"
    partial = archive.with_name(archive.name + ".part")

    # (path on disk, name in the archive) for each tree that goes in; the index is added separately
    trees = [(work, "data/work"), (data / "probe", "data/probe")]
    if with_contracts:
        trees.append((data / "contracts", "data/contracts"))

    with tempfile.TemporaryDirectory() as tmp:
        snapshot = store.Store(db).export(Path(tmp) / "kgb.sqlite")
        # Describe the copy that goes into the archive, not the live index, which an ingest or upload may change
        # after the export.
        packed = store.Store(snapshot)
        counts = packed.counts()
        indexed = {d["id"] for d in packed.documents()}
        complete, incomplete = check_work(work)

        entries = [(snapshot, "data/kgb.sqlite")]
        for root, name in trees:
            if root.is_dir():
                entries.append((root, name))
                entries += [(p, f"{name}/{p.relative_to(root).as_posix()}") for p in _files(root)]
        files = [p for p, _ in entries if p.is_file()]
        manifest = {
            "created": datetime.now().astimezone().isoformat(timespec="seconds"),
            "commit": _commit(),
            "index": counts,
            "embed_model": config.EMBED_MODEL,
            "embed_dim": config.EMBED_DIM,
            "work_folders": len(complete) + len(incomplete),
            "incomplete_work_folders": incomplete,
            "work_not_indexed": sorted(set(complete) - indexed),
            "indexed_without_work": sorted(indexed - set(complete)),
            "with_contracts": with_contracts and (data / "contracts").is_dir(),
            "files": len(files) + 1,  # + BUNDLE.json
            "bytes": sum(p.stat().st_size for p in files),
        }

        try:
            with tarfile.open(partial, "w:gz", compresslevel=6) as tar:
                tar.add(data, arcname="data", recursive=False, filter=_normalise)
                for path, name in entries:
                    tar.add(path, arcname=name, recursive=False, filter=_normalise)
                raw = json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8")
                info = _normalise(tarfile.TarInfo("data/BUNDLE.json"))
                info.size, info.mtime = len(raw), int(time.time())
                tar.addfile(info, io.BytesIO(raw))
            partial.replace(archive)
        finally:
            partial.unlink(missing_ok=True)
    return archive, manifest


def unpack_command(archive_name: str) -> str:
    """The shell line that puts an archive in place of ./data on the server (README shows the same line). The old
    data/ is moved to a new data.old-<time>/; if it cannot be moved, nothing is unpacked, so a new bundle never
    lands on top of old work folders (a later --reindex would bring documents back that the bundle dropped)."""
    return ('if [ -e data ]; then mv -T data "data.old-$(date +%Y%m%d-%H%M%S)"; fi '
            f"&& [ ! -e data ] && tar -xzf {archive_name}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    if flags - {"--with-contracts"} or len(args) > 1:
        print(__doc__)
        sys.exit(2)
    print(f"index {config.DB}\nwork  {config.WORK}\ndata  {config.DATA}")
    started = time.perf_counter()
    path, m = build(*args, with_contracts="--with-contracts" in flags)
    print(f"\nmanifest (also inside the archive as data/BUNDLE.json):\n{json.dumps(m, ensure_ascii=False, indent=1)}")
    problems = m["incomplete_work_folders"] or m["work_not_indexed"] or m["indexed_without_work"]
    if problems:
        print("\nWARNING: index and work folders disagree (see the manifest); "
              "`python -m kgb.ingest --reindex` on the server makes the index match work/.")
    size = path.stat().st_size / 1024 / 1024
    print(f"\nwrote {path.resolve()} ({size:.1f} MB, {time.perf_counter() - started:.0f}s)")
    print(f"sha256 {sha256(path)}")
    print(f"""
On the server, in the folder holding compose.yaml (the stack must be stopped while data/ is replaced; the old
data/ is kept as data.old-<time>/, and nothing is unpacked if it cannot be moved, so a bundle never mixes with it):
  scp "{path.name}" <server>:<that folder>/
  docker compose down                          # if it is running
  {unpack_command(path.name)}
  docker compose up -d --build
  curl -s localhost:8000/health                # documents {m['index']['documents']}, items {m['index']['items']}
The server's .env must use KGB_EMBED_MODEL={m['embed_model']} and KGB_EMBED_DIM={m['embed_dim']} (the defaults if unset).""")
