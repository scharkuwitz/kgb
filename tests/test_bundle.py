"""Offline tests for kgb.bundle: a real index and work folders in a temp dir, packed and read back."""

import json
import sqlite3
import tarfile
from contextlib import closing

import numpy as np
import pytest

from kgb import bundle, config, ingest
from kgb.schema import ContractMeta, Item
from kgb.store import DocRecord, Store

DIM = 4


@pytest.fixture
def data(tmp_path, monkeypatch):
    """data/ with an index of documents aaa and bbb; work folders aaa (complete), ccc (complete, not indexed),
    ddd (incomplete), a leftover temp file; probe/ and contracts/ with one file each."""
    monkeypatch.setattr(config, "EMBED_DIM", DIM)

    def fake_load_record(wd):  # complete = has doc.json; the real check is tested in test_ingest
        if not (wd / "doc.json").exists():
            raise ingest.IncompleteError("missing doc.json")

    monkeypatch.setattr(ingest, "load_record", fake_load_record)
    d = tmp_path / "data"
    st = Store(d / "kgb.sqlite")
    for doc_id in ("aaa", "bbb"):
        items = [Item(name="Хамгаалалтын гутал", unit_price=85000.0, search_text="хамгаалалтын гутал")]
        meta = ContractMeta(doc_type="framework", supplier="Нийлүүлэгч ХХК", valid_to="2099-01-01")
        st.upsert(DocRecord(doc_id, f"{doc_id}.pdf", 3, meta, items, np.eye(1, DIM, dtype=np.float32)))
    for doc_id, complete in (("aaa", True), ("ccc", True), ("ddd", False)):
        wd = d / "work" / doc_id
        (wd / "items").mkdir(parents=True)
        (wd / "items" / "001.json").write_text("[]", encoding="utf-8")
        if complete:
            (wd / "doc.json").write_text(json.dumps({"id": doc_id}), encoding="utf-8")
    (d / "work" / "aaa" / "items.json.x1y2.tmp").write_text("half", encoding="utf-8")
    for sub in ("probe/api", "contracts"):
        (d / sub).mkdir(parents=True)
    (d / "probe" / "api" / "out.txt").write_text("probe", encoding="utf-8")
    (d / "contracts" / "doc.pdf").write_bytes(b"%PDF-1.7")
    return d


def build(data, tmp_path, **kw):
    return bundle.build(tmp_path / "dist", data=data, db=data / "kgb.sqlite", work=data / "work", **kw)


def test_layout_manifest_and_index_copy(data, tmp_path):
    path, manifest = build(data, tmp_path)
    assert path.parent == tmp_path / "dist" and path.name.endswith(".tar.gz")
    assert not list(path.parent.glob("*.part"))
    with tarfile.open(path) as tar:
        names = tar.getnames()
        members = tar.getmembers()
        inside = json.loads(tar.extractfile("data/BUNDLE.json").read())
        tar.extractall(tmp_path / "server", filter="data")
    assert names[:2] == ["data", "data/kgb.sqlite"]
    assert "data/work/aaa/items/001.json" in names and "data/probe/api/out.txt" in names
    assert not [n for n in names if n.endswith(".tmp") or n.startswith("data/contracts")]
    assert all(m.uid == 0 and m.gid == 0 and m.uname == "" and m.mode in (0o644, 0o755) for m in members)
    assert inside == manifest
    assert manifest["index"]["documents"] == 2 and manifest["embed_dim"] == DIM
    assert manifest["work_folders"] == 3
    assert manifest["incomplete_work_folders"] == ["ddd: missing doc.json"]
    assert manifest["work_not_indexed"] == ["ccc"] and manifest["indexed_without_work"] == ["bbb"]
    assert manifest["with_contracts"] is False
    assert manifest["files"] == len([m for m in members if m.isfile()])

    db = tmp_path / "server" / "data" / "kgb.sqlite"
    assert Store(db).counts()["items"] == 2
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_with_contracts(data, tmp_path):
    path, manifest = build(data, tmp_path, with_contracts=True)
    with tarfile.open(path) as tar:
        assert "data/contracts/doc.pdf" in tar.getnames()
    assert manifest["with_contracts"] is True


def test_missing_index_is_refused_and_not_created(data, tmp_path):
    (data / "kgb.sqlite").unlink()
    with pytest.raises(FileNotFoundError):
        build(data, tmp_path)
    assert not (data / "kgb.sqlite").exists()
