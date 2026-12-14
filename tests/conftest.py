from datetime import datetime, timezone
import os
import sys

import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import clock
import db
from seed import seed_database
from services.wallet import check_integrity


@pytest.fixture(autouse=True)
def reset_clock():
    fixed = datetime(2026, 12, 14, 9, 0, 0, tzinfo=timezone.utc)
    clock.set_clock(fixed)
    yield fixed
    clock.set_clock(None)


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "test_skillswap.db")


@pytest.fixture
def conn(db_path):
    db.init_db(db_path)
    connection = db.get_connection(db_path)
    with db.transaction(connection):
        seed_database(connection)
    yield connection
    report = check_integrity(connection)
    assert report["passed"], f"Integrity check failed: {report}"
    connection.close()


def get_member_id(conn, name_prefix: str) -> int:
    row = conn.execute(
        "SELECT id FROM members WHERE name LIKE ?;", (f"{name_prefix}%",)
    ).fetchone()
    assert row is not None, f"Member {name_prefix} not found"
    return row["id"]
