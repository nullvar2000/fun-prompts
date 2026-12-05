"""The migration runner and the invariants the schema is trusted to enforce."""

from __future__ import annotations

import sqlite3

import pytest

from app.storage.db import Database


def test_initial_migration_creates_every_table(db: Database) -> None:
    names = {
        row["name"]
        for row in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {
        "schema_version",
        "settings",
        "endpoints",
        "endpoint_tags",
        "models",
        "model_tags",
        "prompts",
        "builds",
        "build_versions",
        "tags",
        "build_tags",
        "jobs",
        "guard_log",
    } <= names


def test_migrations_are_recorded_and_idempotent(db: Database) -> None:
    assert db.version() == 5
    names = {row["name"] for row in db.query("SELECT name FROM schema_version")}
    assert names == {"init", "build_failures", "refine", "truncated_stage", "model_tags"}
    # A second boot must not re-run anything.
    assert db.migrate() == []
    assert db.version() == 5


def test_a_fresh_database_applies_every_migration_in_order(tmp_path) -> None:
    from app.storage.db import Database as Fresh

    fresh = Fresh(tmp_path / "fresh.db")
    assert fresh.migrate() == [1, 2, 3, 4, 5]
    assert fresh.migrate() == []


def test_foreign_keys_are_enforced(db: Database) -> None:
    assert db.query_one("PRAGMA foreign_keys")["foreign_keys"] == 1
    now = "2026-01-01T00:00:00+00:00"
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            """
            INSERT INTO builds (prompt_id, endpoint_id, model_row_id, status,
                                latest_version, hidden, created_at, updated_at)
            VALUES (9999, 9999, 9999, 'queued', 0, 0, ?, ?)
            """,
            (now, now),
        )


def test_status_columns_reject_values_the_domain_cannot_produce(db: Database) -> None:
    now = "2026-01-01T00:00:00+00:00"
    db.execute(
        """
        INSERT INTO prompts (slug, title, body, summary, source, parent_prompt_id,
                             hidden, created_at, updated_at)
        VALUES ('x', 'x', 'x', '', 'user', NULL, 0, ?, ?)
        """,
        (now, now),
    )
    prompt_id = int(db.query_one("SELECT id FROM prompts WHERE slug = 'x'")["id"])
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            """
            INSERT INTO builds (prompt_id, endpoint_id, model_row_id, status,
                                latest_version, hidden, created_at, updated_at)
            VALUES (?, 1, 1, 'totally-made-up', 0, 0, ?, ?)
            """,
            (prompt_id, now, now),
        )


def test_build_tags_name_the_model_source(db: Database) -> None:
    """The 0005 rebuild widened ``source``: the old values and the new one all
    fit, and anything else still bounces off the CHECK."""
    now = "2026-01-01T00:00:00+00:00"
    with db.transaction() as conn:
        endpoint_id = int(conn.execute(
            "INSERT INTO endpoints (name, base_url, created_at, updated_at) VALUES ('src-e', 'http://a', ?, ?)",
            (now, now),
        ).lastrowid)
        model_id = int(conn.execute(
            "INSERT INTO models (endpoint_id, model_id, discovered_at) VALUES (?, 'm', ?)",
            (endpoint_id, now),
        ).lastrowid)
        conn.execute("INSERT INTO model_tags (model_row_id, tag) VALUES (?, 'strong')", (model_id,))
        prompt_id = int(conn.execute(
            "INSERT INTO prompts (slug, title, body, source, created_at, updated_at)"
            " VALUES ('src-p', 's', 'b', 'user', ?, ?)",
            (now, now),
        ).lastrowid)
        build_id = int(conn.execute(
            "INSERT INTO builds (prompt_id, endpoint_id, model_row_id, status, created_at, updated_at)"
            " VALUES (?, ?, ?, 'published', ?, ?)",
            (prompt_id, endpoint_id, model_id, now, now),
        ).lastrowid)
        for source in ("endpoint", "model", "derived", "manual"):
            tag_id = int(conn.execute(f"INSERT INTO tags (name) VALUES ('{source}-tag')").lastrowid)
            conn.execute(
                "INSERT INTO build_tags (build_id, tag_id, source) VALUES (?, ?, ?)",
                (build_id, tag_id, source),
            )
        spare_tag_id = int(conn.execute("INSERT INTO tags (name) VALUES ('spare')").lastrowid)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO build_tags (build_id, tag_id, source) VALUES (?, ?, 'nonsense')",
            (build_id, spare_tag_id),
        )
    # And the model's tags cascade away when its row goes. (The build row has to
    # go first: it references its model with RESTRICT, on purpose.)
    db.execute("DELETE FROM builds WHERE id = ?", (build_id,))
    db.execute("DELETE FROM models WHERE id = ?", (model_id,))
    assert db.query("SELECT * FROM model_tags") == []


def test_wal_mode_is_enabled_for_concurrent_reads(tmp_path) -> None:
    database = Database(tmp_path / "wal.db")
    database.migrate()
    assert database.query_one("PRAGMA journal_mode")["journal_mode"] == "wal"


def test_transaction_rolls_back_on_error(db: Database) -> None:
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO prompts (slug, title, body, summary, source,
                                     parent_prompt_id, hidden, created_at, updated_at)
                VALUES ('rollback', 'r', 'b', '', 'user', NULL, 0, 'x', 'x')
                """
            )
            raise RuntimeError("boom")
    assert db.query_one("SELECT id FROM prompts WHERE slug = 'rollback'") is None
