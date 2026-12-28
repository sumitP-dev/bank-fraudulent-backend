"""python -m app.agent.worker

Looks for open alerts and investigates them one by one, in its own process. Payment decisions
never wait for it: without it, or if the LLM fails, alerts simply stay open for a person.
"""

import logging
import time
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import Engine, and_, create_engine, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agent.investigator import investigate
from app.agent.llm import Llm, LlmError
from app.agent.ollama import Ollama
from app.agent.report import Report
from app.config import AgentSettings
from app.models import Alert, Investigation
from app.models.enums import AlertStatus, InvestigationStatus

logger = logging.getLogger("investigator")

POLL_SECONDS = 5
MAX_ATTEMPTS = 3
RETRY_FAILED_AFTER = timedelta(minutes=5)
# Longer than any investigation can take: 10 steps, each tried 3 times for 2 minutes.
# Still RUNNING after this means that the worker died.
GIVE_UP_AFTER = timedelta(minutes=65)
DAY = timedelta(hours=24)

RUNNING, COMPLETED, FAILED = (
    InvestigationStatus.RUNNING,
    InvestigationStatus.COMPLETED,
    InvestigationStatus.FAILED,
)


@dataclass(frozen=True)
class Job:
    investigation_id: str
    alert_id: str
    attempt: int


def make_engine(url) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=1,
        hide_parameters=True,
        connect_args={"connect_timeout": 5, "options": "-c statement_timeout=10000"},
    )


def reader_engine(settings: AgentSettings) -> Engine:
    engine = make_engine(settings.read_url)
    # A second lock on the door: the user has no write permission either.
    return engine.execution_options(postgresql_readonly=True)


def claim(db: Session, model: str, daily_limit: int) -> Job | None:
    """Take the newest open alert without a report, or an old failed one. None if there is none."""
    now = func.now()
    started = db.scalar(
        select(func.coalesce(func.sum(Investigation.attempts), 0)).where(
            Investigation.started_at > now - DAY
        )
    )
    if started >= daily_limit:
        return None

    waiting = (
        select(Alert.id)
        .outerjoin(Investigation, Investigation.alert_id == Alert.id)
        .where(Alert.status == AlertStatus.OPEN, Investigation.id.is_(None))
        .order_by(Alert.created_at.desc(), Alert.id)
        .limit(1)
    )
    returned = (Investigation.id, Investigation.alert_id, Investigation.attempts)
    row = None
    if alert_id := db.scalar(waiting):
        # If another worker was faster, nothing is inserted.
        row = db.execute(
            insert(Investigation)
            .values(alert_id=alert_id, status=RUNNING, model=model)
            .on_conflict_do_nothing()
            .returning(*returned)
        ).one_or_none()
    else:
        retry = (
            select(Investigation.id)
            .join(Alert, Investigation.alert_id == Alert.id)
            .where(
                Alert.status == AlertStatus.OPEN,
                Investigation.attempts < MAX_ATTEMPTS,
                or_(
                    and_(
                        Investigation.status == FAILED,
                        Investigation.started_at < now - RETRY_FAILED_AFTER,
                    ),
                    and_(
                        Investigation.status == RUNNING,
                        Investigation.started_at < now - GIVE_UP_AFTER,
                    ),
                ),
            )
            .limit(1)
            .with_for_update(of=Investigation, skip_locked=True)
        )
        row = db.execute(
            update(Investigation)
            .where(Investigation.id == retry.scalar_subquery())
            .values(
                status=RUNNING,
                attempts=Investigation.attempts + 1,
                started_at=now,
                model=model,
                failure=None,
            )
            .returning(*returned)
            .execution_options(synchronize_session=False)
        ).one_or_none()
    db.commit()
    return Job(*row) if row else None


def finish(db: Session, job: Job, report: Report | None, failure: str | None = None) -> None:
    values = (
        {
            "status": COMPLETED,
            "summary": report.summary,
            "timeline": report.timeline,
            "evidence_ids": report.evidence_ids,
            "recommendation": report.recommendation,
        }
        if report
        else {"status": FAILED, "failure": failure}
    )
    # Only our own attempt. A worker that was given up on must not overwrite a newer one.
    db.execute(
        update(Investigation)
        .where(
            Investigation.id == job.investigation_id,
            Investigation.status == RUNNING,
            Investigation.attempts == job.attempt,
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    db.commit()


def work_once(llm: Llm, reader: Engine, writer: Engine, daily_limit: int) -> bool:
    """Investigate one alert. False if there was nothing to do."""
    with Session(writer) as db:
        job = claim(db, llm.model, daily_limit)
    if job is None:
        return False
    report, failure = None, None
    try:
        report = investigate(llm, reader, job.alert_id)
    except LlmError as exc:
        failure = str(exc)
    except Exception as exc:
        # Whatever went wrong, the alert stays open and the worker goes on. Type only: messages
        # can hold customer data.
        failure = f"error_{type(exc).__name__}"[:64]
    with Session(writer) as db:
        finish(db, job, report, failure)
    logger.info("Alert %s: %s", job.alert_id, failure or "report saved")
    return True


def make_llm(settings: AgentSettings) -> Llm:
    if not settings.llm_model:
        raise SystemExit("Set LLM_MODEL in .env first")
    if settings.llm_provider == "ollama":
        return Ollama(settings.ollama_url, settings.llm_model)
    key = settings.anthropic_api_key.get_secret_value()
    if not key:
        raise SystemExit("Set ANTHROPIC_API_KEY in .env first, or LLM_PROVIDER=ollama")
    from app.agent.claude import Claude

    return Claude(key, settings.llm_model)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    settings = AgentSettings()
    llm = make_llm(settings)
    reader, writer = reader_engine(settings), make_engine(settings.write_url)
    logger.info(
        "Watching for alerts, at most %d a day, with %s", settings.agent_daily_limit, llm.model
    )
    while True:
        try:
            busy = work_once(llm, reader, writer, settings.agent_daily_limit)
        except SQLAlchemyError as exc:
            logger.error("Database problem: %s", type(exc).__name__)
            busy = False
        if not busy:
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
