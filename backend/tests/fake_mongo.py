"""Minimal in-memory PyMongo-compatible fake DB for deterministic unit/route tests."""

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from pymongo.errors import DuplicateKeyError


def _norm_dt(val: Any) -> Any:
    if isinstance(val, datetime):
        return val.replace(tzinfo=timezone.utc) if val.tzinfo is None else val.astimezone(timezone.utc)
    return val


def _matches_expr(actual: Any, expr: Any) -> bool:
    if isinstance(expr, dict):
        a = _norm_dt(actual)
        for op, expected in expr.items():
            e = _norm_dt(expected)
            if op == "$gte" and not (a is not None and a >= e):
                return False
            if op == "$gt" and not (a is not None and a > e):
                return False
            if op == "$lte" and not (a is not None and a <= e):
                return False
            if op == "$lt" and not (a is not None and a < e):
                return False
            if op == "$in" and a not in expected:
                return False
        return True
    return _norm_dt(actual) == _norm_dt(expr)


def _matches_query(doc: dict[str, Any], query: dict[str, Any]) -> bool:
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches_query(doc, branch) for branch in expected):
                return False
        else:
            if not _matches_expr(doc.get(key), expected):
                return False
    return True


class FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = list(docs)

    def sort(self, field: str, direction: int) -> "FakeCursor":
        reverse = direction < 0
        self._docs.sort(key=lambda d: _norm_dt(d.get(field)), reverse=reverse)
        return self

    def skip(self, count: int) -> "FakeCursor":
        self._docs = self._docs[count:]
        return self

    def limit(self, count: int) -> "FakeCursor":
        self._docs = self._docs[:count]
        return self

    def __iter__(self):
        return iter(deepcopy(self._docs))


class FakeCollection:
    def __init__(self, name: str) -> None:
        self.name = name
        self.docs: list[dict[str, Any]] = []
        self.indexes: dict[str, dict[str, Any]] = {}

    def create_index(self, keys, **kwargs) -> str:
        name = kwargs.get("name") or "_".join(f"{k}_{d}" for k, d in keys)
        self.indexes[name] = {"keys": list(keys), **kwargs}
        return name

    def _check_unique(self, doc: dict[str, Any], exclude_idx: int | None = None) -> None:
        for meta in self.indexes.values():
            if not meta.get("unique"):
                continue
            key_fields = [k for k, _ in meta["keys"]]
            incoming = tuple(doc.get(f) for f in key_fields)
            for idx, existing in enumerate(self.docs):
                if exclude_idx is not None and idx == exclude_idx:
                    continue
                if tuple(existing.get(f) for f in key_fields) == incoming:
                    raise DuplicateKeyError(f"Duplicate key on index fields {key_fields}")

    def insert_one(self, doc: dict[str, Any]) -> None:
        copy_doc = deepcopy(doc)
        self._check_unique(copy_doc)
        self.docs.append(copy_doc)

    def replace_one(self, query: dict[str, Any], doc: dict[str, Any], upsert: bool = False) -> None:
        for idx, existing in enumerate(self.docs):
            if _matches_query(existing, query):
                copy_doc = deepcopy(doc)
                self._check_unique(copy_doc, exclude_idx=idx)
                self.docs[idx] = copy_doc
                return
        if upsert:
            self.insert_one(doc)

    def find_one(self, query: dict[str, Any]) -> dict[str, Any] | None:
        for doc in self.docs:
            if _matches_query(doc, query):
                return deepcopy(doc)
        return None

    def find(self, query: dict[str, Any], projection: dict[str, Any] | None = None) -> FakeCursor:
        matched = [d for d in self.docs if _matches_query(d, query)]
        if projection:
            include_fields = {k for k, v in projection.items() if v}
            exclude_fields = {k for k, v in projection.items() if not v}
            projected = []
            for d in matched:
                if include_fields:
                    row = {k: v for k, v in d.items() if k in include_fields or (k == "_id" and "_id" not in exclude_fields)}
                else:
                    row = {k: v for k, v in d.items() if k not in exclude_fields}
                projected.append(row)
            return FakeCursor(projected)
        return FakeCursor(matched)

    def count_documents(self, query: dict[str, Any]) -> int:
        return sum(1 for d in self.docs if _matches_query(d, query))


class FakeDatabase:
    def __init__(self) -> None:
        self._collections: dict[str, FakeCollection] = {}

    def __getitem__(self, name: str) -> FakeCollection:
        if name not in self._collections:
            self._collections[name] = FakeCollection(name)
        return self._collections[name]
