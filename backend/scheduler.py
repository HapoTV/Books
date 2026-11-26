import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError


logger = logging.getLogger("hapo.scheduler")
SOUTH_AFRICA = ZoneInfo("Africa/Johannesburg")
LEASE_ID = "hapo-background-scheduler-lease"
LEASE_SECONDS = 60
POLL_SECONDS = 20
RUN_HEARTBEAT_SECONDS = 20
RUN_STALE_SECONDS = 90
MAX_MONTHLY_CATCHUP = 12


@dataclass(frozen=True)
class JobSchedule:
    name: str
    hour: int
    minute: int
    day_of_month: int = 0
    sends_email: bool = False


JOB_SCHEDULES = (
    JobSchedule("recurring-invoices", 8, 0),
    JobSchedule("recurring-bills", 8, 0),
    JobSchedule("asset-depreciation", 8, 0),
    JobSchedule("payment-reminders", 9, 0, sends_email=True),
    JobSchedule("customer-statements", 8, 0, day_of_month=1, sends_email=True),
)


def latest_due_slot(schedule, now):
    local_now = now.astimezone(SOUTH_AFRICA)
    if schedule.day_of_month:
        candidate = datetime.combine(
            local_now.date().replace(day=1),
            time(schedule.hour, schedule.minute),
            tzinfo=SOUTH_AFRICA,
        )
        if candidate > local_now:
            previous_month = candidate.date() - timedelta(days=1)
            candidate = candidate.replace(
                year=previous_month.year,
                month=previous_month.month,
                day=schedule.day_of_month,
            )
        return candidate

    candidate = datetime.combine(
        local_now.date(),
        time(schedule.hour, schedule.minute),
        tzinfo=SOUTH_AFRICA,
    )
    if candidate > local_now:
        candidate -= timedelta(days=1)
    return candidate


def next_slot(schedule, slot):
    if not schedule.day_of_month:
        return slot + timedelta(days=1)
    next_month = (
        slot.date().replace(day=28) + timedelta(days=4)
    ).replace(day=1)
    return datetime.combine(
        next_month,
        time(schedule.hour, schedule.minute),
        tzinfo=SOUTH_AFRICA,
    )


def slot_run_id(job_name, slot):
    utc_slot = slot.astimezone(timezone.utc)
    return f"{job_name}-{utc_slot:%Y%m%dT%H%M}"


class BackgroundScheduler:
    def __init__(self, cron_runs, enabled=False):
        self.cron_runs = cron_runs
        self.enabled = enabled
        self.schedules = {job.name: job for job in JOB_SCHEDULES}
        self.handlers = {}
        self.owner_id = uuid.uuid4().hex
        self._stop = None
        self._task = None
        self._active_tasks = set()

    def configure(self, handlers):
        missing = set(self.schedules) - set(handlers)
        if missing:
            names = ", ".join(sorted(missing))
            raise ValueError(f"Missing scheduled-job handlers: {names}")
        self.handlers = {name: handlers[name] for name in self.schedules}

    async def start(self):
        if not self.enabled or self._task is not None:
            return
        if not self.handlers:
            raise RuntimeError(
                "Scheduled-job handlers have not been configured"
            )
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(
            self._run_loop(),
            name="hapo-background-scheduler",
        )
        logger.info("Hapo background scheduler started")

    async def stop(self):
        if self._task is None:
            return
        self._stop.set()
        await self._task
        if self._active_tasks:
            _done, pending = await asyncio.wait(self._active_tasks, timeout=90)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        await self._release_lease()
        self._task = None
        self._stop = None
        logger.info("Hapo background scheduler stopped")

    async def enqueue(
        self,
        job_name,
        run_id,
        scheduled_for,
        parent_run_id=None,
        attempt=1,
    ):
        if job_name not in self.schedules:
            raise ValueError(f"Unknown scheduled job: {job_name}")
        if job_name not in self.handlers:
            raise RuntimeError(
                "Scheduled-job handlers have not been configured"
            )

        existing = await self.cron_runs.find_one({"run_id": run_id})
        if existing:
            if existing.get("status") == "queued":
                return await self._recover_queued_run(existing)
            if existing.get("status") == "running":
                return await self._fail_stale_run(existing)
            return False

        created = datetime.now(timezone.utc)
        record = {
            "_id": run_id,
            "run_id": run_id,
            "job": job_name,
            "status": "queued",
            "attempt": attempt,
            "scheduled_for": scheduled_for.isoformat(),
            "created_at": created.isoformat(),
            "created_epoch": created.timestamp(),
            "worker_id": self.owner_id,
        }
        if parent_run_id:
            record["parent_run_id"] = parent_run_id
        try:
            await self.cron_runs.insert_one(record)
        except IntegrityError:
            if await self.cron_runs.find_one({"run_id": run_id}):
                return False
            raise

        task = asyncio.create_task(
            self._execute(run_id, job_name, scheduled_for),
            name=f"hapo-job-{job_name}",
        )
        self._active_tasks.add(task)
        task.add_done_callback(self._task_done)
        return True

    async def history(self, limit=100):
        return await self.cron_runs.find(
            {"job": {"$in": list(self.schedules)}},
            {"_id": 0},
        ).sort("created_at", -1).to_list(limit)

    async def retry(
        self,
        run_id,
        confirm_partial_effects=False,
        confirm_duplicate_emails=False,
    ):
        previous = await self.cron_runs.find_one({"run_id": run_id})
        if not previous or previous.get("job") not in self.schedules:
            return None
        if previous.get("status") not in ("failed", "completed_with_errors"):
            return None
        if not confirm_partial_effects:
            raise ValueError(
                "Inspect the previous run's effects and confirm before "
                "retrying."
            )
        schedule = self.schedules[previous["job"]]
        if schedule.sends_email and not confirm_duplicate_emails:
            raise ValueError(
                "Email jobs can resend messages. Confirm delivery was checked."
            )
        if not previous.get("scheduled_for"):
            return None
        scheduled_for = datetime.fromisoformat(previous["scheduled_for"])
        retry_id = f"{run_id}:retry:{uuid.uuid4().hex}"
        queued = await self.enqueue(
            previous["job"],
            retry_id,
            scheduled_for,
            parent_run_id=run_id,
            attempt=previous.get("attempt", 1) + 1,
        )
        return {"run_id": retry_id, "queued": queued}

    def _task_done(self, task):
        self._active_tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error:
            logger.error(
                "Scheduled-job task exited unexpectedly",
                exc_info=(type(error), error, error.__traceback__),
            )

    async def _recover_queued_run(self, record):
        created_epoch = record.get("created_epoch")
        stale_before = datetime.now(timezone.utc).timestamp() - LEASE_SECONDS
        if not created_epoch or created_epoch > stale_before:
            return False
        started = datetime.now(timezone.utc)
        claimed = await self.cron_runs.find_one_and_update(
            {"run_id": record["run_id"], "status": "queued",
             "created_epoch": {"$lte": started.timestamp() - LEASE_SECONDS}},
            {"$set": {"status": "running", "started_at": started.isoformat()}},
        )
        if not claimed:
            return False
        scheduled_for = datetime.fromisoformat(record["scheduled_for"])
        task = asyncio.create_task(
            self._execute(record["run_id"], record["job"], scheduled_for),
            name=f"hapo-job-{record['job']}-recovered",
        )
        self._active_tasks.add(task)
        task.add_done_callback(self._task_done)
        return True

    async def _fail_stale_run(self, record):
        heartbeat = (
            record.get("heartbeat_epoch") or record.get("started_epoch")
        )
        stale_before = (
            datetime.now(timezone.utc).timestamp() - RUN_STALE_SECONDS
        )
        if not heartbeat or heartbeat > stale_before:
            return False
        now = datetime.now(timezone.utc)
        failed = await self.cron_runs.find_one_and_update(
            {
                "run_id": record["run_id"],
                "status": "running",
                "$or": [
                    {"heartbeat_epoch": {"$lte": stale_before}},
                    {
                        "heartbeat_epoch": {"$exists": False},
                        "started_epoch": {"$lte": stale_before},
                    },
                ],
            },
            {"$set": {
                "status": "failed",
                "error": (
                    "Scheduler worker heartbeat expired. Inspect partial "
                    "effects before retrying."
                ),
                "completed_at": now.isoformat(),
            }},
        )
        return failed is not None

    async def _execute(self, run_id, job_name, scheduled_for):
        started = datetime.now(timezone.utc)
        await self.cron_runs.update_one(
            {"run_id": run_id},
            {"$set": {
                "status": "running",
                "worker_id": self.owner_id,
                "started_at": started.isoformat(),
                "started_epoch": started.timestamp(),
                "heartbeat_epoch": started.timestamp(),
            }},
        )
        heartbeat_stop = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._heartbeat(run_id, heartbeat_stop),
            name=f"hapo-job-heartbeat-{job_name}",
        )
        try:
            result = await self.handlers[job_name](scheduled_for)
            result = result if isinstance(result, dict) else {"value": result}
            failure_count = int(result.get("failure_count", 0))
            status = "completed_with_errors" if failure_count else "succeeded"
            completed = datetime.now(timezone.utc)
            await self.cron_runs.update_one(
                {
                    "run_id": run_id,
                    "status": "running",
                    "worker_id": self.owner_id,
                },
                {"$set": {
                    "status": status,
                    "result": result,
                    "failure_count": failure_count,
                    "completed_at": completed.isoformat(),
                    "duration_seconds": (completed - started).total_seconds(),
                }},
            )
        except asyncio.CancelledError:
            await self.cron_runs.update_one(
                {
                    "run_id": run_id,
                    "status": "running",
                    "worker_id": self.owner_id,
                },
                {"$set": {
                    "status": "failed",
                    "error": "Job cancelled during backend shutdown",
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                }},
            )
            raise
        except Exception as exc:
            logger.exception(
                "Scheduled job %s failed (run %s)",
                job_name,
                run_id,
            )
            completed = datetime.now(timezone.utc)
            await self.cron_runs.update_one(
                {
                    "run_id": run_id,
                    "status": "running",
                    "worker_id": self.owner_id,
                },
                {"$set": {
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {str(exc)[:500]}",
                    "completed_at": completed.isoformat(),
                    "duration_seconds": (completed - started).total_seconds(),
                }},
            )
        finally:
            heartbeat_stop.set()
            await heartbeat

    async def _heartbeat(self, run_id, stop):
        while not stop.is_set():
            try:
                await asyncio.wait_for(
                    stop.wait(),
                    timeout=RUN_HEARTBEAT_SECONDS,
                )
            except asyncio.TimeoutError:
                await self.cron_runs.update_one(
                    {"run_id": run_id, "status": "running",
                     "worker_id": self.owner_id},
                    {"$set": {
                        "heartbeat_epoch": (
                            datetime.now(timezone.utc).timestamp()
                        ),
                    }},
                )

    async def _run_loop(self):
        while not self._stop.is_set():
            try:
                if await self._acquire_lease():
                    await self._dispatch_due_jobs()
            except Exception:
                logger.exception("Background scheduler iteration failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=POLL_SECONDS)
            except asyncio.TimeoutError:
                pass

    async def _dispatch_due_jobs(self):
        now = datetime.now(timezone.utc)
        for schedule in self.schedules.values():
            latest = latest_due_slot(schedule, now)
            if schedule.day_of_month:
                await self._dispatch_monthly(schedule, latest)
                continue
            await self.enqueue(
                schedule.name,
                slot_run_id(schedule.name, latest),
                latest,
            )

    async def _dispatch_monthly(self, schedule, latest):
        history = await self.cron_runs.find(
            {"job": schedule.name},
            {"_id": 0},
        ).sort("scheduled_for", -1).to_list(1000)
        completed_slots = [
            datetime.fromisoformat(run["scheduled_for"])
            for run in history
            if run.get("status") == "succeeded" and run.get("scheduled_for")
        ]
        if not completed_slots:
            slots = [latest]
        else:
            slot = next_slot(schedule, max(completed_slots))
            slots = []
            while slot <= latest and len(slots) < MAX_MONTHLY_CATCHUP:
                slots.append(slot)
                slot = next_slot(schedule, slot)
            if slot <= latest:
                logger.error(
                    "Monthly catch-up limit reached for %s",
                    schedule.name,
                )
        if slots:
            slot = slots[0]
            await self.enqueue(
                schedule.name,
                slot_run_id(schedule.name, slot),
                slot,
            )

    async def _acquire_lease(self):
        now = datetime.now(timezone.utc).timestamp()
        try:
            await self.cron_runs.insert_one({
                "_id": LEASE_ID,
                "kind": "scheduler_lease",
                "owner": "",
                "expires_epoch": 0,
            })
        except IntegrityError:
            pass
        previous = await self.cron_runs.find_one_and_update(
            {
                "_id": LEASE_ID,
                "$or": [
                    {"owner": self.owner_id},
                    {"expires_epoch": {"$lte": now}},
                ],
            },
            {"$set": {
                "owner": self.owner_id,
                "expires_epoch": now + LEASE_SECONDS,
            }},
        )
        return previous is not None

    async def _release_lease(self):
        await self.cron_runs.find_one_and_update(
            {"_id": LEASE_ID, "owner": self.owner_id},
            {"$set": {"expires_epoch": 0, "owner": ""}},
        )
