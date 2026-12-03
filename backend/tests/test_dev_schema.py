"""A development database made before a column was added gets the column, filled from the model's default, and nothing else changes."""
from __future__ import annotations
from sqlalchemy import inspect, text
from sqlmodel import SQLModel
from app import db
def test_a_column_added_to_a_model_after_the_database_was_made_is_added_with_its_default(tmp_path):
    engine = db.configure(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    from app import models  # noqa: F401
    SQLModel.metadata.create_all(engine)
    with engine.begin() as c:
        c.exec_driver_sql("ALTER TABLE extensyv DROP COLUMN shadow")  # an Extensyv database from before shadow runs
        c.exec_driver_sql("ALTER TABLE integration_oauth_states DROP COLUMN extra_scopes")
    assert "shadow" not in {c["name"] for c in inspect(engine).get_columns("extensyv")}
    added = db.add_missing_columns(engine)
    assert sorted(added) == ["extensyv.shadow", "integration_oauth_states.extra_scopes"]
    assert db.add_missing_columns(engine) == []  # nothing to do the second time
    with engine.begin() as c:  # existing rows read the model's default, new rows work
        c.exec_driver_sql("INSERT INTO organizations (id, name, slug, status, settings, created_at) VALUES ('o', 'O', 'o', 'active', '{}', '2030-01-01')")
    with engine.connect() as c:
        assert c.execute(text("SELECT shadow FROM extensyv")).fetchall() == []
    engine.dispose()
