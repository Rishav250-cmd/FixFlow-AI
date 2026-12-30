"""The appointment calendar: the reservations table in PostgreSQL. The API reads the same table.

Times are whole seconds here. The server turns them into campus time.
"""

from mcp_servers.complaint.store import database


FIELDS = """reservation_id::text AS id, complaint_id, technician_id, status,
    extract(epoch FROM starts_at)::bigint AS start, extract(epoch FROM ends_at)::bigint AS "end",
    extract(epoch FROM expires_at)::bigint AS expires"""
ACTIVE = "(status = 'confirmed' OR (status = 'held' AND expires_at > to_timestamp(%(now)s)))"


def lock_for_booking(db, complaint_id, technician_id):
    """Make other bookings for this complaint or technician wait. Always in this order, so none can block another."""
    if not db.execute("SELECT 1 FROM complaints WHERE complaint_id = %s FOR UPDATE", (complaint_id,)).fetchone():
        raise ValueError(f"No complaint found with ID {complaint_id}")
    db.execute("SELECT 1 FROM technicians WHERE technician_id = %s FOR UPDATE", (technician_id,))


def end_old_holds(db, complaint_id, technician_id, now):
    """The database's own rule against double booking cannot look at the clock, so old holds are marked first."""
    db.execute("UPDATE reservations SET status = 'expired' WHERE status = 'held' AND expires_at <= to_timestamp(%s) "
               "AND (complaint_id = %s OR technician_id = %s)", (now, complaint_id, technician_id))


def active_for_complaint(db, complaint_id, now):
    return db.execute(f"SELECT {FIELDS} FROM reservations WHERE complaint_id = %(complaint)s AND {ACTIVE}",
                      {"complaint": complaint_id, "now": now}).fetchone()


def active_bookings(db, technician_id, now):
    return db.execute(f"SELECT {FIELDS} FROM reservations WHERE technician_id = %(technician)s AND {ACTIVE} "
                      "ORDER BY starts_at", {"technician": technician_id, "now": now}).fetchall()


def add_hold(db, complaint_id, technician_id, start, end, expires):
    return db.execute(f"""
        INSERT INTO reservations (complaint_id, technician_id, starts_at, ends_at, expires_at, status)
        VALUES (%s, %s, to_timestamp(%s), to_timestamp(%s), to_timestamp(%s), 'held') RETURNING {FIELDS}
    """, (complaint_id, technician_id, start, end, expires)).fetchone()


def find_reservation(db, reservation_id, lock=False):
    row = db.execute(f"SELECT {FIELDS} FROM reservations WHERE reservation_id::text = %s"
                     + (" FOR UPDATE" if lock else ""), (reservation_id.strip().lower(),)).fetchone()
    if row is None:
        raise ValueError("Unknown reservation ID")
    return row


def set_status(db, reservation_id, status, approval_id=None):
    return db.execute(f"UPDATE reservations SET status = %s, approval_id = coalesce(%s, approval_id) "
                      f"WHERE reservation_id::text = %s RETURNING {FIELDS}",
                      (status, approval_id, reservation_id)).fetchone()


def latest_approval(db, reservation_id):
    """The newest proposal for the booking's complaint in its current cycle, and what the admin decided."""
    return db.execute("""
        SELECT a.approval_id::text AS approval_id, a.action, a.technician_id,
               extract(epoch FROM a.starts_at)::bigint AS start, extract(epoch FROM a.ends_at)::bigint AS "end"
        FROM reservations r
        JOIN complaints c ON c.complaint_id = r.complaint_id
        JOIN approvals a ON a.complaint_id = c.complaint_id AND a.cycle_id = c.cycle_id AND a.kind = 'approval'
        WHERE r.reservation_id::text = %s
        ORDER BY a.created_at DESC LIMIT 1
    """, (reservation_id,)).fetchone()
