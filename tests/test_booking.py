from datetime import timedelta
import threading
import pytest

import clock
import db
from services import ServiceError
from services.booking import book_slot
from services.wallet import get_balance, get_wallet_data
from tests.conftest import get_member_id


def test_scenario_1_book_3_credit_session_with_10_credits(conn):
    sana_id = get_member_id(conn, "Sana")
    assert get_balance(conn, sana_id) == 10

    slot = conn.execute(
        """
        SELECT s.id FROM slots s
        JOIN offers o ON o.id = s.offer_id
        WHERE o.title = 'Python for Absolute Beginners'
          AND s.start_utc > ?
          AND NOT EXISTS (
              SELECT 1 FROM bookings b WHERE b.slot_id = s.id AND b.status IN ('Booked', 'Completed')
          )
        LIMIT 1;
        """,
        (clock.to_iso(clock.now_utc()),),
    ).fetchone()

    res = book_slot(conn, sana_id, slot["id"])
    assert res["cost_paid"] == 3
    assert res["new_balance"] == 7
    assert res["booking_code"].startswith("SS-")
    assert get_balance(conn, sana_id) == 7

    wallet = get_wallet_data(conn, sana_id)
    assert wallet["entries"][0]["entry_type"] == "BOOKING"
    assert wallet["entries"][0]["amount"] == -3

    # Mentor (Aarav) must NOT receive credits on booking
    aarav_id = get_member_id(conn, "Aarav")
    assert get_balance(conn, aarav_id) == 5  # unchanged from seeded 5


def test_scenario_2_insufficient_credits_blocked(conn):
    rohan_id = get_member_id(conn, "Rohan")
    assert get_balance(conn, rohan_id) == 4

    slot = conn.execute(
        """
        SELECT s.id FROM slots s
        JOIN offers o ON o.id = s.offer_id
        WHERE o.title = 'Data Structures & Algorithms'
          AND s.start_utc > ?
        LIMIT 1;
        """,
        (clock.to_iso(clock.now_utc()),),
    ).fetchone()

    with pytest.raises(ServiceError, match="Not enough credits: this session costs 5, you have 4."):
        book_slot(conn, rohan_id, slot["id"])


def test_scenario_3_own_offer_blocked(conn):
    aarav_id = get_member_id(conn, "Aarav")
    slot = conn.execute(
        """
        SELECT s.id FROM slots s
        JOIN offers o ON o.id = s.offer_id
        WHERE o.mentor_id = ? AND s.start_utc > ?
        LIMIT 1;
        """,
        (aarav_id, clock.to_iso(clock.now_utc())),
    ).fetchone()

    with pytest.raises(ServiceError, match="You can't book your own offer."):
        book_slot(conn, aarav_id, slot["id"])


def test_scenario_4_slot_already_taken_blocked(conn):
    sana_id = get_member_id(conn, "Sana")
    taken_slot = conn.execute(
        "SELECT slot_id FROM bookings WHERE status = 'Booked' LIMIT 1;"
    ).fetchone()

    with pytest.raises(ServiceError, match="no longer available"):
        book_slot(conn, sana_id, taken_slot["slot_id"])


def test_scenario_5_limit_3_active_bookings_blocked(conn):
    diya_id = get_member_id(conn, "Diya")
    open_slot = conn.execute(
        """
        SELECT s.id FROM slots s
        JOIN offers o ON o.id = s.offer_id
        WHERE o.mentor_id != ?
          AND o.cost_credits <= 2
          AND s.start_utc > ?
          AND NOT EXISTS (
              SELECT 1 FROM bookings b WHERE b.slot_id = s.id AND b.status IN ('Booked', 'Completed')
          )
        LIMIT 1;
        """,
        (diya_id, clock.to_iso(clock.now_utc())),
    ).fetchone()

    with pytest.raises(ServiceError, match="Booking limit reached"):
        book_slot(conn, diya_id, open_slot["id"])


def test_scenario_6_overlapping_bookings_blocked_and_back_to_back_allowed(conn):
    sana_id = get_member_id(conn, "Sana")
    now = clock.now_utc()
    aligned_a = clock.to_iso(now + timedelta(days=1, hours=4))

    py_slot = conn.execute(
        """
        SELECT s.id FROM slots s
        JOIN offers o ON o.id = s.offer_id
        WHERE o.title = 'Python for Absolute Beginners' AND s.start_utc = ?;
        """,
        (aligned_a,),
    ).fetchone()
    book_slot(conn, sana_id, py_slot["id"])

    # Overlapping 30-min slot starting 15 min into Python
    french_slot = conn.execute(
        """
        SELECT s.id FROM slots s
        JOIN offers o ON o.id = s.offer_id
        WHERE o.title = 'French Pronunciation Lab' AND s.start_utc = ?;
        """,
        (clock.to_iso(now + timedelta(days=1, hours=4, minutes=15)),),
    ).fetchone()

    with pytest.raises(ServiceError, match="Time clash"):
        book_slot(conn, sana_id, french_slot["id"])

    # Back-to-back slot starting right when Python ends (end_A == start_B) -> ALLOWED
    back_to_back_start = clock.to_iso(now + timedelta(days=1, hours=5))
    excel_slot = conn.execute(
        """
        SELECT s.id FROM slots s
        JOIN offers o ON o.id = s.offer_id
        WHERE o.title = 'Excel Formulas Workshop' AND s.start_utc = ?;
        """,
        (back_to_back_start,),
    ).fetchone()
    res = book_slot(conn, sana_id, excel_slot["id"])
    assert res["booking_code"].startswith("SS-")


def test_booking_past_slot_blocked(conn):
    sana_id = get_member_id(conn, "Sana")
    # Create an unbooked past slot
    offer = conn.execute("SELECT id FROM offers WHERE title = 'Git and GitHub Basics';").fetchone()
    past_start = clock.to_iso(clock.now_utc() - timedelta(minutes=10))
    past_end = clock.to_iso(clock.now_utc() + timedelta(minutes=20))
    cur = conn.execute(
        "INSERT INTO slots (offer_id, start_utc, end_utc) VALUES (?, ?, ?);",
        (offer["id"], past_start, past_end),
    )
    with pytest.raises(ServiceError, match="already started or passed"):
        book_slot(conn, sana_id, cur.lastrowid)


def test_simultaneous_booking_one_succeeds(db_path, conn):
    sana_id = get_member_id(conn, "Sana")
    kabir_id = get_member_id(conn, "Kabir")
    open_slot = conn.execute(
        """
        SELECT s.id FROM slots s
        JOIN offers o ON o.id = s.offer_id
        WHERE o.title = 'Excel Formulas Workshop' AND s.start_utc > ?
        LIMIT 1;
        """,
        (clock.to_iso(clock.now_utc()),),
    ).fetchone()
    slot_id = open_slot["id"]

    results = []
    errors = []

    def attempt(member_id):
        c = db.get_connection(db_path)
        try:
            results.append(book_slot(c, member_id, slot_id))
        except ServiceError as exc:
            errors.append(exc.message)
        finally:
            c.close()

    t1 = threading.Thread(target=attempt, args=(sana_id,))
    t2 = threading.Thread(target=attempt, args=(kabir_id,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert len(results) == 1
    assert len(errors) == 1
