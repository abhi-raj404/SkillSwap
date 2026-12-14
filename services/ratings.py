import sqlite3

import clock
from db import transaction
from services import ServiceError


def rate_booking(
    conn: sqlite3.Connection, member_id: int, booking_id: int, stars_raw
) -> dict:
    """Submit a 1..5 star rating for a completed booking (once per booking)."""
    try:
        stars = int(stars_raw)
    except (TypeError, ValueError) as exc:
        raise ServiceError("Choose a rating from 1 to 5.") from exc

    if stars < 1 or stars > 5:
        raise ServiceError("Choose a rating from 1 to 5.")

    with transaction(conn):
        booking = conn.execute(
            """
            SELECT b.id, b.offer_id, b.learner_id, b.status, o.title AS offer_title
            FROM bookings b
            JOIN offers o ON o.id = b.offer_id
            WHERE b.id = ?;
            """,
            (booking_id,),
        ).fetchone()

        if booking is None or booking["learner_id"] != member_id:
            raise ServiceError("Booking not found.")

        if booking["status"] != "Completed":
            raise ServiceError("You can rate a session only after it is completed.")

        existing = conn.execute(
            "SELECT id FROM ratings WHERE booking_id = ?;",
            (booking_id,),
        ).fetchone()
        if existing is not None:
            raise ServiceError("You have already rated this session.")

        conn.execute(
            """
            INSERT INTO ratings (offer_id, booking_id, learner_id, stars, created_at)
            VALUES (?, ?, ?, ?, ?);
            """,
            (
                booking["offer_id"],
                booking_id,
                member_id,
                stars,
                clock.to_iso(clock.now_utc()),
            ),
        )

        return {
            "booking_id": booking_id,
            "offer_id": booking["offer_id"],
            "offer_title": booking["offer_title"],
            "stars": stars,
        }
