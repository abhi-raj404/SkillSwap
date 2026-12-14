from datetime import datetime, timedelta, timezone
import sqlite3
from zoneinfo import ZoneInfo

import clock
import config
from db import transaction
from services import ValidationError


def list_offers(
    conn: sqlite3.Connection,
    search: str = "",
    category: str = "",
    level: str = "",
    sort: str = "rating_desc",
) -> list[dict]:
    """Return marketplace offers with open slot counts, ratings, filtering, and sorting."""
    now_iso = clock.to_iso(clock.now_utc())
    rows = conn.execute(
        """
        SELECT
            o.id,
            o.mentor_id,
            m.name AS mentor_name,
            o.title,
            o.category,
            o.level,
            o.duration_min,
            o.cost_credits,
            o.description,
            (
                SELECT COUNT(*)
                FROM slots s
                WHERE s.offer_id = o.id
                  AND s.start_utc > ?
                  AND NOT EXISTS (
                      SELECT 1 FROM bookings b
                      WHERE b.slot_id = s.id AND b.status IN ('Booked', 'Completed')
                  )
            ) AS open_slots,
            (
                SELECT ROUND(CAST(AVG(r.stars) AS NUMERIC), 1)
                FROM ratings r
                WHERE r.offer_id = o.id
            ) AS avg_rating,
            (
                SELECT COUNT(*)
                FROM ratings r
                WHERE r.offer_id = o.id
            ) AS rating_count
        FROM offers o
        JOIN members m ON m.id = o.mentor_id;
        """,
        (now_iso,),
    ).fetchall()

    search_q = search.strip().lower()
    cat_q = category.strip()
    level_q = level.strip()

    offers = []
    for r in rows:
        if search_q:
            if (
                search_q not in r["title"].lower()
                and search_q not in r["mentor_name"].lower()
            ):
                continue
        if cat_q and r["category"] != cat_q:
            continue
        if level_q and r["level"] != level_q:
            continue

        offers.append(
            {
                "id": r["id"],
                "mentor_id": r["mentor_id"],
                "mentor_name": r["mentor_name"],
                "title": r["title"],
                "category": r["category"],
                "level": r["level"],
                "duration_min": int(r["duration_min"]),
                "cost_credits": int(r["cost_credits"]),
                "description": r["description"],
                "open_slots": int(r["open_slots"]),
                "avg_rating": float(r["avg_rating"]) if r["avg_rating"] is not None else None,
                "rating_count": int(r["rating_count"]),
            }
        )

    if sort == "cost_asc":
        offers.sort(key=lambda x: (x["cost_credits"], x["title"].lower()))
    elif sort == "cost_desc":
        offers.sort(key=lambda x: (-x["cost_credits"], x["title"].lower()))
    else:  # rating_desc (default)
        offers.sort(
            key=lambda x: (
                -(x["avg_rating"] if x["avg_rating"] is not None else -1.0),
                x["title"].lower(),
            )
        )

    return offers


def get_offer_detail(conn: sqlite3.Connection, offer_id: int) -> dict | None:
    """Return offer details and its slots with Open/Taken/Past status."""
    row = conn.execute(
        """
        SELECT
            o.id,
            o.mentor_id,
            m.name AS mentor_name,
            o.title,
            o.category,
            o.level,
            o.duration_min,
            o.cost_credits,
            o.description,
            (
                SELECT ROUND(CAST(AVG(r.stars) AS NUMERIC), 1)
                FROM ratings r
                WHERE r.offer_id = o.id
            ) AS avg_rating,
            (
                SELECT COUNT(*)
                FROM ratings r
                WHERE r.offer_id = o.id
            ) AS rating_count
        FROM offers o
        JOIN members m ON m.id = o.mentor_id
        WHERE o.id = ?;
        """,
        (offer_id,),
    ).fetchone()

    if row is None:
        return None

    slot_rows = conn.execute(
        """
        SELECT
            s.id,
            s.start_utc,
            s.end_utc,
            (
                SELECT b.status
                FROM bookings b
                WHERE b.slot_id = s.id AND b.status IN ('Booked', 'Completed')
                LIMIT 1
            ) AS booking_status
        FROM slots s
        WHERE s.offer_id = ?
        ORDER BY s.start_utc ASC;
        """,
        (offer_id,),
    ).fetchall()

    now = clock.now_utc()
    slots = []
    open_count = 0
    for s in slot_rows:
        start_dt = clock.parse_iso(s["start_utc"])
        if s["booking_status"] is not None:
            state = "Taken"
        elif start_dt <= now:
            state = "Past"
        else:
            state = "Open"
            open_count += 1
        slots.append(
            {
                "id": s["id"],
                "start_utc": s["start_utc"],
                "end_utc": s["end_utc"],
                "state": state,
            }
        )

    return {
        "id": row["id"],
        "mentor_id": row["mentor_id"],
        "mentor_name": row["mentor_name"],
        "title": row["title"],
        "category": row["category"],
        "level": row["level"],
        "duration_min": int(row["duration_min"]),
        "cost_credits": int(row["cost_credits"]),
        "description": row["description"],
        "avg_rating": float(row["avg_rating"]) if row["avg_rating"] is not None else None,
        "rating_count": int(row["rating_count"]),
        "open_slots": open_count,
        "slots": slots,
    }


def get_mentor_offers(conn: sqlite3.Connection, mentor_id: int) -> list[dict]:
    """Return offers created by mentor_id with open slot count and rating."""
    now_iso = clock.to_iso(clock.now_utc())
    rows = conn.execute(
        """
        SELECT
            o.id,
            o.title,
            o.category,
            o.level,
            o.duration_min,
            o.cost_credits,
            (
                SELECT COUNT(*)
                FROM slots s
                WHERE s.offer_id = o.id
                  AND s.start_utc > ?
                  AND NOT EXISTS (
                      SELECT 1 FROM bookings b
                      WHERE b.slot_id = s.id AND b.status IN ('Booked', 'Completed')
                  )
            ) AS open_slots,
            (
                SELECT ROUND(CAST(AVG(r.stars) AS NUMERIC), 1)
                FROM ratings r
                WHERE r.offer_id = o.id
            ) AS avg_rating,
            (
                SELECT COUNT(*)
                FROM ratings r
                WHERE r.offer_id = o.id
            ) AS rating_count
        FROM offers o
        WHERE o.mentor_id = ?
        ORDER BY o.id DESC;
        """,
        (now_iso, mentor_id),
    ).fetchall()
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "category": r["category"],
            "level": r["level"],
            "duration_min": int(r["duration_min"]),
            "cost_credits": int(r["cost_credits"]),
            "open_slots": int(r["open_slots"]),
            "avg_rating": float(r["avg_rating"]) if r["avg_rating"] is not None else None,
            "rating_count": int(r["rating_count"]),
        }
        for r in rows
    ]


def create_offer(
    conn: sqlite3.Connection,
    mentor_id: int,
    title: str,
    category: str,
    level: str,
    duration_raw,
    cost_raw,
    description: str,
    slot_inputs: list[str],
) -> dict:
    """Validate and create a new offer with its slots in a single transaction."""
    field_errors: dict[str, str] = {}

    clean_title = " ".join((title or "").split())
    if len(clean_title) < 3 or len(clean_title) > 60:
        field_errors["title"] = "Title must be between 3 and 60 characters."

    clean_desc = (description or "").strip()
    if len(clean_desc) > config.MAX_DESCRIPTION_LEN:
        field_errors["description"] = (
            f"Description must be {config.MAX_DESCRIPTION_LEN} characters or fewer."
        )

    if category not in config.CATEGORIES:
        field_errors["category"] = "Select a valid category."

    if level not in config.LEVELS:
        field_errors["level"] = "Select a valid level."

    duration_min = None
    try:
        duration_min = int(duration_raw)
        if duration_min not in config.DURATIONS:
            field_errors["duration_min"] = "Duration must be 30 or 60 minutes."
    except (TypeError, ValueError):
        field_errors["duration_min"] = "Duration must be 30 or 60 minutes."

    cost_credits = None
    try:
        cost_credits = int(cost_raw)
        if cost_credits < 1 or cost_credits > 5:
            field_errors["cost_credits"] = "Credit cost must be between 1 and 5."
    except (TypeError, ValueError):
        field_errors["cost_credits"] = "Credit cost must be a whole number from 1 to 5."

    now = clock.now_utc()
    max_future = now + timedelta(days=7)
    local_tz = ZoneInfo(config.TIMEZONE)

    raw_slots = [s.strip() for s in (slot_inputs or []) if s and s.strip()]
    parsed_slots: list[tuple[datetime, datetime]] = []

    if not raw_slots:
        field_errors["slots"] = "Add at least one future time slot."
    elif len(raw_slots) > config.MAX_SLOTS_PER_OFFER:
        field_errors["slots"] = (
            f"You can add at most {config.MAX_SLOTS_PER_OFFER} slots per offer."
        )
    elif duration_min in config.DURATIONS:
        seen_starts: set[datetime] = set()
        for raw_s in raw_slots:
            try:
                dt = datetime.fromisoformat(raw_s)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=local_tz)
                start_utc = dt.astimezone(timezone.utc)
            except ValueError:
                field_errors["slots"] = "Enter valid date and time values for all slots."
                break

            if start_utc <= now:
                field_errors["slots"] = "All slots must be in the future."
                break
            if start_utc > max_future:
                field_errors["slots"] = "Slots must be within the next 7 days."
                break
            if start_utc in seen_starts:
                field_errors["slots"] = "Duplicate time slots are not allowed."
                break
            seen_starts.add(start_utc)
            end_utc = start_utc + timedelta(minutes=duration_min)
            parsed_slots.append((start_utc, end_utc))

        if "slots" not in field_errors and len(parsed_slots) > 1:
            sorted_slots = sorted(parsed_slots, key=lambda x: x[0])
            for i in range(len(sorted_slots) - 1):
                if sorted_slots[i][1] > sorted_slots[i + 1][0]:
                    field_errors["slots"] = "Two slots in the same offer cannot overlap."
                    break

    if field_errors:
        raise ValidationError(
            "Please fix the highlighted fields before publishing your offer.",
            field_errors,
        )

    now_iso = clock.to_iso(now)

    with transaction(conn):
        # Optional safeguard: prevent mentor from publishing a slot overlapping another slot they already teach
        existing_mentor_slots = conn.execute(
            """
            SELECT s.start_utc, s.end_utc, o.title
            FROM slots s
            JOIN offers o ON o.id = s.offer_id
            WHERE o.mentor_id = ? AND s.start_utc > ?;
            """,
            (mentor_id, now_iso),
        ).fetchall()

        for new_start, new_end in parsed_slots:
            for ex in existing_mentor_slots:
                ex_start = clock.parse_iso(ex["start_utc"])
                ex_end = clock.parse_iso(ex["end_utc"])
                if new_start < ex_end and ex_start < new_end:
                    raise ValidationError(
                        f"Slot overlaps with your existing offer '{ex['title']}' "
                        f"({clock.format_local(ex_start)}).",
                        {"slots": f"Overlaps with your existing slot for '{ex['title']}'."},
                    )

        offer_id = conn.insert_returning_id(
            """
            INSERT INTO offers (mentor_id, title, category, level, duration_min, cost_credits, description, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                mentor_id,
                clean_title,
                category,
                level,
                duration_min,
                cost_credits,
                clean_desc,
                now_iso,
            ),
        )

        for start_utc, end_utc in parsed_slots:
            conn.execute(
                "INSERT INTO slots (offer_id, start_utc, end_utc) VALUES (?, ?, ?);",
                (offer_id, clock.to_iso(start_utc), clock.to_iso(end_utc)),
            )

        return {"id": offer_id, "title": clean_title, "slot_count": len(parsed_slots)}


def get_recommended_offers(
    conn: sqlite3.Connection, member_id: int, limit: int = 3
) -> list[dict]:
    """Suggest open offers matching categories the member has booked before."""
    cat_rows = conn.execute(
        """
        SELECT o.category, COUNT(*) AS cnt
        FROM bookings b
        JOIN offers o ON o.id = b.offer_id
        WHERE b.learner_id = ? AND b.status IN ('Booked', 'Completed')
        GROUP BY o.category
        ORDER BY cnt DESC, o.category ASC;
        """,
        (member_id,),
    ).fetchall()
    preferred_cats = [r["category"] for r in cat_rows]
    if not preferred_cats:
        return []

    booked_offer_rows = conn.execute(
        "SELECT DISTINCT offer_id FROM bookings WHERE learner_id = ? AND status = 'Booked';",
        (member_id,),
    ).fetchall()
    already_booked_ids = {r["offer_id"] for r in booked_offer_rows}

    all_offers = list_offers(conn, sort="rating_desc")
    candidates = [
        o
        for o in all_offers
        if o["mentor_id"] != member_id
        and o["open_slots"] > 0
        and o["id"] not in already_booked_ids
        and o["category"] in preferred_cats
    ]
    cat_rank = {c: idx for idx, c in enumerate(preferred_cats)}
    candidates.sort(
        key=lambda o: (
            cat_rank.get(o["category"], 99),
            -(o["avg_rating"] if o["avg_rating"] is not None else -1.0),
            o["cost_credits"],
        )
    )
    for o in candidates[:limit]:
        o["recommend_reason"] = f"Because you booked {o['category']}"
    return candidates[:limit]


def get_mentor_leaderboard(conn: sqlite3.Connection) -> list[dict]:
    """Rank mentors by completed sessions taught, average rating, and credits earned."""
    now_iso = clock.to_iso(clock.now_utc())
    rows = conn.execute(
        """
        SELECT
            m.id,
            m.name,
            (
                SELECT COUNT(*)
                FROM bookings b
                WHERE b.mentor_id = m.id AND b.status = 'Completed'
            ) AS completed_taught,
            (
                SELECT COALESCE(SUM(le.amount), 0)
                FROM ledger_entries le
                WHERE le.member_id = m.id AND le.entry_type = 'EARNING'
            ) AS credits_earned,
            (
                SELECT COUNT(*)
                FROM offers o
                WHERE o.mentor_id = m.id
            ) AS offers_count,
            (
                SELECT COUNT(*)
                FROM slots s
                JOIN offers o ON o.id = s.offer_id
                WHERE o.mentor_id = m.id
                  AND s.start_utc > ?
                  AND NOT EXISTS (
                      SELECT 1 FROM bookings b
                      WHERE b.slot_id = s.id AND b.status IN ('Booked', 'Completed')
                  )
            ) AS open_slots,
            (
                SELECT ROUND(CAST(AVG(r.stars) AS NUMERIC), 1)
                FROM ratings r
                JOIN offers o ON o.id = r.offer_id
                WHERE o.mentor_id = m.id
            ) AS avg_rating,
            (
                SELECT COUNT(*)
                FROM ratings r
                JOIN offers o ON o.id = r.offer_id
                WHERE o.mentor_id = m.id
            ) AS rating_count
        FROM members m;
        """,
        (now_iso,),
    ).fetchall()

    board = [
        {
            "id": r["id"],
            "name": r["name"],
            "completed_taught": int(r["completed_taught"]),
            "credits_earned": int(r["credits_earned"]),
            "offers_count": int(r["offers_count"]),
            "open_slots": int(r["open_slots"]),
            "avg_rating": float(r["avg_rating"]) if r["avg_rating"] is not None else None,
            "rating_count": int(r["rating_count"]),
        }
        for r in rows
    ]
    board.sort(
        key=lambda x: (
            -x["completed_taught"],
            -(x["avg_rating"] if x["avg_rating"] is not None else -1.0),
            -x["credits_earned"],
            x["name"].lower(),
        )
    )
    for idx, item in enumerate(board, start=1):
        item["rank"] = idx
    return board


def get_featured_offers(conn: sqlite3.Connection, limit: int = 3) -> list[dict]:
    """Return a concise cross-category preview of top-rated open offers for the landing page."""
    open_offers = [
        o for o in list_offers(conn, sort="rating_desc") if o["open_slots"] > 0
    ]
    picked: list[dict] = []
    seen_cats: set[str] = set()
    for o in open_offers:
        if o["category"] not in seen_cats:
            picked.append(o)
            seen_cats.add(o["category"])
            if len(picked) >= limit:
                return picked
    for o in open_offers:
        if o not in picked:
            picked.append(o)
            if len(picked) >= limit:
                break
    return picked


def get_platform_stats(conn: sqlite3.Connection) -> dict:
    """Return live summary metrics for the landing hero."""
    now_iso = clock.to_iso(clock.now_utc())
    offers_cnt = conn.execute("SELECT COUNT(*) AS c FROM offers;").fetchone()["c"]
    members_cnt = conn.execute("SELECT COUNT(*) AS c FROM members;").fetchone()["c"]
    completed_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM bookings WHERE status = 'Completed';"
    ).fetchone()["c"]
    open_slots_cnt = conn.execute(
        """
        SELECT COUNT(*) AS c FROM slots s
        WHERE s.start_utc > ?
          AND NOT EXISTS (
              SELECT 1 FROM bookings b
              WHERE b.slot_id = s.id AND b.status IN ('Booked', 'Completed')
          );
        """,
        (now_iso,),
    ).fetchone()["c"]
    return {
        "offers_count": int(offers_cnt),
        "members_count": int(members_cnt),
        "completed_count": int(completed_cnt),
        "open_slots_count": int(open_slots_cnt),
    }
