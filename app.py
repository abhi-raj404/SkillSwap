import csv
import hmac
import io
import os
import secrets
from urllib.parse import urlparse
from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import clock
import config
import db
from seed import seed_database
from services import ServiceError, ValidationError
from services.booking import book_slot
from services.offers import (
    create_offer,
    get_featured_offers,
    get_mentor_leaderboard,
    get_mentor_offers,
    get_offer_detail,
    get_platform_stats,
    get_recommended_offers,
    list_offers,
)
from services.ratings import rate_booking
from services.sessions import (
    cancel_booking,
    complete_booking,
    get_learner_sessions,
    get_mentor_bookings,
    get_mentor_stats,
    group_sessions_by_date,
)
from services.wallet import check_integrity, get_balance, get_wallet_data


def _csv_safe(value) -> str:
    """Neutralize spreadsheet formula injection on string CSV cells."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    testing = bool(test_config and test_config.get("TESTING"))
    app.config["TESTING"] = testing
    app.config["SECRET_KEY"] = (
        test_config.get("SECRET_KEY")
        if test_config and test_config.get("SECRET_KEY")
        else config.get_secret_key(testing=testing)
    )
    app.config["DATABASE_PATH"] = config.DATABASE_PATH
    app.config["DATABASE_URL"] = config.DATABASE_URL
    app.config["DEMO_MODE"] = config.DEMO_MODE
    app.config["ADMIN_TOKEN"] = config.ADMIN_TOKEN
    app.config["CSRF_ENABLED"] = True

    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    if config.IS_PRODUCTION and not testing:
        app.config["SESSION_COOKIE_SECURE"] = True

    if test_config:
        app.config.update(test_config)

    db_path = app.config["DATABASE_PATH"]
    database_url = app.config["DATABASE_URL"]
    demo_mode = bool(app.config["DEMO_MODE"])
    backend, _, is_ephemeral_db = config.resolve_storage_target(
        db_path=db_path, database_url=database_url, testing=testing
    )
    app.config["DB_BACKEND"] = backend
    app.config["IS_EPHEMERAL_DB"] = is_ephemeral_db

    db.ensure_initialized(
        db_path=db_path,
        database_url=database_url,
        allow_seed=demo_mode,
        testing=testing,
    )

    def _get_csrf_token() -> str:
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["_csrf_token"] = token
        return token

    def _require_member() -> dict:
        if g.current_member is None:
            abort(403)
        return g.current_member

    def _is_admin_authorized() -> bool:
        if app.config["DEMO_MODE"]:
            return True
        configured = app.config.get("ADMIN_TOKEN", "")
        if not configured:
            return False
        provided = (
            request.headers.get("X-Admin-Token")
            or request.form.get("admin_token")
            or request.args.get("admin_token")
            or ""
        )
        return hmac.compare_digest(configured, provided)

    @app.before_request
    def load_request_context():
        g.db = db.get_connection(
            db_path=app.config["DATABASE_PATH"],
            database_url=app.config["DATABASE_URL"],
            testing=bool(app.config.get("TESTING")),
        )

        # Validate CSRF on state-changing HTTP methods
        if app.config.get("CSRF_ENABLED", True) and request.method in (
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
        ):
            expected = session.get("_csrf_token", "")
            provided = (
                request.form.get("csrf_token")
                or request.headers.get("X-CSRF-Token")
                or ""
            )
            if not expected or not provided or not hmac.compare_digest(expected, provided):
                abort(403, description="Invalid or missing security token.")

        members = g.db.execute("SELECT id, name FROM members ORDER BY id ASC;").fetchall()
        g.members = [
            {"id": int(m["id"]), "name": m["name"]}
            for m in members
        ]

        current_id = session.get("member_id")
        member_map = {m["id"]: m for m in g.members}
        if current_id not in member_map:
            if app.config["DEMO_MODE"] and g.members:
                current_id = g.members[0]["id"]
                session["member_id"] = current_id
            else:
                current_id = None

        g.current_member = member_map.get(current_id) if current_id is not None else None
        g.current_balance = (
            get_balance(g.db, current_id) if g.current_member is not None else 0
        )

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "style-src 'self' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "script-src 'self'; "
            "img-src 'self' data:; "
            "form-action 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'",
        )
        return response

    @app.teardown_appcontext
    def close_db(exc=None):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.context_processor
    def inject_globals():
        return {
            "enrolment_id": config.ENROLMENT_ID,
            "timezone_name": config.TIMEZONE,
            "demo_mode": bool(app.config["DEMO_MODE"]),
            "is_ephemeral_db": bool(app.config.get("IS_EPHEMERAL_DB")),
            "csrf_token": _get_csrf_token,
            "categories": config.CATEGORIES,
            "levels": config.LEVELS,
            "durations": config.DURATIONS,
            "members": getattr(g, "members", []),
            "current_member": getattr(g, "current_member", None),
            "current_balance": getattr(g, "current_balance", 0),
        }

    @app.template_filter("local_dt")
    def local_dt_filter(value):
        return clock.format_local(value)

    @app.template_filter("local_time")
    def local_time_filter(value):
        return clock.format_local_time(value)

    @app.template_filter("local_date")
    def local_date_filter(value):
        return clock.format_local_date(value)

    @app.template_filter("relative_time")
    def relative_time_filter(value):
        return clock.format_relative(value)

    @app.template_filter("initials")
    def initials_filter(name: str):
        parts = [p for p in (name or "").split() if p]
        if not parts:
            return "?"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return (parts[0][0] + parts[-1][0]).upper()

    def _cr(n: int) -> str:
        return "1 credit" if n == 1 else f"{n} credits"

    @app.get("/health")
    def health():
        g.db.execute("SELECT 1;").fetchone()
        return jsonify(
            {
                "status": "ok",
                "backend": app.config["DB_BACKEND"],
                "demo_mode": bool(app.config["DEMO_MODE"]),
            }
        )

    @app.get("/")
    def landing():
        platform_stats = get_platform_stats(g.db)
        featured_offers = get_featured_offers(g.db, limit=3)
        return render_template(
            "landing.html",
            platform_stats=platform_stats,
            featured_offers=featured_offers,
            active_page="home",
        )

    @app.get("/marketplace")
    def marketplace():
        search = request.args.get("q", "")
        category = request.args.get("category", "")
        level = request.args.get("level", "")
        sort = request.args.get("sort", "rating_desc")
        if sort not in ("rating_desc", "cost_asc", "cost_desc"):
            sort = "rating_desc"

        offers = list_offers(
            g.db, search=search, category=category, level=level, sort=sort
        )
        has_filters = bool(search.strip() or category.strip() or level.strip())
        recommended = (
            get_recommended_offers(g.db, g.current_member["id"], limit=3)
            if not has_filters and g.current_member
            else []
        )
        return render_template(
            "marketplace.html",
            offers=offers,
            recommended=recommended,
            search=search,
            category=category,
            level=level,
            sort=sort,
            has_filters=has_filters,
            active_page="marketplace",
        )

    @app.get("/offer/<int:offer_id>")
    def offer_detail(offer_id: int):
        offer = get_offer_detail(g.db, offer_id)
        if offer is None:
            abort(404)
        is_owner = bool(
            g.current_member and offer["mentor_id"] == g.current_member["id"]
        )
        return render_template(
            "offer.html",
            offer=offer,
            is_owner=is_owner,
            active_page="marketplace",
        )

    @app.post("/book/<int:slot_id>")
    def book_slot_route(slot_id: int):
        member = _require_member()
        slot_row = g.db.execute(
            "SELECT offer_id FROM slots WHERE id = ?;", (slot_id,)
        ).fetchone()
        fallback_url = (
            url_for("offer_detail", offer_id=slot_row["offer_id"])
            if slot_row
            else url_for("marketplace")
        )
        try:
            result = book_slot(g.db, member["id"], slot_id)
            flash(
                f"Booked! Booking ID {result['booking_code']}. "
                f"{_cr(result['cost_paid'])} deducted. New balance: {result['new_balance']}.",
                "success",
            )
            return redirect(
                url_for("booking_confirmation", booking_code=result["booking_code"])
            )
        except ServiceError as err:
            flash(err.message, "error")
            return redirect(fallback_url)

    @app.get("/bookings/<booking_code>")
    def booking_confirmation(booking_code: str):
        member = _require_member()
        row = g.db.execute(
            """
            SELECT
                b.booking_code,
                b.offer_id,
                b.learner_id,
                b.mentor_id,
                b.cost_paid,
                o.title AS offer_title,
                m.name AS mentor_name,
                s.start_utc
            FROM bookings b
            JOIN offers o ON o.id = b.offer_id
            JOIN members m ON m.id = b.mentor_id
            JOIN slots s ON s.id = b.slot_id
            WHERE b.booking_code = ?;
            """,
            (booking_code,),
        ).fetchone()
        if row is None:
            abort(404)
        if row["learner_id"] != member["id"] and row["mentor_id"] != member["id"]:
            abort(403)
        booking = {
            "booking_code": row["booking_code"],
            "offer_id": row["offer_id"],
            "offer_title": row["offer_title"],
            "mentor_name": row["mentor_name"],
            "start_utc": row["start_utc"],
            "cost_paid": int(row["cost_paid"]),
            "new_balance": get_balance(g.db, member["id"]),
        }
        return render_template(
            "booking_confirmation.html",
            booking=booking,
            active_page="marketplace",
        )

    @app.get("/wallet")
    def wallet():
        member = _require_member()
        data = get_wallet_data(g.db, member["id"])
        return render_template(
            "wallet.html",
            wallet=data,
            active_page="wallet",
        )

    @app.get("/wallet/export.csv")
    def wallet_export_csv():
        member = _require_member()
        data = get_wallet_data(g.db, member["id"])
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "Date (UTC)",
                "Type",
                "Amount",
                "Booking ID",
                "Skill",
                "Note",
                "Running Balance",
            ]
        )
        for entry in data["entries"]:
            writer.writerow(
                [
                    entry["created_at"],
                    entry["entry_type"],
                    entry["amount"],
                    _csv_safe(entry["booking_code"] or ""),
                    _csv_safe(entry["offer_title"] or ""),
                    _csv_safe(entry["note"]),
                    entry["running_balance"],
                ]
            )
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={
                "Content-Disposition": "attachment; filename=skillswap-ledger.csv"
            },
        )

    @app.get("/my-sessions")
    def my_sessions():
        member = _require_member()
        status_filter = request.args.get("status", "All")
        if status_filter not in ("All", "Booked", "Completed", "Cancelled"):
            status_filter = "All"
        view_mode = request.args.get("view", "list")
        if view_mode not in ("list", "calendar"):
            view_mode = "list"
        sessions_list = get_learner_sessions(
            g.db, member["id"], status_filter=status_filter
        )
        grouped_sessions = group_sessions_by_date(sessions_list)
        return render_template(
            "my_sessions.html",
            sessions=sessions_list,
            grouped_sessions=grouped_sessions,
            status_filter=status_filter,
            view_mode=view_mode,
            active_page="my_sessions",
        )

    @app.post("/sessions/<int:booking_id>/cancel")
    def cancel_session_route(booking_id: int):
        member = _require_member()
        try:
            res = cancel_booking(g.db, member["id"], booking_id)
            flash(
                f"Cancelled {res['booking_code']}. Refunded {_cr(res['refund_amount'])}. "
                f"New balance: {res['new_balance']}.",
                "success",
            )
        except ServiceError as err:
            flash(err.message, "error")
        return redirect(url_for("my_sessions"))

    @app.post("/sessions/<int:booking_id>/rate")
    def rate_session_route(booking_id: int):
        member = _require_member()
        stars = request.form.get("stars")
        try:
            res = rate_booking(g.db, member["id"], booking_id, stars)
            flash(
                f"Thanks! Rated '{res['offer_title']}' {res['stars']} out of 5 stars.",
                "success",
            )
        except ServiceError as err:
            flash(err.message, "error")
        return redirect(url_for("my_sessions"))

    @app.get("/mentor")
    def mentor_desk():
        member = _require_member()
        my_offers = get_mentor_offers(g.db, member["id"])
        mentor_bookings = get_mentor_bookings(g.db, member["id"])
        mentor_stats = get_mentor_stats(g.db, member["id"])
        return render_template(
            "mentor_desk.html",
            my_offers=my_offers,
            mentor_bookings=mentor_bookings,
            mentor_stats=mentor_stats,
            form_data={},
            field_errors={},
            active_page="mentor",
        )

    @app.post("/mentor/offers")
    def create_offer_route():
        member = _require_member()
        title = request.form.get("title", "")
        category = request.form.get("category", "")
        level = request.form.get("level", "")
        duration_raw = request.form.get("duration_min", "")
        cost_raw = request.form.get("cost_credits", "")
        description = request.form.get("description", "")
        slot_inputs = request.form.getlist("slots")

        try:
            created = create_offer(
                g.db,
                member["id"],
                title=title,
                category=category,
                level=level,
                duration_raw=duration_raw,
                cost_raw=cost_raw,
                description=description,
                slot_inputs=slot_inputs,
            )
            flash(
                f"Published '{created['title']}' with {created['slot_count']} slot(s).",
                "success",
            )
            return redirect(url_for("mentor_desk"))
        except ValidationError as err:
            flash(err.message, "error")
            my_offers = get_mentor_offers(g.db, member["id"])
            mentor_bookings = get_mentor_bookings(g.db, member["id"])
            mentor_stats = get_mentor_stats(g.db, member["id"])
            return (
                render_template(
                    "mentor_desk.html",
                    my_offers=my_offers,
                    mentor_bookings=mentor_bookings,
                    mentor_stats=mentor_stats,
                    form_data={
                        "title": title,
                        "category": category,
                        "level": level,
                        "duration_min": duration_raw,
                        "cost_credits": cost_raw,
                        "description": description,
                        "slots": slot_inputs or [""],
                    },
                    field_errors=err.field_errors,
                    active_page="mentor",
                ),
                400,
            )

    @app.post("/mentor/bookings/<int:booking_id>/complete")
    def complete_booking_route(booking_id: int):
        member = _require_member()
        try:
            res = complete_booking(g.db, member["id"], booking_id)
            flash(
                f"Completed. {_cr(res['earned'])} added to your wallet.",
                "success",
            )
        except ServiceError as err:
            flash(err.message, "error")
        return redirect(url_for("mentor_desk"))

    def _safe_redirect_target(raw_url: str, fallback: str) -> str:
        if not raw_url:
            return fallback
        parsed = urlparse(raw_url)
        if parsed.scheme and parsed.scheme not in ("http", "https"):
            return fallback
        if parsed.netloc and parsed.netloc != request.host:
            return fallback
        path = parsed.path or fallback
        if not path.startswith("/") or path.startswith("//"):
            return fallback
        return f"{path}?{parsed.query}" if parsed.query else path

    @app.post("/switch-member")
    def switch_member():
        if not app.config["DEMO_MODE"]:
            abort(403, description="Demo member switching is disabled in production.")
        member_id_raw = request.form.get("member_id")
        try:
            member_id = int(member_id_raw)
        except (TypeError, ValueError):
            flash("Invalid member selection.", "error")
            return redirect(url_for("landing"))

        member = g.db.execute(
            "SELECT id, name FROM members WHERE id = ?;", (member_id,)
        ).fetchone()
        if member is None:
            flash("Member not found.", "error")
            return redirect(url_for("landing"))

        session["member_id"] = int(member["id"])
        flash(f"Switched active member to {member['name']}.", "success")
        raw_next = request.form.get("next") or request.referrer or ""
        return redirect(_safe_redirect_target(raw_next, url_for("landing")))

    @app.post("/admin/reset")
    def admin_reset():
        if not _is_admin_authorized():
            abort(403, description="Admin authorization required to reset data.")
        with db.transaction(g.db):
            seed_database(g.db)
        first = g.db.execute("SELECT id FROM members ORDER BY id ASC LIMIT 1;").fetchone()
        if first:
            session["member_id"] = int(first["id"])
        flash("Demo data has been reset to fresh starting state.", "success")
        return redirect(_safe_redirect_target(request.referrer or "", url_for("landing")))

    @app.get("/leaderboard")
    def leaderboard():
        mentors = get_mentor_leaderboard(g.db)
        return render_template(
            "leaderboard.html",
            mentors=mentors,
            active_page="leaderboard",
        )

    @app.get("/admin/integrity")
    def admin_integrity():
        if not _is_admin_authorized():
            abort(403, description="Admin authorization required.")
        report = check_integrity(g.db)
        return render_template(
            "integrity.html",
            report=report,
            active_page="integrity",
        )

    @app.errorhandler(403)
    def forbidden(error):
        msg = getattr(error, "description", None)
        return render_template("errors/403.html", error_message=msg, active_page=""), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/404.html", active_page=""), 404

    @app.errorhandler(500)
    def server_error(error):
        return render_template("errors/500.html", active_page=""), 500

    return app


if __name__ == "__main__":
    app = create_app()
    debug_enabled = os.environ.get("FLASK_DEBUG", "").strip().lower() in ("1", "true")
    app.run(debug=debug_enabled, port=int(os.environ.get("PORT", "8000")))
