from datetime import timedelta
import pytest

import clock
from services import ServiceError
from services.booking import book_slot
from services.sessions import cancel_booking
from services.wallet import get_balance, get_wallet_data
from tests.conftest import get_member_id


def test_scenario_7_cancel_5h_before_full_refund_and_slot_reopens(conn):
    aarav_id = get_member_id(conn, "Aarav")
    booking = conn.execute(
        """
        SELECT b.id, b.slot_id, b.cost_paid
        FROM bookings b
        JOIN offers o ON o.id = b.offer_id
        WHERE b.learner_id = ? AND o.title = 'Guitar Chords in One Hour' AND b.status = 'Booked';
        """,
        (aarav_id,),
    ).fetchone()
    assert booking["cost_paid"] == 3
    before_bal = get_balance(conn, aarav_id)

    res = cancel_booking(conn, aarav_id, booking["id"])
    assert res["refund_amount"] == 3
    assert res["forfeited"] == 0
    assert get_balance(conn, aarav_id) == before_bal + 3

    # Freed slot can now be booked by another learner (e.g. Sana)
    sana_id = get_member_id(conn, "Sana")
    rebooked = book_slot(conn, sana_id, booking["slot_id"])
    assert rebooked["cost_paid"] == 3


def test_scenario_8_cancel_1h_before_50_percent_floor_refund(conn):
    # Book a 3-credit session starting in 1 hour, then cancel
    sana_id = get_member_id(conn, "Sana")
    offer = conn.execute(
        "SELECT id FROM offers WHERE title = 'Guitar Chords in One Hour';"
    ).fetchone()
    start_1h = clock.now_utc() + timedelta(hours=1)
    end_1h = start_1h + timedelta(minutes=60)
    cur = conn.execute(
        "INSERT INTO slots (offer_id, start_utc, end_utc) VALUES (?, ?, ?);",
        (offer["id"], clock.to_iso(start_1h), clock.to_iso(end_1h)),
    )
    booked = book_slot(conn, sana_id, cur.lastrowid)
    assert booked["new_balance"] == 7

    res = cancel_booking(conn, sana_id, booked["booking_id"])
    assert res["refund_amount"] == 1  # floor(3 * 0.5)
    assert res["forfeited"] == 2
    assert get_balance(conn, sana_id) == 8


def test_exact_2h_boundary_gives_full_refund(conn):
    sana_id = get_member_id(conn, "Sana")
    offer = conn.execute(
        "SELECT id FROM offers WHERE title = 'Python for Absolute Beginners';"
    ).fetchone()
    start_2h = clock.now_utc() + timedelta(hours=2)
    cur = conn.execute(
        "INSERT INTO slots (offer_id, start_utc, end_utc) VALUES (?, ?, ?);",
        (offer["id"], clock.to_iso(start_2h), clock.to_iso(start_2h + timedelta(minutes=60))),
    )
    booked = book_slot(conn, sana_id, cur.lastrowid)
    res = cancel_booking(conn, sana_id, booked["booking_id"])
    assert res["refund_amount"] == 3


def test_cost_1_late_cancel_writes_zero_refund_ledger_entry(conn):
    sana_id = get_member_id(conn, "Sana")
    offer = conn.execute(
        "SELECT id FROM offers WHERE title = 'Git and GitHub Basics';"
    ).fetchone()
    start_30m = clock.now_utc() + timedelta(minutes=30)
    cur = conn.execute(
        "INSERT INTO slots (offer_id, start_utc, end_utc) VALUES (?, ?, ?);",
        (offer["id"], clock.to_iso(start_30m), clock.to_iso(start_30m + timedelta(minutes=30))),
    )
    booked = book_slot(conn, sana_id, cur.lastrowid)
    res = cancel_booking(conn, sana_id, booked["booking_id"])
    assert res["refund_amount"] == 0
    assert res["forfeited"] == 1

    wallet = get_wallet_data(conn, sana_id)
    latest = wallet["entries"][0]
    assert latest["entry_type"] == "REFUND"
    assert latest["amount"] == 0
    assert latest["note"] == "No refund: late cancellation"


def test_scenario_9_cancel_completed_session_blocked(conn):
    aarav_id = get_member_id(conn, "Aarav")
    completed = conn.execute(
        "SELECT id FROM bookings WHERE learner_id = ? AND status = 'Completed' LIMIT 1;",
        (aarav_id,),
    ).fetchone()

    with pytest.raises(ServiceError, match="Completed sessions can't be cancelled."):
        cancel_booking(conn, aarav_id, completed["id"])
