import asyncio
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from scheduler import (
    BackgroundScheduler,
    JOB_SCHEDULES,
    latest_due_slot,
    next_slot,
    slot_run_id,
)


class FakeCursor:
    def __init__(self, documents):
        self.documents = documents
        self.order = None

    def sort(self, key, direction=1):
        self.order = (key, direction)
        return self

    async def to_list(self, length=None):
        documents = list(self.documents)
        if self.order:
            key, direction = self.order
            documents.sort(
                key=lambda item: item.get(key, ""),
                reverse=direction < 0,
            )
        return documents[:length] if length else documents


class FakeCollection:
    def __init__(self):
        self.documents = {}

    @staticmethod
    def _matches(document, query):
        for key, expected in (query or {}).items():
            if key == "$or":
                matched = any(
                    FakeCollection._matches(document, clause)
                    for clause in expected
                )
                if not matched:
                    return False
                continue
            actual = document.get(key)
            if isinstance(expected, dict):
                for operator, value in expected.items():
                    if operator == "$lte" and (
                        actual is None or actual > value
                    ):
                        return False
                    if operator == "$in" and actual not in value:
                        return False
                    if operator == "$exists" and (actual is not None) != value:
                        return False
                continue
            if actual != expected:
                return False
        return True

    async def find_one(self, query=None, projection=None):
        for document in self.documents.values():
            if self._matches(document, query):
                return dict(document)
        return None

    def find(self, query=None, projection=None):
        return FakeCursor([
            dict(document) for document in self.documents.values()
            if self._matches(document, query)
        ])

    async def insert_one(self, document):
        identity = document.get("_id") or document["id"]
        if identity in self.documents:
            raise IntegrityError(
                "duplicate key",
                {},
                RuntimeError("duplicate key"),
            )
        self.documents[identity] = dict(document)

    async def update_one(self, query, changes):
        for document in self.documents.values():
            if self._matches(document, query):
                document.update(changes.get("$set", {}))
                return

    async def find_one_and_update(self, query, changes):
        for document in self.documents.values():
            if self._matches(document, query):
                previous = dict(document)
                document.update(changes.get("$set", {}))
                return previous
        return None


def _handlers(handler):
    return {job.name: handler for job in JOB_SCHEDULES}


def _run(coroutine):
    return asyncio.run(coroutine)


@pytest.mark.parametrize(
    "schedule_name, now, expected",
    [
        (
            "recurring-invoices",
            datetime(2026, 5, 1, 5, 59, tzinfo=timezone.utc),
            "2026-04-30",
        ),
        (
            "recurring-invoices",
            datetime(2026, 5, 1, 6, 0, tzinfo=timezone.utc),
            "2026-05-01",
        ),
        (
            "customer-statements",
            datetime(2026, 5, 1, 5, 59, tzinfo=timezone.utc),
            "2026-04-01",
        ),
        (
            "customer-statements",
            datetime(2026, 5, 1, 6, 0, tzinfo=timezone.utc),
            "2026-05-01",
        ),
    ],
)
def test_latest_due_slot_uses_south_africa_time(schedule_name, now, expected):
    schedule = next(job for job in JOB_SCHEDULES if job.name == schedule_name)
    assert latest_due_slot(schedule, now).date().isoformat() == expected


def test_run_id_matches_legacy_webhook_id_format():
    schedule = JOB_SCHEDULES[0]
    slot = latest_due_slot(
        schedule,
        datetime(2026, 5, 1, 6, 0, tzinfo=timezone.utc),
    )
    expected = "recurring-invoices-20260501T0600"
    assert slot_run_id(schedule.name, slot) == expected


def test_monthly_next_slot_handles_year_boundary():
    schedule = next(
        job for job in JOB_SCHEDULES if job.name == "customer-statements"
    )
    slot = datetime(2026, 12, 1, 8, 0, tzinfo=latest_due_slot(
        schedule, datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
    ).tzinfo)
    assert next_slot(schedule, slot).date().isoformat() == "2027-01-01"


def test_enqueue_claims_a_run_once_and_records_success():
    async def scenario():
        collection = FakeCollection()
        calls = []

        async def handler(scheduled_for):
            calls.append(scheduled_for)
            return {"generated": 2, "failure_count": 0}

        scheduler = BackgroundScheduler(collection)
        scheduler.configure(_handlers(handler))
        slot = latest_due_slot(
            JOB_SCHEDULES[0],
            datetime(2026, 5, 1, 6, 0, tzinfo=timezone.utc),
        )
        run_id = slot_run_id("recurring-invoices", slot)

        assert await scheduler.enqueue("recurring-invoices", run_id, slot)
        assert not await scheduler.enqueue("recurring-invoices", run_id, slot)
        await asyncio.gather(*scheduler._active_tasks)

        record = await collection.find_one({"run_id": run_id})
        assert len(calls) == 1
        assert record["status"] == "succeeded"
        assert record["result"]["generated"] == 2

    _run(scenario())


def test_failed_job_is_recorded_and_email_retry_requires_confirmation():
    async def scenario():
        collection = FakeCollection()

        async def handler(_scheduled_for):
            raise RuntimeError("provider unavailable")

        scheduler = BackgroundScheduler(collection)
        scheduler.configure(_handlers(handler))
        slot = latest_due_slot(
            JOB_SCHEDULES[3],
            datetime(2026, 5, 1, 7, 0, tzinfo=timezone.utc),
        )
        run_id = slot_run_id("payment-reminders", slot)
        await scheduler.enqueue("payment-reminders", run_id, slot)
        await asyncio.gather(*scheduler._active_tasks)

        failed = await collection.find_one({"run_id": run_id})
        assert failed["status"] == "failed"
        assert "provider unavailable" in failed["error"]
        with pytest.raises(ValueError, match="can resend"):
            await scheduler.retry(run_id, confirm_partial_effects=True)
        with pytest.raises(ValueError, match="Inspect the previous run"):
            await scheduler.retry(run_id)

        retried = await scheduler.retry(
            run_id,
            confirm_partial_effects=True,
            confirm_duplicate_emails=True,
        )
        assert retried["queued"]
        await asyncio.gather(*scheduler._active_tasks)
        retried_record = await collection.find_one(
            {"run_id": retried["run_id"]}
        )
        assert retried_record["status"] == "failed"

    _run(scenario())


def test_scheduler_lease_allows_only_one_active_owner():
    async def scenario():
        collection = FakeCollection()
        first = BackgroundScheduler(collection)
        second = BackgroundScheduler(collection)

        assert await first._acquire_lease()
        assert not await second._acquire_lease()

    _run(scenario())


def test_stale_running_job_is_failed_for_super_admin_recovery():
    async def scenario():
        collection = FakeCollection()
        scheduler = BackgroundScheduler(collection)
        scheduler.configure(_handlers(lambda _scheduled_for: None))
        stale = datetime.now(timezone.utc).timestamp() - 120
        run_id = "recurring-invoices-20260501T0600"
        collection.documents[run_id] = {
            "_id": run_id,
            "run_id": run_id,
            "job": "recurring-invoices",
            "status": "running",
            "started_epoch": stale,
            "heartbeat_epoch": stale,
        }

        assert await scheduler._fail_stale_run(
            collection.documents[run_id]
        )
        failed = await collection.find_one({"run_id": run_id})
        assert failed["status"] == "failed"
        assert "Inspect partial effects" in failed["error"]

    _run(scenario())


def test_monthly_dispatch_catches_up_the_first_missed_month():
    async def scenario():
        collection = FakeCollection()
        observed_slots = []

        async def handler(scheduled_for):
            observed_slots.append(scheduled_for.date().isoformat())
            return {"sent": 1}

        scheduler = BackgroundScheduler(collection)
        scheduler.configure(_handlers(handler))
        schedule = next(
            job for job in JOB_SCHEDULES
            if job.name == "customer-statements"
        )
        previous = datetime(
            2026,
            2,
            1,
            8,
            0,
            tzinfo=latest_due_slot(
                schedule,
                datetime(2026, 2, 1, 6, 0, tzinfo=timezone.utc),
            ).tzinfo,
        )
        run_id = slot_run_id("customer-statements", previous)
        collection.documents[run_id] = {
            "_id": run_id,
            "run_id": run_id,
            "job": "customer-statements",
            "status": "succeeded",
            "scheduled_for": previous.isoformat(),
        }

        latest = datetime(2026, 5, 1, 8, 0, tzinfo=previous.tzinfo)
        await scheduler._dispatch_monthly(schedule, latest)
        await asyncio.gather(*scheduler._active_tasks)

        assert observed_slots == ["2026-03-01"]

    _run(scenario())
