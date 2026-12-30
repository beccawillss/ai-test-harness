"""Owner-only file boundary for the single-user, offline review rehearsal."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

if os.name == "posix":
    import fcntl


def _private(path: Path, *, directory: bool) -> None:
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not kind(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError("Expected a private owner-only location")


def _sync(path: Path) -> None:
    fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Files:
    """The caller supplies a trusted, non-synced, unbacked private parent."""

    directory = "study02-review"
    limit = 262144

    def __init__(self, parent: Path):
        if os.name != "posix":
            raise ValueError("Local review requires POSIX file permissions")
        if parent.is_symlink():
            raise ValueError("Indirect review location")
        parent = parent.resolve(strict=True)
        _private(parent, directory=True)
        for path in (parent, *parent.parents):
            if (path / ".git").exists() or path.name.casefold().startswith(
                (
                    "icloud",
                    "dropbox",
                    "onedrive",
                    "google drive",
                    "googledrive",
                    "mobile documents",
                    "cloudstorage",
                )
            ):
                raise ValueError("Choose private local storage outside Git and sync")
        self.root = parent / self.directory
        self.state = self.root / "records" / "state.json"
        self.mapping = self.root / "linkage" / "links.json"
        self.pending = self.root / "erasing.json"
        self.receipt = self.root / "deleted.json"
        self.seals = tuple(self.state.parent / f"lock-{i}.sha256" for i in range(1, 5))
        self.signoff = self.state.parent / "signoff.sha256"

    @contextmanager
    def exclusive(self, *, create: bool = False) -> Iterator[None]:
        _private(self.root.parent, directory=True)
        if create:
            self.root.mkdir(mode=0o700)
            _sync(self.root.parent)
        _private(self.root, directory=True)
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            for path in (self.mapping.parent, self.state.parent):
                if create:
                    path.mkdir(mode=0o700)
                _private(path, directory=True)
            if create:
                _sync(self.root)
            yield
        finally:
            os.close(fd)

    @classmethod
    def read(cls, path: Path) -> bytes:
        _private(path, directory=False)
        with path.open("rb") as stream:
            data = stream.read(cls.limit + 1)
        if len(data) > cls.limit:
            raise ValueError("Oversized private record")
        return data

    @classmethod
    def write(cls, path: Path, body: bytes) -> None:
        if len(body) > cls.limit:
            raise ValueError("Oversized private record")
        temp = path.with_suffix(".new")
        # A crash before rename leaves only an uncommitted scratch file.
        if temp.exists():
            _private(temp, directory=False)
            temp.unlink()
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, path)
            _sync(path.parent)
        finally:
            temp.unlink(missing_ok=True)

    def reconcile(self, digests: tuple[bytes, ...], signoff: bytes | None) -> None:
        """Keep a separate write-once acknowledgement after each atomic save.

        A process can stop between replacing state and acknowledging its final
        commit. Finish that acknowledgement before returning a new release.
        """
        for i, path in enumerate((*self.seals, self.signoff)):
            expected = (digests[i] if i < len(digests) else None) if i < 4 else signoff
            if path.exists() or path.is_symlink():
                if self.read(path) != expected:
                    raise ValueError("Saved review disagrees with a prior lock")
            elif expected is None:
                continue
            else:
                self.write(path, expected)

            # A restart can find matching bytes between replacement and chmod.
            # Finish the same acknowledgement without rewriting its digest.
            if stat.S_IMODE(path.lstat().st_mode) != 0o400:
                path.chmod(0o400)
                if stat.S_IMODE(path.lstat().st_mode) != 0o400:
                    raise ValueError("Review acknowledgement must be read-only")

    def erase(self) -> None:
        """Resume interrupted erasure before any other access is allowed."""
        marker = self.receipt if self.receipt.exists() else self.pending
        _private(marker, directory=False)
        for path in (self.mapping, self.state, *self.seals, self.signoff):
            for item in (path, path.with_suffix(".new")):
                if item.exists() or item.is_symlink():
                    _private(item, directory=False)
                    item.unlink()
        for folder in (self.mapping.parent, self.state.parent):
            _sync(folder)
            if any(folder.iterdir()):
                raise ValueError("Unexpected copy needs owner attention")
        if set(self.root.iterdir()) != {marker, self.mapping.parent, self.state.parent}:
            raise ValueError("Unexpected file needs owner attention")
        if marker == self.pending:
            os.replace(self.pending, self.receipt)
            _sync(self.root)
