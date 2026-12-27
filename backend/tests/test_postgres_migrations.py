"""Opt-in migration tests run only in a temporary PostgreSQL schema."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url

POSTGRES_TEST_URL = os.getenv("KRIKBUZZ_TEST_POSTGRES_URL")
BACKEND_DIR = os.path.dirname(os.path.dirname(__file__))
pytestmark = pytest.mark.skipif(not POSTGRES_TEST_URL, reason="KRIKBUZZ_TEST_POSTGRES_URL is not set")


def _command(scoped_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment.update(
        DATABASE_URL=scoped_url,
        JWT_SECRET_KEY="migration-test-secret-key-with-at-least-32-chars",
        ADMIN_EMAIL="migration-admin@example.com",
    )
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _verify_ticket_schema(scoped_url: str) -> None:
    engine = create_engine(scoped_url)
    try:
        inspector = inspect(engine)
        assert "websocket_tickets" in inspector.get_table_names()
        columns = {column["name"] for column in inspector.get_columns("websocket_tickets")}
        assert {"token_hash", "user_id", "expires_at", "consumed_at", "created_at"} <= columns
        primary_key = inspector.get_pk_constraint("websocket_tickets")
        assert primary_key["constrained_columns"] == ["token_hash"]
        foreign_keys = inspector.get_foreign_keys("websocket_tickets")
        assert any(
            fk["constrained_columns"] == ["user_id"]
            and fk["referred_table"] == "users"
            and fk["referred_columns"] == ["id"]
            for fk in foreign_keys
        )
        indexes = {index["name"] for index in inspector.get_indexes("websocket_tickets")}
        assert {"ix_websocket_tickets_user_id", "ix_websocket_tickets_expires_at"} <= indexes
        assert {"prediction_markets", "predictions"} <= set(inspector.get_table_names())
        assert {"chat_messages", "chat_rate_limit_locks"} <= set(inspector.get_table_names())
        assert {"ai_commentary", "ai_commentary_cursors", "ai_rate_limit_locks"} <= set(inspector.get_table_names())
        commentary_constraints = inspector.get_unique_constraints("ai_commentary")
        assert any(
            constraint["name"] == "uq_ai_commentary_ball"
            and constraint["column_names"] == ["ball_id"]
            for constraint in commentary_constraints
        )
        assert {"process_heartbeats"} <= set(inspector.get_table_names())
        chat_columns = {column["name"] for column in inspector.get_columns("chat_messages")}
        assert {"id", "match_id", "user_id", "chat_seq", "content", "created_at", "moderation_status", "moderation_metadata"} <= chat_columns
        assert any(
            constraint["name"] == "uq_chat_messages_match_chat_seq"
            for constraint in inspector.get_unique_constraints("chat_messages")
        )
        market_columns = {column["name"] for column in inspector.get_columns("prediction_markets")}
        assert "opening_total_runs" in market_columns
        prediction_constraints = inspector.get_unique_constraints("predictions")
        assert any(
            constraint["name"] == "uq_prediction_user_match_innings_over"
            for constraint in prediction_constraints
        )
        market_indexes = {index["name"] for index in inspector.get_indexes("prediction_markets")}
        assert "ix_prediction_markets_match_status" in market_indexes
    finally:
        engine.dispose()


def _temporary_schema() -> tuple[str, str, object]:
    assert POSTGRES_TEST_URL
    schema = f"krikbuzz_migration_test_{uuid4().hex}"
    admin_engine = create_engine(POSTGRES_TEST_URL, pool_pre_ping=True)
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_url = make_url(POSTGRES_TEST_URL).update_query_dict({"options": f"-csearch_path={schema}"})
    return schema, scoped_url.render_as_string(hide_password=False), admin_engine


def _drop_schema(schema: str, admin_engine) -> None:
    with admin_engine.begin() as connection:
        connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    admin_engine.dispose()


def test_postgres_clean_database_migrates_to_ai_head() -> None:
    schema, scoped_url, admin_engine = _temporary_schema()
    try:
        upgraded = _command(scoped_url, "upgrade", "head")
        assert upgraded.returncode == 0, "Clean-schema Alembic upgrade failed"
        current = _command(scoped_url, "current")
        assert current.returncode == 0 and "20261224_0009" in current.stdout
        _verify_ticket_schema(scoped_url)
    finally:
        _drop_schema(schema, admin_engine)


def test_postgres_phase_seven_database_upgrades_ai_migration() -> None:
    schema, scoped_url, admin_engine = _temporary_schema()
    try:
        baseline = _command(scoped_url, "upgrade", "20261224_0006")
        assert baseline.returncode == 0, "Phase 1–7 baseline migration failed"
        current_before = _command(scoped_url, "current")
        assert current_before.returncode == 0 and "20261224_0006" in current_before.stdout

        upgraded = _command(scoped_url, "upgrade", "head")
        assert upgraded.returncode == 0, "Upgrade from the Phase 1–7 schema failed"
        current_after = _command(scoped_url, "current")
        assert current_after.returncode == 0 and "20261224_0009" in current_after.stdout
        _verify_ticket_schema(scoped_url)
    finally:
        _drop_schema(schema, admin_engine)


def test_postgres_phase_thirteen_migration_backfills_skipped_balls_and_deduplicates_jobs() -> None:
    from sqlalchemy.orm import sessionmaker

    from app.core.config import Settings
    from app.models.ai import Commentary, CommentaryCursor
    from app.models.match import Ball
    from app.services.commentary import process_one_commentary_job, scan_for_commentary_jobs
    from app.services.matches import initialize_demo_match
    from app.services.simulator import step_simulator

    schema, scoped_url, admin_engine = _temporary_schema()
    try:
        baseline = _command(scoped_url, "upgrade", "20261224_0008")
        assert baseline.returncode == 0, "Phase 1–12 baseline migration failed"
        engine = create_engine(scoped_url)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        with factory() as db:
            match = initialize_demo_match(db)
            first_ball = step_simulator(db, lambda _state: {"batter_runs": 0})
            second_ball = step_simulator(db, lambda _state: {"batter_runs": 1})
            assert first_ball is not None and second_ball is not None
            db.add(CommentaryCursor(match_id=match.id, last_ball_seq=second_ball.seq))
            db.add_all([
                Commentary(match_id=match.id, ball_id=second_ball.id, commentary_type="old_dot"),
                Commentary(match_id=match.id, ball_id=second_ball.id, commentary_type="old_priority"),
            ])
            db.commit()
        engine.dispose()

        upgraded = _command(scoped_url, "upgrade", "head")
        assert upgraded.returncode == 0, "Phase 13 migration failed"

        engine = create_engine(scoped_url)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        settings = Settings(
            database_url=scoped_url,
            jwt_secret_key="commentary-backfill-test-secret-at-least-32-chars",
            admin_email="commentary-backfill@example.com",
            ai_provider="none",
        )
        assert scan_for_commentary_jobs(factory, settings) == 1
        assert asyncio.run(process_one_commentary_job(factory, None, settings, worker_id="migration-backfill"))
        assert asyncio.run(process_one_commentary_job(factory, None, settings, worker_id="migration-deduplicate"))
        with factory() as db:
            commentary = db.scalars(select(Commentary).order_by(Commentary.commentary_seq)).all()
            balls = db.scalars(select(Ball).order_by(Ball.seq)).all()
            assert len(balls) == 2
            assert len(commentary) == 2
            assert {item.ball_id for item in commentary} == {item.id for item in balls}
            assert all(item.generation_status == "completed" for item in commentary)
            assert all(item.content for item in commentary)
        engine.dispose()
    finally:
        _drop_schema(schema, admin_engine)
