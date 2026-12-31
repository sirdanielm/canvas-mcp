import gzip
import hashlib
import json
import os

import pytest

from canvas_mcp.gradebook import _gal_pinned_storage as storage
from canvas_mcp.gradebook.client import GradebookError
from canvas_mcp.gradebook.model import digest
from canvas_mcp.gradebook.refresh_archive import BINDING, MAX_ARTIFACT
from canvas_mcp.gradebook.store import Store

try:
    storage._supported()
except storage.StorageHold:
    ARCHIVE_CAPABLE = False
else:
    ARCHIVE_CAPABLE = True
private_archive = pytest.mark.skipif(
    not ARCHIVE_CAPABLE,
    reason="Local archive path requires POSIX no-follow directory descriptors",
)


def sh(v):
    return hashlib.sha256(v).hexdigest()


def encode(v):
    return (json.dumps(v, indent=2) + "\n").encode()


def write(p, b):
    p.write_bytes(b)
    p.chmod(0o600)


def setup(tmp_path):
    root = tmp_path / "old"
    store = Store(root)
    archive = tmp_path / "Receipts"
    archive.mkdir(mode=0o700)
    (archive / "objects").mkdir(mode=0o700)
    value = {"fictitious": True, "score": 17}
    ident = digest(value)
    raw = encode(value)
    compressed = gzip.compress(raw, mtime=0)
    primary = root / f"refresh-{ident}.json"
    target = archive / "objects" / f"refresh-{ident}.json.gz"
    write(primary, raw)
    write(target, compressed)
    entry = {
        "sha256": sh(raw),
        "length": len(raw),
        "encoded_sha256": sh(compressed),
        "encoded_length": len(compressed),
    }
    index = {"schema": 1, "store_root": str(root), "entries": {ident: entry}}
    cfg = {
        "schema": 1,
        "store_root": str(root),
        "archive_root": str(archive),
        "index_sha256": "",
        "index_length": 0,
    }

    def bind(index=index, b=None):
        b = encode(index) if b is None else b
        write(archive / "index.json", b)
        cfg.update(index_sha256=sh(b), index_length=len(b))
        write(root / BINDING, encode(cfg))

    bind()
    return store, value, ident, raw, primary, target, index, cfg, bind


@private_archive
def test_present_missing_restart_and_explicit_save(tmp_path):
    store, value, ident, raw, p, t, *_ = setup(tmp_path)
    assert store.load("refresh", ident) == value
    p.unlink()
    assert store.load("refresh", ident) == value
    assert Store(store.root).load("refresh", ident) == value
    assert not p.exists()
    assert Store(store.root).save("refresh", value) == (ident, p)
    assert p.read_bytes() == raw


@private_archive
def test_no_binding_normal_kind_and_unindexed(tmp_path):
    store, value, ident, raw, p, t, *_ = setup(tmp_path)
    assert store.save("refresh", {"new": 1})[1].is_file()
    sid, s = store.save("receipt", {"new": 2})
    assert store.load("receipt", sid) == {"new": 2}
    (store.root / BINDING).unlink()
    assert store.load("refresh", ident) == value


@private_archive
@pytest.mark.parametrize(
    "change",
    [
        "raw_drift",
        "same_value_other_bytes",
        "primary_link",
        "primary_directory",
        "primary_mode",
        "primary_hardlink",
        "gzip_tamper",
        "gzip_missing",
        "gzip_link",
        "index_tamper",
        "binding_symlink",
        "archive_symlink",
        "object_symlink",
        "index_duplicate",
        "duplicate_pin",
        "wrong_semantic",
        "malformed_json",
        "duplicate_json",
        "wrong_store",
        "oversize",
        "gzip_concat",
        "gzip_truncation",
        "gzip_length",
        "traversal",
    ],
)
def test_hold(tmp_path, change):
    store, value, ident, raw, p, t, index, cfg, bind = setup(tmp_path)
    p.unlink()
    if change == "raw_drift":
        write(p, b"bad")
    elif change == "same_value_other_bytes":
        write(p, json.dumps(value).encode())
    elif change == "primary_link":
        p.symlink_to(t)
    elif change == "primary_directory":
        p.mkdir(mode=0o700)
    elif change == "primary_mode":
        write(p, raw)
        p.chmod(0o644)
    elif change == "primary_hardlink":
        write(p, raw)
        os.link(p, p.with_suffix(".extra"))
    elif change == "gzip_tamper":
        write(t, t.read_bytes()[:-1] + b"x")
    elif change == "gzip_missing":
        t.unlink()
    elif change == "gzip_link":
        t.rename(t.with_suffix(".copy"))
        t.symlink_to(t.with_suffix(".copy"))
    elif change == "index_tamper":
        write(t.parent.parent / "index.json", b"bad")
    elif change == "binding_symlink":
        b = store.root / BINDING
        b.rename(b.with_suffix(".other"))
        b.symlink_to(b.with_suffix(".other"))
    elif change == "archive_symlink":
        a = t.parent.parent
        a.rename(a.with_name("relocated"))
        a.symlink_to(a.with_name("relocated"))
    elif change == "object_symlink":
        a = t.parent
        a.rename(a.with_name("relocated"))
        a.symlink_to(a.with_name("relocated"))
    elif change == "index_duplicate":
        b = encode(index).decode()
        begin = b.index('"entries": {') + len('"entries": {')
        bind(b=(b[:begin] + '"' + ident + '":{},' + b[begin:]).encode())
    elif change == "duplicate_pin":
        index["entries"]["a" * 64] = index["entries"][ident]
        bind()
    elif change in ("wrong_semantic", "malformed_json", "duplicate_json"):
        x = (
            encode({"fictitious": False})
            if change == "wrong_semantic"
            else b"{broken"
            if change == "malformed_json"
            else b'{"fictitious":true,"fictitious":false}'
        )
        g = gzip.compress(x, mtime=0)
        write(t, g)
        index["entries"][ident] = {
            "sha256": sh(x),
            "length": len(x),
            "encoded_sha256": sh(g),
            "encoded_length": len(g),
        }
        bind()
    elif change == "wrong_store":
        index["store_root"] = "/elsewhere"
        bind()
    elif change == "oversize":
        index["entries"][ident]["length"] = MAX_ARTIFACT + 1
        bind()
    elif change in ("gzip_concat", "gzip_truncation", "gzip_length"):
        g = t.read_bytes()
        g = (
            g + gzip.compress(b"junk")
            if change == "gzip_concat"
            else g[:-3]
            if change == "gzip_truncation"
            else g
        )
        write(t, g)
        e = index["entries"][ident]
        e.update(encoded_sha256=sh(g), encoded_length=len(g))
        e["length"] += change == "gzip_length"
        bind()
    elif change == "traversal":
        cfg["archive_root"] += "/../Receipts"
        write(store.root / BINDING, encode(cfg))
    with pytest.raises(GradebookError):
        store.load("refresh", ident)
    with pytest.raises(GradebookError):
        store.save("refresh", value)


@private_archive
class TestReadOnlyStore:
    def test_read_only_store_neither_creates_nor_chmods(self, tmp_path):
        import stat

        from canvas_mcp.gradebook.client import GradebookError

        absent = tmp_path / "absent"
        with pytest.raises(FileNotFoundError):
            Store(absent, initialize=False)
        assert not absent.exists()
        root = tmp_path / "private"
        root.mkdir(mode=0o755)
        root.chmod(0o755)  # exercise permissive preimage independent of process umask
        with pytest.raises(GradebookError):
            Store(root, initialize=False)
        assert stat.S_IMODE(root.stat().st_mode) == 0o755
        root.chmod(0o700)
        store = Store(root, initialize=False)
        assert store.root == root and list(root.iterdir()) == []
        alias = tmp_path / "alias"
        alias.symlink_to(root, target_is_directory=True)
        with pytest.raises(GradebookError):
            Store(alias, initialize=False)


@private_archive
@pytest.mark.parametrize(
    "failure",
    [
        "success",
        "missing",
        "open_after_stat",
        "fstat",
        "consumer",
        "post_read",
        "close",
    ],
)
def test_path_handles_are_released_on_every_exit(tmp_path, monkeypatch, failure):
    """Exercise the actual descriptor walk, including faults after acquisition."""
    import errno

    from canvas_mcp.gradebook import _gal_pinned_storage as storage

    root = tmp_path.resolve() / "private"
    root.mkdir(mode=0o700)
    leaf = root / "leaf"
    write(leaf, b"data")
    parts = storage._parts(str(leaf), True)
    real_open, real_close, real_fstat = os.open, os.close, os.fstat
    opened = []
    closed = []

    def tracked_open(path, flags, **kwargs):
        if failure == "open_after_stat" and path == "leaf":
            raise FileNotFoundError(errno.ENOENT, "injected race")
        fd = real_open(path, flags, **kwargs)
        opened.append(fd)
        return fd

    def tracked_close(fd):
        closed.append(fd)
        real_close(fd)
        if failure == "close" and len(closed) == 1:
            raise OSError(errno.EIO, "injected close failure after release")

    def tracked_fstat(fd):
        if failure == "fstat" and fd == opened[-1] and len(opened) >= 2:
            raise OSError(errno.EIO, "injected validation failure after acquisition")
        return real_fstat(fd)

    # Preserve the platform support predicate when replacing open for the test.
    monkeypatch.setattr(os, "supports_dir_fd", os.supports_dir_fd | {tracked_open})
    monkeypatch.setattr(os, "open", tracked_open)
    monkeypatch.setattr(os, "close", tracked_close)
    monkeypatch.setattr(os, "fstat", tracked_fstat)

    def walk():
        with storage._open_path(parts) as (fd, _):
            assert os.read(fd, 4) == b"data"
            if failure == "consumer":
                raise RuntimeError("injected consumer failure")
            if failure == "post_read":
                leaf.unlink()

    if failure == "missing":
        leaf.unlink()
        expected = storage._Missing
    elif failure == "consumer":
        expected = RuntimeError
    elif failure == "success":
        expected = None
    else:
        expected = storage.StorageHold

    if expected is None:
        walk()
    else:
        with pytest.raises(expected):
            walk()

    assert opened and closed == list(reversed(opened))
    for fd in opened:
        with pytest.raises(OSError) as exc:
            real_fstat(fd)
        assert exc.value.errno == errno.EBADF


def test_unsupported_archive_descriptor_capability_holds(tmp_path, monkeypatch):
    # The optional local archive must fail closed if safe descriptor traversal
    # isn't available. Ordinary native Store behavior without the binding is
    # unaffected; full archive semantics run on supported POSIX platforms.
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    with pytest.raises(storage.StorageHold):
        storage.PinnedStorage(tmp_path.resolve())


@private_archive
def test_descriptor_chain_is_bounded_before_open(monkeypatch):
    def forbidden_open(*args, **kwargs):
        pytest.fail("excessive path should hold before any descriptor is acquired")

    monkeypatch.setattr(os, "supports_dir_fd", os.supports_dir_fd | {forbidden_open})
    monkeypatch.setattr(os, "open", forbidden_open)
    with pytest.raises(storage.StorageHold):
        with storage._open_path(("component",) * 129):
            pytest.fail("excessive path was admitted")
