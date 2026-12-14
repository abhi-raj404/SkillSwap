from datetime import timedelta
import pytest

import clock
from services import ServiceError, ValidationError
from services.offers import create_offer, list_offers
from services.ratings import rate_booking
from services.sessions import cancel_booking, complete_booking
from services.wallet import get_balance, get_wallet_data
from tests.conftest import get_member_id


def test_scenario_10_complete_before_start_blocked(conn):
    rohan_id = get_member_id(conn, "Rohan")
    future_booking = conn.execute(
        "SELECT id FROM bookings WHERE mentor_id = ? AND status = 'Booked' LIMIT 1;",
        (rohan_id,),
    ).fetchone()

    with pytest.raises(ServiceError, match="only after it starts"):
        complete_booking(conn, rohan_id, future_booking["id"])


def test_scenario_11_complete_after_start_credits_mentor_once(conn):
    aarav_id = get_member_id(conn, "Aarav")
    before_bal = get_balance(conn, aarav_id)

    started_booking = conn.execute(
        """
        SELECT b.id, b.cost_paid
        FROM bookings b
        JOIN slots s ON s.id = b.slot_id
        WHERE b.mentor_id = ? AND b.status = 'Booked' AND s.start_utc <= ?
        LIMIT 1;
        """,
        (aarav_id, clock.to_iso(clock.now_utc())),
    ).fetchone()
    assert started_booking is not None

    res = complete_booking(conn, aarav_id, started_booking["id"])
    assert res["earned"] == 3
    assert get_balance(conn, aarav_id) == before_bal + 3

    wallet = get_wallet_data(conn, aarav_id)
    assert wallet["entries"][0]["entry_type"] == "EARNING"
    assert wallet["entries"][0]["amount"] == 3

    # Completing twice must never pay twice
    with pytest.raises(ServiceError, match="already completed"):
        complete_booking(conn, aarav_id, started_booking["id"])
    assert get_balance(conn, aarav_id) == before_bal + 3


def test_cancelled_session_cannot_be_completed(conn):
    aarav_id = get_member_id(conn, "Aarav")
    rohan_id = get_member_id(conn, "Rohan")
    booking = conn.execute(
        """
        SELECT b.id FROM bookings b
        WHERE b.learner_id = ? AND b.mentor_id = ? AND b.status = 'Booked'
        LIMIT 1;
        """,
        (aarav_id, rohan_id),
    ).fetchone()
    cancel_booking(conn, aarav_id, booking["id"])

    with pytest.raises(ServiceError, match="cancelled session can't be marked as completed"):
        complete_booking(conn, rohan_id, booking["id"])


def test_scenario_12_rate_once_then_blocked(conn):
    aarav_id = get_member_id(conn, "Aarav")
    unrated = conn.execute(
        """
        SELECT b.id, b.offer_id FROM bookings b
        WHERE b.learner_id = ? AND b.status = 'Completed'
          AND NOT EXISTS (SELECT 1 FROM ratings r WHERE r.booking_id = b.id)
        LIMIT 1;
        """,
        (aarav_id,),
    ).fetchone()

    res = rate_booking(conn, aarav_id, unrated["id"], 5)
    assert res["stars"] == 5

    with pytest.raises(ServiceError, match="already rated"):
        rate_booking(conn, aarav_id, unrated["id"], 4)


def test_scenario_13_create_offer_with_no_slot_rejected(conn):
    aarav_id = get_member_id(conn, "Aarav")
    with pytest.raises(ValidationError) as exc_info:
        create_offer(
            conn,
            aarav_id,
            title="SQL Basics",
            category="Programming",
            level="Beginner",
            duration_raw="60",
            cost_raw="2",
            description="Learn SQL",
            slot_inputs=[],
        )
    assert "slots" in exc_info.value.field_errors


def test_search_filter_and_sort_combined(conn):
    results = list_offers(
        conn,
        search="a",
        category="Programming",
        level="Beginner",
        sort="cost_asc",
    )
    titles = [o["title"] for o in results]
    assert titles == ["Git and GitHub Basics", "Python for Absolute Beginners"]
