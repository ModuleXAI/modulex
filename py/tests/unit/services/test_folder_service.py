"""Folder-tree invariants (Phase 2c).

Pins the tree footguns:
  * re-parenting into SELF or into a DESCENDANT is rejected (would orphan a subtree into a ring)
  * paths are materialized by walking parent_id on READ (no stored path column to drift), and the
    walk is guarded against an already-corrupted ring
  * archiving cascades to descendant folders + their files, and NEVER touches the storage counter
  * folder mutations take the per-org advisory lock, and the COMMIT happens after it — the commit
    is what releases a transaction-scoped lock, so it must never be held across one
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from app.models.organization_file import OrganizationFileFolder
from app.services.storage.file_service import OrgFileNotFoundError
from app.services.storage.folder_service import FolderConflictError, FolderService

_ORG = str(uuid.uuid4())
_ROOT = uuid.uuid4()
_CHILD = uuid.uuid4()
_GRANDCHILD = uuid.uuid4()


def _folder(fid, name, parent=None, deleted_at=None):
    return OrganizationFileFolder(
        id=fid,
        organization_id=uuid.UUID(_ORG),
        name=name,
        parent_id=parent,
        sort_order=0,
        deleted_at=deleted_at,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


_TREE = [
    _folder(_ROOT, "root"),
    _folder(_CHILD, "child", parent=_ROOT),
    _folder(_GRANDCHILD, "grandchild", parent=_CHILD),
]


class _Result:
    def __init__(self, value=None, rows=None, rowcount=0):
        self._value = value
        self._rows = rows or []
        self.rowcount = rowcount

    def scalar_one_or_none(self):
        return self._value

    def scalar(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _FakeDB:
    """Logs every statement so ordering (lock -> work -> commit) can be asserted."""

    def __init__(self, results):
        self._results = list(results)
        self.log: list[str] = []
        self.commits = 0

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if "pg_advisory_xact_lock" in sql:
            self.log.append("advisory_lock")
        elif sql.strip().upper().startswith("UPDATE"):
            self.log.append("update")
        else:
            self.log.append("select")
        return self._results.pop(0) if self._results else _Result()

    def add(self, obj):
        self.log.append("add")

    async def flush(self):
        self.log.append("flush")

    async def commit(self):
        self.commits += 1
        self.log.append("commit")

    async def rollback(self):
        self.log.append("rollback")


def _service(results):
    svc = FolderService.__new__(FolderService)
    svc.db = _FakeDB(results)
    return svc


# ------------------------------------------------------------------ cycle prevention

async def test_reparent_into_self_is_rejected():
    svc = _service([_Result(), _Result(value=_folder(_CHILD, "child", parent=_ROOT))])
    with pytest.raises(FolderConflictError):
        await svc.update_folder(_ORG, _CHILD, parent_id=_CHILD, reparent=True)
    assert svc.db.commits == 0, "a rejected move must not commit"


async def test_reparent_into_own_descendant_is_rejected():
    """The classic tree footgun: root -> grandchild would orphan the whole subtree."""
    svc = _service([
        _Result(),                                        # advisory lock
        _Result(value=_folder(_ROOT, "root")),            # _get(root)
        _Result(rows=_TREE),                              # _load_folders for descendant walk
    ])
    with pytest.raises(FolderConflictError):
        await svc.update_folder(_ORG, _ROOT, parent_id=_GRANDCHILD, reparent=True)
    assert svc.db.commits == 0


async def test_cycle_check_sees_through_an_archived_intermediate_folder():
    """A -> (archived B) -> live C: B still forms a parent link, so C IS A's descendant.

    If the descendant walk skipped archived folders, moving A under C would be allowed and would
    create a real cycle through the archived node.
    """
    tree_with_archived_middle = [
        _folder(_ROOT, "root"),
        _folder(_CHILD, "child", parent=_ROOT, deleted_at=datetime.now(timezone.utc)),
        _folder(_GRANDCHILD, "grandchild", parent=_CHILD),
    ]
    svc = _service([
        _Result(),                                      # advisory lock
        _Result(value=_folder(_ROOT, "root")),          # _get(root)
        _Result(rows=tree_with_archived_middle),        # descendant walk (must include archived)
    ])
    with pytest.raises(FolderConflictError):
        await svc.update_folder(_ORG, _ROOT, parent_id=_GRANDCHILD, reparent=True)
    assert svc.db.commits == 0


async def test_move_into_own_descendant_is_rejected():
    svc = _service([
        _Result(),                                        # advisory lock
        _Result(value=_folder(_GRANDCHILD, "grandchild")),  # target lookup
        _Result(value=_folder(_ROOT, "root")),            # moved folder lookup
        _Result(rows=_TREE),                              # descendant walk
    ])
    with pytest.raises(FolderConflictError):
        await svc.move_items(_ORG, [], [_ROOT], target_folder_id=_GRANDCHILD)
    assert svc.db.commits == 0


# ------------------------------------------------------------------ path materialization

def test_path_is_materialized_from_parent_chain():
    svc = FolderService.__new__(FolderService)
    by_id = {f.id: f for f in _TREE}
    assert svc._materialize_path(by_id[_GRANDCHILD], by_id) == "root/child/grandchild"
    assert svc._materialize_path(by_id[_CHILD], by_id) == "root/child"
    assert svc._materialize_path(by_id[_ROOT], by_id) == "root"


def test_path_walk_survives_a_corrupted_parent_ring():
    """Defensive: a pre-existing cycle in data must not hang the read path."""
    a_id, b_id = uuid.uuid4(), uuid.uuid4()
    a = _folder(a_id, "a", parent=b_id)
    b = _folder(b_id, "b", parent=a_id)  # ring
    svc = FolderService.__new__(FolderService)
    path = svc._materialize_path(a, {a_id: a, b_id: b})
    assert path.count("/") <= 1  # terminated, did not loop forever


# ------------------------------------------------------------------ cascade + accounting

async def test_archive_cascades_to_descendants_and_files():
    svc = _service([
        _Result(),                              # advisory lock
        _Result(value=_folder(_ROOT, "root")),  # _get(root)
        _Result(rows=_TREE),                    # descendant walk
        _Result(rowcount=5),                    # UPDATE files
        _Result(rowcount=3),                    # UPDATE folders
    ])
    counts = await svc.archive_folder(_ORG, _ROOT)
    assert counts == {"folders": 3, "files": 5}


async def test_archive_never_touches_the_storage_counter():
    """Soft-delete must not credit: bytes return only via the retention sweep."""
    svc = _service([
        _Result(), _Result(value=_folder(_ROOT, "root")), _Result(rows=_TREE),
        _Result(rowcount=1), _Result(rowcount=1),
    ])
    await svc.archive_folder(_ORG, _ROOT)
    # The only UPDATEs are against the file/folder tables — never `organizations`.
    assert svc.db.log.count("update") == 2


async def test_missing_folder_raises_not_found():
    svc = _service([_Result(), _Result(value=None)])
    with pytest.raises(OrgFileNotFoundError):
        await svc.archive_folder(_ORG, _ROOT)


# ------------------------------------------------------------------ lock discipline

async def test_commit_happens_after_the_advisory_lock_block():
    """Transaction-scoped lock: the COMMIT releases it, so it must come after the work — once."""
    svc = _service([
        _Result(), _Result(value=_folder(_ROOT, "root")), _Result(rows=_TREE),
        _Result(rowcount=1), _Result(rowcount=1),
    ])
    await svc.archive_folder(_ORG, _ROOT)
    log = svc.db.log
    assert log[0] == "advisory_lock", "the lock must be taken before any tree work"
    assert log[-1] == "commit", "the commit must be last (it releases the lock)"
    assert svc.db.commits == 1, "exactly one commit — never commit inside the lock and continue"
