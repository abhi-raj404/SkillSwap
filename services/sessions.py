from datetime import timedelta
import sqlite3

import clock
from db import transaction
from services import ServiceError
from services.wallet import get_balance


def get_learner_sessions(
    conn: sqlite3.Connection, learner_id: int, status_filter: str = "All"
) -> list[dict]:
    """Fetch learner's bookings sorted by start time, optionally filtered by status."""
    query = """
        SELECT
            b.id,
            b.booking_code,
            b.offer_id,
            b.cost_paid,
            b.status,
            b.refund_amount,
            b.created_at,
            b.cancelled_at,
            b.completed_at,
            o.title AS offer_title,
            o.duration_min,
            m.name AS mentor_name,
            s.start_utc,
            s.end_utc,
            r.stars AS rating_stars
        FROM bookings b
        JOIN offers o ON o.id = b.offer_id
        JOIN members m ON m.id = b.mentor_id
        JOIN slots s ON s.id = b.slot_id
        LEFT JOIN ratings r ON r.booking_id = b.id
        WHERE b.learner_id = ?
    """
    params: list = [learner_id]
    if status_filter in ("Booked", "Completed", "Cancelled"):
        query += " AND b.status = ?"
        params.append(status_filter)

    query += " ORDER BY s.start_utc ASC, b.id ASC;"
    rows = conn.execute(query, params).fetchall()

    now = clock.now_utc()
    sessions = []
    for r in rows:
        start_dt = clock.parse_iso(r["start_utc"])
        time_left = start_dt - now
        cost = int(r["cost_paid"])
        preview_refund = cost if time_left >= timedelta(hours=2) else cost // 2
        sessions.append(
            {
                "id": r["id"],
                "booking_code": r["booking_code"],
                "offer_id": r["offer_id"],
                "offer_title": r["offer_title"],
                "mentor_name": r["mentor_name"],
                "duration_min": r["duration_min"],
                "start_utc": r["start_utc"],
                "end_utc": r["end_utc"],
                "cost_paid": cost,
                "status": r["status"],
                "refund_amount": int(r["refund_amount"]),
                "preview_refund": preview_refund,
                "is_full_refund": time_left >= timedelta(hours=2),
                "rating_stars": r["rating_stars"],
            }
        )
    return sessions


def get_mentor_bookings(conn: sqlite3.Connection, mentor_id: int) -> list[dict]:
    """Fetch all bookings on offers taught by mentor_id, sorted by start time."""
    rows = conn.execute(
        """
        SELECT
            b.id,
            b.booking_code,
            b.offer_id,
            b.cost_paid,
            b.status,
            b.completed_at,
            o.title AS offer_title,
            m.name AS learner_name,
            s.start_utc,
            s.end_utc
        FROM bookings b
        JOIN offers o ON o.id = b.offer_id
        JOIN members m ON m.id = b.learner_id
        JOIN slots s ON s.id = b.slot_id
        WHERE b.mentor_id = ?
        ORDER BY s.start_utc ASC, b.id ASC;
        """,
        (mentor_id,),
    ).fetchall()

    now = clock.now_utc()
    result = []
    for r in rows:
        start_dt = clock.parse_iso(r["start_utc"])
        result.append(
            {
                "id": r["id"],
                "booking_code": r["booking_code"],
                "offer_id": r["offer_id"],
                "offer_title": r["offer_title"],
                "learner_name": r["learner_name"],
                "start_utc": r["start_utc"],
                "end_utc": r["end_utc"],
                "cost_paid": int(r["cost_paid"]),
                "status": r["status"],
                "can_complete": r["status"] == "Booked" and now >= start_dt,
                "has_started": now >= start_dt,
            }
        )
    return result


def cancel_booking(conn: sqlite3.Connection, member_id: int, booking_id: int) -> dict:
    """Cancel a Booked session, applying the 2-hour refund rule and releasing the slot."""
    with transaction(conn):
        row = conn.execute(
            """
            SELECT
                b.id,
                b.booking_code,
                b.learner_id,
                b.cost_paid,
                b.status,
                s.start_utc,
                o.title AS offer_title
            FROM bookings b
            JOIN slots s ON s.id = b.slot_id
            JOIN offers o ON o.id = b.offer_id
            WHERE b.id = ?;
            """,
            (booking_id,),
        ).fetchone()

        if row is None or row["learner_id"] != member_id:
            raise ServiceError("Booking not found.")

        if row["status"] == "Completed":
            raise ServiceError("Completed sessions can't be cancelled.")
        if row["status"] == "Cancelled":
            raise ServiceError("This session is already cancelled.")

        now = clock.now_utc()
        now_iso = clock.to_iso(now)
        start_dt = clock.parse_iso(row["start_utc"])
        time_left = start_dt - now
        cost = int(row["cost_paid"])

        if time_left >= timedelta(hours=2):
            refund = cost
            note = f"Full refund for {row['offer_title']}"
        else:
            refund = cost // 2
            note = (
                "No refund: late cancellation"
                if refund == 0
                else f"50% refund (late cancellation) for {row['offer_title']}"
            )

        conn.execute(
            """
            UPDATE bookings
            SET status = 'Cancelled', cancelled_at = ?, refund_amount = ?
            WHERE id = ?;
            """,
            (now_iso, refund, booking_id),
        )

        conn.execute(
            """
            INSERT INTO ledger_entries (member_id, entry_type, amount, booking_id, note, created_at)
            VALUES (?, 'REFUND', ?, ?, ?, ?);
            """,
            (member_id, refund, booking_id, note, now_iso),
        )

        forfeited = cost - refund
        if forfeited > 0:
            conn.execute(
                """
                INSERT INTO platform_pool (booking_id, amount, reason, created_at)
                VALUES (?, ?, ?, ?);
                """,
                (
                    booking_id,
                    forfeited,
                    f"Late cancellation forfeit ({row['booking_code']})",
                    now_iso,
                ),
            )

        new_balance = get_balance(conn, member_id)
        return {
            "booking_id": booking_id,
            "booking_code": row["booking_code"],
            "offer_title": row["offer_title"],
            "refund_amount": refund,
            "forfeited": forfeited,
            "new_balance": new_balance,
        }


def complete_booking(conn: sqlite3.Connection, member_id: int, booking_id: int) -> dict:
    """Mark a Booked session Completed after its start time and credit the mentor."""
    with transaction(conn):
        row = conn.execute(
            """
            SELECT
                b.id,
                b.booking_code,
                b.mentor_id,
                b.cost_paid,
                b.status,
                s.start_utc,
                o.title AS offer_title
            FROM bookings b
            JOIN slots s ON s.id = b.slot_id
            JOIN offers o ON o.id = b.offer_id
            WHERE b.id = ?;
            """,
            (booking_id,),
        ).fetchone()

        if row is None:
            raise ServiceError("Booking not found.")

        if row["mentor_id"] != member_id:
            raise ServiceError("Only the mentor of this offer can complete it.")

        if row["status"] == "Cancelled":
            raise ServiceError("A cancelled session can't be marked as completed.")
        if row["status"] == "Completed":
            raise ServiceError("This session is already completed.")

        now = clock.now_utc()
        start_dt = clock.parse_iso(row["start_utc"])
        if now < start_dt:
            raise ServiceError(
                f"You can mark this completed only after it starts ({clock.format_local(start_dt)})."
            )

        now_iso = clock.to_iso(now)
        cost = int(row["cost_paid"])

        conn.execute(
            """
            UPDATE bookings
            SET status = 'Completed', completed_at = ?
            WHERE id = ?;
            """,
            (now_iso, booking_id),
        )

        conn.execute(
            """
            INSERT INTO ledger_entries (member_id, entry_type, amount, booking_id, note, created_at)
            VALUES (?, 'EARNING', ?, ?, ?, ?);
            """,
            (
                member_id,
                cost,
                booking_id,
                f"Completed {row['offer_title']}",
                now_iso,
            ),
        )

        new_balance = get_balance(conn, member_id)
        return {
            "booking_id": booking_id,
            "booking_code": row["booking_code"],
            "offer_title": row["offer_title"],
            "earned": cost,
            "new_balance": new_balance,
        }


def group_sessions_by_date(sessions: list[dict]) -> list[dict]:
    """Group learner sessions by local date for the calendar schedule view."""
    grouped: list[dict] = []
    index_by_date: dict[str, dict] = {}
    for s in sessions:
        date_label = clock.format_local_date(s["start_utc"])
        if date_label not in index_by_date:
            bucket = {"date_label": date_label, "sessions": []}
            index_by_date[date_label] = bucket
            grouped.append(bucket)
        index_by_date[date_label]["sessions"].append(s)
    return grouped


def get_mentor_stats(conn: sqlite3.Connection, mentor_id: int) -> dict:
    """Compute Mentor Desk KPI metrics for mentor_id."""
    offers_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM offers WHERE mentor_id = ?;", (mentor_id,)
    ).fetchone()["c"]
    upcoming_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM bookings WHERE mentor_id = ? AND status = 'Booked';",
        (mentor_id,),
    ).fetchone()["c"]
    completed_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM bookings WHERE mentor_id = ? AND status = 'Completed';",
        (mentor_id,),
    ).fetchone()["c"]
    earned_sum = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS s FROM ledger_entries WHERE member_id = ? AND entry_type = 'EARNING';",
        (mentor_id,),
    ).fetchone()["s"]
    return {
        "published_offers": int(offers_cnt),
        "upcoming_bookings": int(upcoming_cnt),
        "completed_taught": int(completed_cnt),
        "credits_earned": int(earned_sum),
    }
