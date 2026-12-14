import secrets
import string

import clock
import config
import db
from db import DBConnection, transaction
from services import ServiceError
from services.wallet import get_balance


def _generate_booking_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "SS-" + "".join(secrets.choice(alphabet) for _ in range(8))


def book_slot(conn: DBConnection, learner_id: int, slot_id: int) -> dict:
    """Book a slot for learner_id, enforcing all 7 validation checks in a single transaction."""
    with transaction(conn):
        slot = conn.execute(
            """
            SELECT
                s.id AS slot_id,
                s.offer_id,
                s.start_utc,
                s.end_utc,
                o.title AS offer_title,
                o.mentor_id,
                o.cost_credits,
                m.name AS mentor_name
            FROM slots s
            JOIN offers o ON o.id = s.offer_id
            JOIN members m ON m.id = o.mentor_id
            WHERE s.id = ?;
            """,
            (slot_id,),
        ).fetchone()

        # 2. Slot missing
        if slot is None:
            raise ServiceError("That slot no longer exists.")

        # 1. Own offer
        if slot["mentor_id"] == learner_id:
            raise ServiceError("You can't book your own offer.")

        now = clock.now_utc()
        slot_start = clock.parse_iso(slot["start_utc"])
        slot_end = clock.parse_iso(slot["end_utc"])

        # 3. Slot in past
        if slot_start <= now:
            raise ServiceError("This slot has already started or passed.")

        # 4. Slot taken
        existing = conn.execute(
            """
            SELECT id FROM bookings
            WHERE slot_id = ? AND status IN ('Booked', 'Completed');
            """,
            (slot_id,),
        ).fetchone()
        if existing is not None:
            raise ServiceError(
                "This slot is no longer available. Someone else booked it."
            )

        # 5. Active booking limit (max 3)
        active_rows = conn.execute(
            """
            SELECT
                b.id,
                o.title AS offer_title,
                s.start_utc,
                s.end_utc
            FROM bookings b
            JOIN slots s ON s.id = b.slot_id
            JOIN offers o ON o.id = b.offer_id
            WHERE b.learner_id = ? AND b.status = 'Booked';
            """,
            (learner_id,),
        ).fetchall()

        if len(active_rows) >= config.MAX_ACTIVE_BOOKINGS:
            raise ServiceError(
                f"Booking limit reached: you already have {config.MAX_ACTIVE_BOOKINGS} "
                "active bookings. Complete or cancel one first."
            )

        # 6. Time overlap (start_A < end_B and start_B < end_A)
        for row in active_rows:
            other_start = clock.parse_iso(row["start_utc"])
            other_end = clock.parse_iso(row["end_utc"])
            if slot_start < other_end and other_start < slot_end:
                start_str = clock.format_local_time(other_start)
                end_str = clock.format_local_time(other_end)
                raise ServiceError(
                    f"Time clash: you already have '{row['offer_title']}' from "
                    f"{start_str} to {end_str} that overlaps this slot."
                )

        # 7. Credits check
        cost = int(slot["cost_credits"])
        balance = get_balance(conn, learner_id)
        if balance < cost:
            raise ServiceError(
                f"Not enough credits: this session costs {cost}, you have {balance}."
            )

        now_iso = clock.to_iso(now)
        booking_id = None
        booking_code = None
        for _ in range(5):
            candidate = _generate_booking_code()
            try:
                booking_id = conn.insert_returning_id(
                    """
                    INSERT INTO bookings
                      (booking_code, slot_id, offer_id, learner_id, mentor_id, cost_paid, status, refund_amount, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'Booked', 0, ?);
                    """,
                    (
                        candidate,
                        slot_id,
                        slot["offer_id"],
                        learner_id,
                        slot["mentor_id"],
                        cost,
                        now_iso,
                    ),
                )
                booking_code = candidate
                break
            except db.IntegrityError as exc:
                if "booking_code" in str(exc):
                    continue
                raise ServiceError(
                    "This slot is no longer available. Someone else booked it."
                ) from exc

        if booking_id is None:
            raise ServiceError("Could not generate a unique booking ID. Please retry.")

        conn.execute(
            """
            INSERT INTO ledger_entries (member_id, entry_type, amount, booking_id, note, created_at)
            VALUES (?, 'BOOKING', ?, ?, ?, ?);
            """,
            (
                learner_id,
                -cost,
                booking_id,
                f"Booked {slot['offer_title']}",
                now_iso,
            ),
        )

        new_balance = balance - cost
        return {
            "booking_id": booking_id,
            "booking_code": booking_code,
            "offer_id": slot["offer_id"],
            "offer_title": slot["offer_title"],
            "mentor_name": slot["mentor_name"],
            "start_utc": slot["start_utc"],
            "cost_paid": cost,
            "new_balance": new_balance,
        }
