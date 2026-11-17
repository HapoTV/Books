from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

import pytest
from bson import ObjectId

from import_mongodb_dump import _json_safe, read_archive


def test_json_safe_converts_extended_mongodb_values():
    value = {
        "_id": ObjectId("64b000000000000000000001"),
        "created_at": datetime(2026, 11, 11, tzinfo=timezone.utc),
        "items": [{"id": ObjectId("64b000000000000000000002")}],
    }

    result = _json_safe(value)

    assert result["_id"] == "64b000000000000000000001"
    assert result["created_at"] == "2026-11-11T00:00:00+00:00"
    assert result["items"][0]["id"] == "64b000000000000000000002"


def test_read_archive_extracts_records_without_mutating_the_archive(tmp_path):
    path = tmp_path / "dump.zip"
    record = '[{"_id":{"$oid":"64b000000000000000000001"},"id":"record-1","name":"Example"}]'
    with ZipFile(path, "w") as archive:
        archive.writestr("contacts.json", record)

    result = read_archive(path)

    assert result["contacts"] == [
        {
            "doc_id": "64b000000000000000000001",
            "data": {"_id": "64b000000000000000000001", "id": "record-1", "name": "Example"},
        }
    ]
    assert path.is_file()
    assert len(result) == 1


def test_read_archive_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "duplicate.zip"
    record = '[{"_id":{"$oid":"64b000000000000000000001"}},{"_id":{"$oid":"64b000000000000000000001"}}]'
    with ZipFile(path, "w") as archive:
        archive.writestr("contacts.json", record)

    with pytest.raises(ValueError, match="duplicate record IDs"):
        read_archive(path)


def test_read_archive_rejects_unrecognized_collection(tmp_path):
    path = tmp_path / "unknown.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("unknown_collection.json", "[]")

    with pytest.raises(ValueError, match="unrecognized collection"):
        read_archive(path)
