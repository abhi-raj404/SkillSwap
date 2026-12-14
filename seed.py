from datetime import timedelta
import string
import random

import clock
from db import DBConnection

DEMO_MEMBERS = [
    "Aarav Mehta",
    "Diya Nair",
    "Kabir Singh",
    "Meera Iyer",
    "Rohan Das",
    "Sana Khan",
]

# (title, mentor_name, category, level, duration_min, cost_credits, description)
DEMO_OFFERS = [
    (
        "Python for Absolute Beginners",
        "Aarav Mehta",
        "Programming",
        "Beginner",
        60,
        3,
        "Hands-on introduction to Python variables, loops, functions, and small scripts.",
    ),
    (
        "Data Structures & Algorithms",
        "Aarav Mehta",
        "Programming",
        "Advanced",
        60,
        5,
        "Master trees, graphs, dynamic programming, and interview problem-solving patterns.",
    ),
    (
        "Git and GitHub Basics",
        "Kabir Singh",
        "Programming",
        "Beginner",
        30,
        1,
        "Learn branching, pull requests, resolving merge conflicts, and clean commit history.",
    ),
    (
        "Figma UI Design Starter",
        "Diya Nair",
        "Design",
        "Beginner",
        60,
        3,
        "Build wireframes, reusable components, and responsive auto-layout frames in Figma.",
    ),
    (
        "Logo Design in Illustrator",
        "Diya Nair",
        "Design",
        "Intermediate",
        60,
        4,
        "Vector grid construction, typography pairing, and exporting brand-ready SVG logos.",
    ),
    (
        "Conversational Spanish",
        "Meera Iyer",
        "Languages",
        "Beginner",
        30,
        2,
        "Everyday greetings, travel phrases, and natural pronunciation practice.",
    ),
    (
        "French Pronunciation Lab",
        "Meera Iyer",
        "Languages",
        "Intermediate",
        30,
        2,
        "Focused coaching on nasal vowels, liaison rules, and natural French rhythm.",
    ),
    (
        "Guitar Chords in One Hour",
        "Rohan Das",
        "Music",
        "Beginner",
        60,
        3,
        "Open chords, strumming patterns, and playing your first two songs cleanly.",
    ),
    (
        "Music Theory Essentials",
        "Rohan Das",
        "Music",
        "Intermediate",
        60,
        4,
        "Scales, chord progressions, intervals, and ear-training exercises.",
    ),
    (
        "Calculus Doubt Clearing",
        "Sana Khan",
        "Academics",
        "Advanced",
        60,
        5,
        "One-to-one walkthrough of limits, derivatives, integration techniques, and series.",
    ),
    (
        "Physics Problem Solving",
        "Sana Khan",
        "Academics",
        "Intermediate",
        60,
        4,
        "Mechanics and electromagnetism problem breakdowns with free-body diagrams.",
    ),
    (
        "Resume and LinkedIn Review",
        "Kabir Singh",
        "Career",
        "Beginner",
        30,
        1,
        "Line-by-line resume critique and actionable LinkedIn profile improvements.",
    ),
    (
        "Public Speaking Practice",
        "Kabir Singh",
        "Career",
        "Intermediate",
        30,
        2,
        "Structured 5-minute talk practice with feedback on pacing, clarity, and posture.",
    ),
    (
        "Excel Formulas Workshop",
        "Meera Iyer",
        "Career",
        "Intermediate",
        60,
        3,
        "Practical XLOOKUP, INDEX/MATCH, pivot tables, and data-cleaning formulas.",
    ),
]


def _make_code(rng: random.Random) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "SS-" + "".join(rng.choices(alphabet, k=8))


def seed_database(conn: DBConnection) -> None:
    """Populate the database with deterministic relative demo data."""
    now = clock.now_utc().replace(second=0, microsecond=0)
    now_iso = clock.to_iso(now)
    rng = random.Random(2601040079)

    # Clear existing data in reverse FK order
    for table in (
        "platform_pool",
        "ratings",
        "ledger_entries",
        "bookings",
        "slots",
        "offers",
        "members",
    ):
        conn.execute(f"DELETE FROM {table};")

    member_ids: dict[str, int] = {}
    for name in DEMO_MEMBERS:
        member_ids[name] = conn.insert_returning_id(
            "INSERT INTO members (name, created_at) VALUES (?, ?);",
            (name, now_iso),
        )

    offer_ids: dict[str, int] = {}
    offer_meta: dict[str, tuple[int, int, int]] = {}  # title -> (mentor_id, duration, cost)
    for title, mentor_name, category, level, duration, cost, desc in DEMO_OFFERS:
        mentor_id = member_ids[mentor_name]
        offer_ids[title] = conn.insert_returning_id(
            """
            INSERT INTO offers (mentor_id, title, category, level, duration_min, cost_credits, description, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (mentor_id, title, category, level, duration, cost, desc, now_iso),
        )
        offer_meta[title] = (mentor_id, duration, cost)

    def add_slot(title: str, start_dt) -> int:
        oid = offer_ids[title]
        _, dur, _ = offer_meta[title]
        end_dt = start_dt + timedelta(minutes=dur)
        return conn.insert_returning_id(
            "INSERT INTO slots (offer_id, start_utc, end_utc) VALUES (?, ?, ?);",
            (oid, clock.to_iso(start_dt), clock.to_iso(end_dt)),
        )

    # Base future slots (3 to 5 per offer across next 7 days).
    # Intentionally align some slots at exact same times for overlap demo (11.3.h).
    base_day = now + timedelta(days=1)
    aligned_time_a = base_day + timedelta(hours=4)
    aligned_time_b = base_day + timedelta(days=1, hours=6)

    # 1. Python for Absolute Beginners (Aarav, 60m, 3c)
    s_py_past_completed = add_slot("Python for Absolute Beginners", now - timedelta(days=1, hours=2))
    s_py_started_30m = add_slot("Python for Absolute Beginners", now - timedelta(minutes=30))
    add_slot("Python for Absolute Beginners", aligned_time_a)
    add_slot("Python for Absolute Beginners", now + timedelta(days=2, hours=5))
    add_slot("Python for Absolute Beginners", now + timedelta(days=4, hours=3))

    # 2. Data Structures & Algorithms (Aarav, 60m, 5c)
    add_slot("Data Structures & Algorithms", aligned_time_b)
    add_slot("Data Structures & Algorithms", now + timedelta(days=3, hours=4))
    add_slot("Data Structures & Algorithms", now + timedelta(days=5, hours=2))

    # 3. Git and GitHub Basics (Kabir, 30m, 1c)
    add_slot("Git and GitHub Basics", aligned_time_a)  # Overlaps Python!
    s_git_diya = add_slot("Git and GitHub Basics", now + timedelta(days=2, hours=2))
    add_slot("Git and GitHub Basics", now + timedelta(days=3, hours=6))
    add_slot("Git and GitHub Basics", now + timedelta(days=5, hours=4))

    # 4. Figma UI Design Starter (Diya, 60m, 3c)
    s_figma_completed = add_slot("Figma UI Design Starter", now - timedelta(days=1, hours=5))
    add_slot("Figma UI Design Starter", aligned_time_a)  # Overlaps Python & Git!
    add_slot("Figma UI Design Starter", now + timedelta(days=2, hours=8))
    add_slot("Figma UI Design Starter", now + timedelta(days=4, hours=5))

    # 5. Logo Design in Illustrator (Diya, 60m, 4c)
    add_slot("Logo Design in Illustrator", aligned_time_b)  # Overlaps DSA!
    add_slot("Logo Design in Illustrator", now + timedelta(days=3, hours=7))
    add_slot("Logo Design in Illustrator", now + timedelta(days=6, hours=2))

    # 6. Conversational Spanish (Meera, 30m, 2c)
    s_spanish_1h = add_slot("Conversational Spanish", now + timedelta(hours=1))
    add_slot("Conversational Spanish", now + timedelta(days=1, hours=7))
    add_slot("Conversational Spanish", now + timedelta(days=3, hours=2))
    add_slot("Conversational Spanish", now + timedelta(days=5, hours=5))

    # 7. French Pronunciation Lab (Meera, 30m, 2c)
    add_slot("French Pronunciation Lab", aligned_time_a + timedelta(minutes=15))  # Overlaps 60m slots at aligned_time_a!
    add_slot("French Pronunciation Lab", now + timedelta(days=2, hours=4))
    add_slot("French Pronunciation Lab", now + timedelta(days=4, hours=6))

    # 8. Guitar Chords in One Hour (Rohan, 60m, 3c)
    s_guitar_5h = add_slot("Guitar Chords in One Hour", now + timedelta(hours=5))
    add_slot("Guitar Chords in One Hour", now + timedelta(days=2, hours=3))
    add_slot("Guitar Chords in One Hour", now + timedelta(days=4, hours=2))
    add_slot("Guitar Chords in One Hour", now + timedelta(days=6, hours=4))

    # 9. Music Theory Essentials (Rohan, 60m, 4c)
    add_slot("Music Theory Essentials", now + timedelta(days=1, hours=8))
    add_slot("Music Theory Essentials", now + timedelta(days=3, hours=5))
    add_slot("Music Theory Essentials", now + timedelta(days=5, hours=6))

    # 10. Calculus Doubt Clearing (Sana, 60m, 5c) -> FULLY BOOKED (3 slots, all taken)
    s_calc_1 = add_slot("Calculus Doubt Clearing", now + timedelta(days=1, hours=3))
    s_calc_2 = add_slot("Calculus Doubt Clearing", now + timedelta(days=2, hours=7))
    s_calc_3 = add_slot("Calculus Doubt Clearing", now + timedelta(days=3, hours=8))

    # 11. Physics Problem Solving (Sana, 60m, 4c)
    add_slot("Physics Problem Solving", now + timedelta(days=1, hours=9))
    add_slot("Physics Problem Solving", now + timedelta(days=3, hours=3))
    add_slot("Physics Problem Solving", now + timedelta(days=5, hours=7))

    # 12. Resume and LinkedIn Review (Kabir, 30m, 1c)
    s_resume_rohan = add_slot("Resume and LinkedIn Review", now + timedelta(days=4, hours=1))
    add_slot("Resume and LinkedIn Review", now + timedelta(days=2, hours=9))
    add_slot("Resume and LinkedIn Review", now + timedelta(days=5, hours=1))

    # 13. Public Speaking Practice (Kabir, 30m, 2c)
    s_speaking_diya = add_slot("Public Speaking Practice", now + timedelta(days=3, hours=1))
    add_slot("Public Speaking Practice", now + timedelta(days=4, hours=8))
    add_slot("Public Speaking Practice", now + timedelta(days=6, hours=3))

    # 14. Excel Formulas Workshop (Meera, 60m, 3c)
    add_slot("Excel Formulas Workshop", now + timedelta(days=1, hours=5))
    add_slot("Excel Formulas Workshop", now + timedelta(days=3, hours=9))
    add_slot("Excel Formulas Workshop", now + timedelta(days=6, hours=5))

    def seed_booking(
        title: str,
        slot_id: int,
        learner_name: str,
        status: str,
        created_dt,
        completed_dt=None,
    ) -> int:
        oid = offer_ids[title]
        mentor_id, _, cost = offer_meta[title]
        learner_id = member_ids[learner_name]
        code = _make_code(rng)
        booking_id = conn.insert_returning_id(
            """
            INSERT INTO bookings
              (booking_code, slot_id, offer_id, learner_id, mentor_id, cost_paid, status, refund_amount, created_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?);
            """,
            (
                code,
                slot_id,
                oid,
                learner_id,
                mentor_id,
                cost,
                status,
                clock.to_iso(created_dt),
                clock.to_iso(completed_dt) if completed_dt else None,
            ),
        )
        conn.execute(
            """
            INSERT INTO ledger_entries (member_id, entry_type, amount, booking_id, note, created_at)
            VALUES (?, 'BOOKING', ?, ?, ?, ?);
            """,
            (
                learner_id,
                -cost,
                booking_id,
                f"Booked {title}",
                clock.to_iso(created_dt),
            ),
        )
        if status == "Completed":
            conn.execute(
                """
                INSERT INTO ledger_entries (member_id, entry_type, amount, booking_id, note, created_at)
                VALUES (?, 'EARNING', ?, ?, ?, ?);
                """,
                (
                    mentor_id,
                    cost,
                    booking_id,
                    f"Completed {title}",
                    clock.to_iso(completed_dt or created_dt),
                ),
            )
        return booking_id

    # Seeded bookings matching Section 11.3:
    # 1. Completed session: Meera learned Python from Aarav yesterday (Aarav +3, Meera -3)
    seed_booking(
        "Python for Absolute Beginners",
        s_py_past_completed,
        "Meera Iyer",
        "Completed",
        now - timedelta(days=2),
        completed_dt=now - timedelta(days=1),
    )
    # 2. Completed, NOT YET RATED session for Aarav (11.3.e): Aarav learned Figma from Diya yesterday (Aarav -3, Diya +3)
    seed_booking(
        "Figma UI Design Starter",
        s_figma_completed,
        "Aarav Mehta",
        "Completed",
        now - timedelta(days=2),
        completed_dt=now - timedelta(days=1, hours=3),
    )
    # 3. Booked session starting in ~5h for Aarav (11.3.c - full refund demo)
    seed_booking(
        "Guitar Chords in One Hour",
        s_guitar_5h,
        "Aarav Mehta",
        "Booked",
        now - timedelta(hours=3),
    )
    # 4. Booked session starting in ~1h for Aarav (11.3.d - 50% refund demo)
    seed_booking(
        "Conversational Spanish",
        s_spanish_1h,
        "Aarav Mehta",
        "Booked",
        now - timedelta(hours=2),
    )
    # 5. Booked session started ~30m ago for mentor Aarav (11.3.b - complete after start demo)
    seed_booking(
        "Python for Absolute Beginners",
        s_py_started_30m,
        "Kabir Singh",
        "Booked",
        now - timedelta(hours=4),
    )
    # 6. Calculus Doubt Clearing fully booked (11.3.a) + Diya has 3 active bookings (11.3.f)
    seed_booking(
        "Calculus Doubt Clearing",
        s_calc_1,
        "Diya Nair",
        "Booked",
        now - timedelta(hours=5),
    )
    seed_booking(
        "Git and GitHub Basics",
        s_git_diya,
        "Diya Nair",
        "Booked",
        now - timedelta(hours=4),
    )
    seed_booking(
        "Public Speaking Practice",
        s_speaking_diya,
        "Diya Nair",
        "Booked",
        now - timedelta(hours=3),
    )
    # 7. Meera books Calculus (Meera balance -> 2 credits, 11.3.g low balance demo)
    seed_booking(
        "Calculus Doubt Clearing",
        s_calc_2,
        "Meera Iyer",
        "Booked",
        now - timedelta(hours=2),
    )
    # 8. Rohan books Calculus & Resume (Rohan balance -> 4 credits, 11.3.g low balance demo)
    seed_booking(
        "Calculus Doubt Clearing",
        s_calc_3,
        "Rohan Das",
        "Booked",
        now - timedelta(hours=2),
    )
    seed_booking(
        "Resume and LinkedIn Review",
        s_resume_rohan,
        "Rohan Das",
        "Booked",
        now - timedelta(hours=1),
    )

    # Historic ratings so every offer shows an average rating and count (11.3.i)
    historic_ratings = [
        ("Python for Absolute Beginners", "Diya Nair", 5),
        ("Python for Absolute Beginners", "Rohan Das", 5),
        ("Data Structures & Algorithms", "Sana Khan", 5),
        ("Data Structures & Algorithms", "Kabir Singh", 4),
        ("Git and GitHub Basics", "Aarav Mehta", 4),
        ("Git and GitHub Basics", "Meera Iyer", 5),
        ("Figma UI Design Starter", "Meera Iyer", 5),
        ("Logo Design in Illustrator", "Sana Khan", 4),
        ("Conversational Spanish", "Rohan Das", 5),
        ("Conversational Spanish", "Aarav Mehta", 4),
        ("French Pronunciation Lab", "Diya Nair", 4),
        ("Guitar Chords in One Hour", "Kabir Singh", 5),
        ("Guitar Chords in One Hour", "Sana Khan", 5),
        ("Music Theory Essentials", "Aarav Mehta", 4),
        ("Calculus Doubt Clearing", "Aarav Mehta", 5),
        ("Calculus Doubt Clearing", "Kabir Singh", 5),
        ("Physics Problem Solving", "Diya Nair", 4),
        ("Resume and LinkedIn Review", "Meera Iyer", 5),
        ("Public Speaking Practice", "Rohan Das", 4),
        ("Excel Formulas Workshop", "Kabir Singh", 4),
    ]
    for title, rater_name, stars in historic_ratings:
        conn.execute(
            """
            INSERT INTO ratings (offer_id, booking_id, learner_id, stars, created_at)
            VALUES (?, NULL, ?, ?, ?);
            """,
            (offer_ids[title], member_ids[rater_name], stars, clock.to_iso(now - timedelta(days=3))),
        )
