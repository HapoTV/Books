"""Safely import a MongoDB Viewer JSON ZIP export into PostgreSQL."""

import argparse
import asyncio
import json
import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID
from zipfile import BadZipFile, ZipFile

from bson import Binary, ObjectId, Regex
from bson.decimal128 import Decimal128
from bson.json_util import loads
from dotenv import load_dotenv
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import create_async_engine

from database import COLLECTIONS, normalize_database_url, tables

load_dotenv(Path(__file__).resolve().parent / ".env")


def _json_safe(value):
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, Decimal128):
        return float(value.to_decimal())
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Binary):
        raise ValueError("Binary values are not supported in JSON collection exports.")
    if isinstance(value, Regex):
        raise ValueError("Regex values are not supported in JSON collection exports.")
    if isinstance(value, dict):
        if set(value) == {"$binary"} or set(value) == {"$regularExpression"}:
            raise ValueError("Extended JSON binary/regex values are not supported.")
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    return value


def read_archive(path: Path):
    if not path.is_file():
        raise FileNotFoundError(f"MongoDB dump ZIP not found: {path}")

    documents_by_collection = {}
    with ZipFile(path) as archive:
        for info in archive.infolist():
            if info.is_dir() or not info.filename.lower().endswith(".json"):
                continue
            name = Path(info.filename).name[:-5]
            if name not in COLLECTIONS:
                raise ValueError(f"Dump contains an unrecognized collection file: {Path(info.filename).name}")
            if name in documents_by_collection:
                raise ValueError(f"Dump contains duplicate files for collection '{name}'.")
            try:
                decoded = loads(archive.read(info).decode("utf-8"))
            except (UnicodeDecodeError, ValueError, TypeError) as exc:
                raise ValueError(f"Could not parse collection export '{name}.json'.") from exc
            if not isinstance(decoded, list):
                raise ValueError(f"Collection export '{name}.json' must contain a JSON array.")

            documents = []
            seen_ids = set()
            for index, value in enumerate(decoded, start=1):
                if not isinstance(value, dict):
                    raise ValueError(f"Collection '{name}' record {index} is not a JSON object.")
                document = _json_safe(value)
                identity = document.get("_id") or document.get("id")
                if identity is None:
                    raise ValueError(f"Collection '{name}' record {index} has no _id or id.")
                identity = str(identity)
                if identity in seen_ids:
                    raise ValueError(f"Collection '{name}' has duplicate record IDs.")
                seen_ids.add(identity)
                documents.append({"doc_id": identity, "data": document})
            documents_by_collection[name] = documents

    if not documents_by_collection:
        raise ValueError("The ZIP contains no recognized JSON collection exports.")
    return documents_by_collection


def _database_url():
    url = os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Set SUPABASE_DB_URL before importing the dump.")
    return normalize_database_url(url)


async def import_archive(path: Path, apply: bool, allow_missing: bool):
    documents = read_archive(path)
    missing = sorted(set(COLLECTIONS) - set(documents))
    if missing and not allow_missing:
        raise RuntimeError(
            "Dump is missing collection files: "
            + ", ".join(missing)
            + ". Confirm those collections are empty before using --allow-missing-collections."
        )

    engine = create_async_engine(
        _database_url(),
        pool_pre_ping=True,
        json_serializer=lambda value: json.dumps(value, default=str),
    )
    try:
        async with engine.connect() as connection:
            counts = {}
            for name in COLLECTIONS:
                count = (
                    await connection.execute(select(func.count()).select_from(tables[name]))
                ).scalar_one()
                counts[name] = count
            populated = [name for name, count in counts.items() if count]
            if populated:
                raise RuntimeError(
                    "Destination tables are not empty: "
                    + ", ".join(populated)
                    + ". Refusing to import."
                )

        report = {name: len(documents.get(name, [])) for name in COLLECTIONS}
        print("MongoDB ZIP export counts:")
        for name, count in report.items():
            if count:
                print(f"  {name}: {count}")
        print(f"  Total records: {sum(report.values())}")
        print(f"Collections with exports: {len(documents)} of {len(COLLECTIONS)}")
        if missing:
            print("Collections absent from ZIP:", ", ".join(missing))

        if not apply:
            print("Dry run only. No database rows were written.")
            return report

        async with engine.begin() as connection:
            for name in COLLECTIONS:
                rows = documents.get(name, [])
                for start in range(0, len(rows), 500):
                    await connection.execute(tables[name].insert(), rows[start:start + 500])
        print("Import committed. Source ZIP and MongoDB were not modified.")
        return report
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Path to the MongoDB Viewer JSON ZIP dump")
    parser.add_argument("--apply", action="store_true", help="Write the archive records after preflight")
    parser.add_argument(
        "--allow-missing-collections",
        action="store_true",
        help="Allow collections absent from the ZIP after confirming they have no required data",
    )
    args = parser.parse_args()
    try:
        asyncio.run(import_archive(args.archive, args.apply, args.allow_missing_collections))
    except (BadZipFile, FileNotFoundError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
