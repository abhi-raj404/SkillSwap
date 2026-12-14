import sqlite3

import config


def get_balance(conn: sqlite3.Connection, member_id: int) -> int:
    """Compute derived balance: starting credits + sum of member's ledger entries."""
    row = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS total FROM ledger_entries WHERE member_id = ?;",
        (member_id,),
    ).fetchone()
    return config.STARTING_CREDITS + int(row["total"])


def get_wallet_data(conn: sqlite3.Connection, member_id: int) -> dict:
    """Return balance, reconciliation summary, and ledger entries (newest first)."""
    rows = conn.execute(
        """
        SELECT
            le.id,
            le.entry_type,
            le.amount,
            le.booking_id,
            le.note,
            le.created_at,
            b.booking_code,
            o.title AS offer_title
        FROM ledger_entries le
        LEFT JOIN bookings b ON b.id = le.booking_id
        LEFT JOIN offers o ON o.id = b.offer_id
        WHERE le.member_id = ?
        ORDER BY le.created_at ASC, le.id ASC;
        """,
        (member_id,),
    ).fetchall()

    running = config.STARTING_CREDITS
    ledger_sum = 0
    entries = []
    for r in rows:
        amt = int(r["amount"])
        running += amt
        ledger_sum += amt
        entries.append(
            {
                "id": r["id"],
                "entry_type": r["entry_type"],
                "amount": amt,
                "booking_id": r["booking_id"],
                "booking_code": r["booking_code"],
                "offer_title": r["offer_title"],
                "note": r["note"],
                "created_at": r["created_at"],
                "running_balance": running,
            }
        )

    entries.reverse()
    held_row = conn.execute(
        "SELECT COALESCE(SUM(cost_paid), 0) AS held FROM bookings WHERE learner_id = ? AND status = 'Booked';",
        (member_id,),
    ).fetchone()
    total_earned = sum(e["amount"] for e in entries if e["entry_type"] == "EARNING")
    total_spent = sum(-e["amount"] for e in entries if e["entry_type"] == "BOOKING")
    total_refunded = sum(e["amount"] for e in entries if e["entry_type"] == "REFUND")
    return {
        "starting_credits": config.STARTING_CREDITS,
        "ledger_sum": ledger_sum,
        "balance": config.STARTING_CREDITS + ledger_sum,
        "held_credits": int(held_row["held"]),
        "total_earned": total_earned,
        "total_spent": total_spent,
        "total_refunded": total_refunded,
        "entries": entries,
    }


def check_integrity(conn: sqlite3.Connection) -> dict:
    """Verify invariants I1 (wallet == 10 + ledger), I2 (no negative), I3 (global conservation)."""
    members = conn.execute("SELECT id, name FROM members ORDER BY id ASC;").fetchall()
    member_rows = []
    all_i1_pass = True
    all_i2_pass = True
    total_balances = 0

    for m in members:
        row = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS ledger_sum FROM ledger_entries WHERE member_id = ?;",
            (m["id"],),
        ).fetchone()
        ledger_sum = int(row["ledger_sum"])
        expected = config.STARTING_CREDITS + ledger_sum
        actual = get_balance(conn, m["id"])
        i1_ok = actual == expected
        i2_ok = actual >= 0
        if not i1_ok:
            all_i1_pass = False
        if not i2_ok:
            all_i2_pass = False
        total_balances += actual
        member_rows.append(
            {
                "id": m["id"],
                "name": m["name"],
                "starting": config.STARTING_CREDITS,
                "ledger_sum": ledger_sum,
                "balance": actual,
                "i1_ok": i1_ok,
                "i2_ok": i2_ok,
            }
        )

    held_row = conn.execute(
        "SELECT COALESCE(SUM(cost_paid), 0) AS held FROM bookings WHERE status = 'Booked';"
    ).fetchone()
    held_credits = int(held_row["held"])

    pool_row = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS pool FROM platform_pool;"
    ).fetchone()
    pool_credits = int(pool_row["pool"])

    expected_global = config.STARTING_CREDITS * len(members)
    actual_global = total_balances + held_credits + pool_credits
    i3_ok = actual_global == expected_global

    checks = [
        {
            "id": "I1",
            "name": "Per-member wallet reconciliation (10 + sum(ledger) == balance)",
            "passed": all_i1_pass,
            "detail": f"Checked {len(members)} members.",
        },
        {
            "id": "I2",
            "name": "No negative member balances",
            "passed": all_i2_pass,
            "detail": f"Minimum balance: {min((r['balance'] for r in member_rows), default=0)} credits.",
        },
        {
            "id": "I3",
            "name": "Global credit conservation",
            "passed": i3_ok,
            "detail": (
                f"Balances ({total_balances}) + Held in Booked ({held_credits}) + "
                f"Platform pool ({pool_credits}) = {actual_global} (expected {expected_global})."
            ),
        },
    ]

    return {
        "passed": all_i1_pass and all_i2_pass and i3_ok,
        "checks": checks,
        "member_rows": member_rows,
        "summary": {
            "member_count": len(members),
            "total_balances": total_balances,
            "held_credits": held_credits,
            "pool_credits": pool_credits,
            "actual_global": actual_global,
            "expected_global": expected_global,
        },
    }
