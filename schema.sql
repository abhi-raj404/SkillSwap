CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mentor_id INTEGER NOT NULL REFERENCES members(id),
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('Beginner', 'Intermediate', 'Advanced')),
    duration_min INTEGER NOT NULL CHECK (duration_min IN (30, 60)),
    cost_credits INTEGER NOT NULL CHECK (cost_credits BETWEEN 1 AND 5),
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    offer_id INTEGER NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
    start_utc TEXT NOT NULL,
    end_utc TEXT NOT NULL,
    UNIQUE (offer_id, start_utc)
);

CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_code TEXT NOT NULL UNIQUE,
    slot_id INTEGER NOT NULL REFERENCES slots(id),
    offer_id INTEGER NOT NULL REFERENCES offers(id),
    learner_id INTEGER NOT NULL REFERENCES members(id),
    mentor_id INTEGER NOT NULL REFERENCES members(id),
    cost_paid INTEGER NOT NULL CHECK (cost_paid BETWEEN 1 AND 5),
    status TEXT NOT NULL CHECK (status IN ('Booked', 'Completed', 'Cancelled')),
    refund_amount INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    cancelled_at TEXT,
    completed_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_bookings_active_slot
    ON bookings(slot_id)
    WHERE status IN ('Booked', 'Completed');

CREATE TABLE IF NOT EXISTS ledger_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id INTEGER NOT NULL REFERENCES members(id),
    entry_type TEXT NOT NULL CHECK (entry_type IN ('BOOKING', 'REFUND', 'EARNING')),
    amount INTEGER NOT NULL,
    booking_id INTEGER REFERENCES bookings(id),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    offer_id INTEGER NOT NULL REFERENCES offers(id),
    booking_id INTEGER UNIQUE REFERENCES bookings(id),
    learner_id INTEGER NOT NULL REFERENCES members(id),
    stars INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS platform_pool (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER REFERENCES bookings(id),
    amount INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_offers_mentor ON offers(mentor_id);
CREATE INDEX IF NOT EXISTS idx_slots_offer ON slots(offer_id);
CREATE INDEX IF NOT EXISTS idx_bookings_learner ON bookings(learner_id);
CREATE INDEX IF NOT EXISTS idx_bookings_mentor ON bookings(mentor_id);
CREATE INDEX IF NOT EXISTS idx_ledger_member ON ledger_entries(member_id);
CREATE INDEX IF NOT EXISTS idx_ratings_offer ON ratings(offer_id);
