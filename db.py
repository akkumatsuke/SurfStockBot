from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_catalog_name(value: Any) -> str:
    return " ".join(str(value or "").replace("ё", "е").replace("Ё", "Е").split()).casefold()


class Database:
    """SQLite storage for the multi-spot Surf Stock Bot."""

    def __init__(self, path: str, admin_id: int = 0):
        self.path = path
        self.admin_id = int(admin_id or 0)

    @asynccontextmanager
    async def connect(self):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys=ON")
            await db.execute("PRAGMA busy_timeout=5000")
            yield db

    async def init(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        async with self.connect() as db:
            # Keep old one-spot databases migratable, but do not create a default
            # spot for a new installation. The placeholder is only needed when
            # legacy catalogue/user tables already exist and need a spot_id.
            cur = await db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='spots'")
            spots_table_existed = await cur.fetchone() is not None
            cur = await db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            existing_tables = {str(row[0]) for row in await cur.fetchall()}
            has_legacy_data = bool(existing_tables & {"users", "suppliers", "products", "stoplist", "audit_log"})

            await db.execute("CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            await db.execute(
                """CREATE TABLE IF NOT EXISTS spots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    created_by INTEGER
                )"""
            )
            if not spots_table_existed and has_legacy_data:
                await db.execute(
                    "INSERT OR IGNORE INTO spots(id,name,active,created_at,created_by) VALUES(1,'Основной спот',1,?,?)",
                    (utc_now(), self.admin_id or None),
                )
            await db.execute(
                """CREATE TABLE IF NOT EXISTS users (
                    telegram_id INTEGER PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    username TEXT,
                    role TEXT NOT NULL DEFAULT 'employee' CHECK(role IN ('manager','employee')),
                    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','blocked')),
                    created_at TEXT NOT NULL,
                    approved_at TEXT,
                    approved_by INTEGER,
                    active_mode TEXT,
                    active_spot_id INTEGER
                )"""
            )
            user_columns = await self._columns(db, "users")
            if "active_mode" not in user_columns:
                await db.execute("ALTER TABLE users ADD COLUMN active_mode TEXT")
            if "active_spot_id" not in user_columns:
                await db.execute("ALTER TABLE users ADD COLUMN active_spot_id INTEGER")

            await db.execute(
                """CREATE TABLE IF NOT EXISTS spot_memberships (
                    telegram_id INTEGER NOT NULL REFERENCES users(telegram_id),
                    spot_id INTEGER NOT NULL REFERENCES spots(id),
                    role TEXT NOT NULL CHECK(role IN ('manager','employee')),
                    status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','blocked')),
                    created_at TEXT NOT NULL,
                    approved_at TEXT,
                    approved_by INTEGER,
                    PRIMARY KEY(telegram_id, spot_id, role)
                )"""
            )
            await db.execute(
                """CREATE TABLE IF NOT EXISTS access_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_id INTEGER NOT NULL REFERENCES users(telegram_id),
                    spot_id INTEGER NOT NULL REFERENCES spots(id),
                    role TEXT NOT NULL CHECK(role IN ('manager','employee')),
                    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
                    created_at TEXT NOT NULL,
                    decided_at TEXT,
                    decided_by INTEGER
                )"""
            )
            await db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_one_employee_membership ON spot_memberships(telegram_id) "
                "WHERE role='employee' AND status IN ('pending','approved','blocked')"
            )
            await db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_one_manager_per_spot ON spot_memberships(spot_id) "
                "WHERE role='manager' AND status='approved'"
            )
            await db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_one_pending_access_request "
                "ON access_requests(telegram_id,spot_id,role) WHERE status='pending'"
            )

            # Ensure the legacy catalogue tables exist before adding spot scoping.
            await db.execute(
                """CREATE TABLE IF NOT EXISTS suppliers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    active INTEGER NOT NULL DEFAULT 1,
                    spot_id INTEGER NOT NULL DEFAULT 1 REFERENCES spots(id)
                )"""
            )
            supplier_columns = await self._columns(db, "suppliers")
            if "spot_id" not in supplier_columns:
                await db.execute("ALTER TABLE suppliers ADD COLUMN spot_id INTEGER NOT NULL DEFAULT 1")

            await db.execute(
                """CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
                    name TEXT NOT NULL COLLATE NOCASE,
                    category TEXT,
                    active INTEGER NOT NULL DEFAULT 1,
                    UNIQUE(supplier_id, name)
                )"""
            )
            await db.execute(
                """CREATE TABLE IF NOT EXISTS stoplist (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER NOT NULL REFERENCES products(id),
                    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','resolved')),
                    reason TEXT,
                    added_by INTEGER NOT NULL,
                    added_at TEXT NOT NULL,
                    removed_by INTEGER,
                    removed_at TEXT
                )"""
            )
            await db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_stop_per_product ON stoplist(product_id) WHERE status='active'")
            await db.execute("CREATE INDEX IF NOT EXISTS idx_stoplist_status ON stoplist(status)")
            await db.execute("CREATE INDEX IF NOT EXISTS idx_products_supplier ON products(supplier_id)")
            await db.execute(
                """CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    product_id INTEGER REFERENCES products(id),
                    details TEXT,
                    created_at TEXT NOT NULL,
                    spot_id INTEGER NOT NULL DEFAULT 1 REFERENCES spots(id)
                )"""
            )
            audit_columns = await self._columns(db, "audit_log")
            if "spot_id" not in audit_columns:
                await db.execute("ALTER TABLE audit_log ADD COLUMN spot_id INTEGER NOT NULL DEFAULT 1")

            # Replace the old global supplier-name UNIQUE constraint with a
            # per-spot constraint. Foreign keys are temporarily disabled only
            # during this controlled table rebuild; IDs are copied unchanged.
            supplier_sql = await self._table_sql(db, "suppliers")
            if supplier_sql and "UNIQUE(spot_id,name)" not in supplier_sql.replace(" ", "").replace("\n", ""):
                await db.commit()
                await db.execute("PRAGMA foreign_keys=OFF")
                try:
                    await db.execute("BEGIN IMMEDIATE")
                    await db.execute("DROP TABLE IF EXISTS suppliers_new")
                    await db.execute(
                        """CREATE TABLE suppliers_new (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            name TEXT NOT NULL COLLATE NOCASE,
                            active INTEGER NOT NULL DEFAULT 1,
                            spot_id INTEGER NOT NULL DEFAULT 1 REFERENCES spots(id),
                            UNIQUE(spot_id,name)
                        )"""
                    )
                    await db.execute("INSERT INTO suppliers_new(id,name,active,spot_id) SELECT id,name,active,spot_id FROM suppliers")
                    await db.execute("DROP TABLE suppliers")
                    await db.execute("ALTER TABLE suppliers_new RENAME TO suppliers")
                    await db.commit()
                except Exception:
                    await db.rollback()
                    raise
                finally:
                    await db.execute("PRAGMA foreign_keys=ON")

            # Migrate old single-manager users into memberships exactly once.
            cur = await db.execute("SELECT value FROM schema_meta WHERE key='multispot_v1'")
            migrated = await cur.fetchone()
            if not migrated:
                user_cols = await self._columns(db, "users")
                if {"role", "status", "created_at"}.issubset(user_cols):
                    cur = await db.execute(
                        "SELECT telegram_id,role,status,created_at,approved_at,approved_by FROM users"
                    )
                    for row in await cur.fetchall():
                        role = row["role"] if row["role"] in {"manager", "employee"} else "employee"
                        status = row["status"] if row["status"] in {"pending", "approved", "rejected", "blocked"} else "pending"
                        await db.execute(
                            "INSERT OR IGNORE INTO spot_memberships(telegram_id,spot_id,role,status,created_at,approved_at,approved_by) VALUES(?,1,?,?,?,?,?)",
                            (row["telegram_id"], role, status, row["created_at"] or utc_now(), row["approved_at"], row["approved_by"]),
                        )
                await db.execute("INSERT INTO schema_meta(key,value) VALUES('multispot_v1','1')")

            # Remove obsolete Excel/invoice-era structures without touching the
            # catalogue, stop-list or activity history.
            await db.execute("DROP TABLE IF EXISTS stock")
            await self._remove_legacy_invoice_schema(db)
            await db.commit()

        if self.admin_id:
            async with self.connect() as db:
                await db.execute(
                    "INSERT OR IGNORE INTO users(telegram_id,full_name,role,status,created_at) VALUES(?,'Администратор','employee','pending',?)",
                    (self.admin_id, utc_now()),
                )
                await db.commit()

    async def _columns(self, db: aiosqlite.Connection, table: str) -> set[str]:
        cur = await db.execute(f'PRAGMA table_info("{table}")')
        return {str(row[1]) for row in await cur.fetchall()}

    async def _table_sql(self, db: aiosqlite.Connection, table: str) -> str | None:
        cur = await db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,))
        row = await cur.fetchone()
        return str(row[0]) if row and row[0] else None

    async def _remove_legacy_invoice_schema(self, db: aiosqlite.Connection) -> None:
        cur = await db.execute("PRAGMA table_info(stoplist)")
        columns = {row[1] for row in await cur.fetchall()}
        cur = await db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        table_names = {row[0] for row in await cur.fetchall()}
        invoice_tables = {name for name in table_names if "invoice" in name.casefold() or "naklad" in name.casefold()}
        legacy_columns = {"invoice_id", "removal_method"} & columns
        if not invoice_tables and not legacy_columns:
            return
        await db.commit()
        await db.execute("PRAGMA foreign_keys=OFF")
        try:
            await db.execute("BEGIN IMMEDIATE")
            if legacy_columns:
                await db.execute("DROP INDEX IF EXISTS idx_one_active_stop_per_product")
                await db.execute("DROP INDEX IF EXISTS idx_stoplist_status")
                await db.execute("DROP TABLE IF EXISTS stoplist_without_invoice")
                await db.execute(
                    """CREATE TABLE stoplist_without_invoice (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        product_id INTEGER NOT NULL REFERENCES products(id),
                        status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','resolved')),
                        reason TEXT, added_by INTEGER NOT NULL, added_at TEXT NOT NULL,
                        removed_by INTEGER, removed_at TEXT
                    )"""
                )
                keep = [n for n in ("id", "product_id", "status", "reason", "added_by", "added_at", "removed_by", "removed_at") if n in columns]
                if keep:
                    names = ",".join(keep)
                    await db.execute(f"INSERT INTO stoplist_without_invoice({names}) SELECT {names} FROM stoplist")
                await db.execute("DROP TABLE stoplist")
                await db.execute("ALTER TABLE stoplist_without_invoice RENAME TO stoplist")
                await db.execute("CREATE UNIQUE INDEX idx_one_active_stop_per_product ON stoplist(product_id) WHERE status='active'")
                await db.execute("CREATE INDEX idx_stoplist_status ON stoplist(status)")
            for table in sorted(invoice_tables):
                safe = table.replace('"', '""')
                await db.execute(f'DROP TABLE IF EXISTS "{safe}"')
            await db.execute("DELETE FROM audit_log WHERE action LIKE '%INVOICE%' OR action LIKE '%NAKLAD%'")
            await db.execute("UPDATE audit_log SET details='Ручное снятие из стоп-листа' WHERE action='REMOVE_STOP' AND (details LIKE '%invoice_id=%' OR details LIKE '%Способ: invoice%')")
            await db.commit()
        except Exception:
            await db.rollback()
            raise
        finally:
            await db.execute("PRAGMA foreign_keys=ON")

    # ------------------------------------------------------------------
    # Profiles, spots, roles and requests
    # ------------------------------------------------------------------

    async def ensure_user(self, telegram_id: int, full_name: str, username: str | None) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO users(telegram_id,full_name,username,role,status,created_at)
                   VALUES(?,?,?,'employee','pending',?)
                   ON CONFLICT(telegram_id) DO UPDATE SET full_name=excluded.full_name,username=excluded.username""",
                (telegram_id, full_name, username, utc_now()),
            )
            await db.commit()

    async def get_user(self, telegram_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            cur = await db.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,))
            row = await cur.fetchone()
            return dict(row) if row else None

    async def list_employee_candidates(self) -> list[dict[str, Any]]:
        """List registered users who do not currently hold an employee spot assignment."""
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT u.telegram_id,u.full_name,u.username,u.created_at
                   FROM users u
                   WHERE u.telegram_id<>? AND NOT EXISTS (
                       SELECT 1 FROM spot_memberships m
                       WHERE m.telegram_id=u.telegram_id AND m.role='employee'
                         AND m.status IN ('pending','approved','blocked')
                   )
                   ORDER BY u.full_name COLLATE NOCASE,u.telegram_id""",
                (self.admin_id,),
            )
            return [dict(row) for row in await cur.fetchall()]

    async def list_users(self) -> list[dict[str, Any]]:
        """List bot users for administrator-only searchable assignment pickers."""
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT u.telegram_id,u.full_name,u.username,u.created_at,
                   (SELECT s.name FROM spot_memberships m JOIN spots s ON s.id=m.spot_id
                    WHERE m.telegram_id=u.telegram_id AND m.role='employee'
                    AND m.status IN ('pending','approved','blocked') LIMIT 1) AS employee_spot,
                   (SELECT GROUP_CONCAT(s2.name, ', ') FROM spot_memberships m2 JOIN spots s2 ON s2.id=m2.spot_id
                    WHERE m2.telegram_id=u.telegram_id AND m2.role='manager' AND m2.status='approved') AS manager_spots
                   FROM users u ORDER BY u.full_name COLLATE NOCASE,u.telegram_id"""
            )
            return [dict(row) for row in await cur.fetchall()]

    async def create_spot(self, name: str, actor_id: int) -> int | None:
        # Enforce the global-admin boundary in the storage layer as well as
        # in the Telegram handler.
        if actor_id != self.admin_id:
            return None
        clean = " ".join(str(name or "").split())
        if not clean or len(clean) > 100:
            return None
        async with self.connect() as db:
            # On databases upgraded from v13, the automatically generated
            # "Основной спот" is a placeholder for the old single location.
            # Reuse its ID and keep all catalogue, membership and history data;
            # the first real spot name replaces the placeholder.
            cur = await db.execute(
                "SELECT id FROM spots WHERE name=? COLLATE NOCASE ORDER BY id LIMIT 1",
                ("Основной спот",),
            )
            placeholder = await cur.fetchone()
            try:
                if placeholder:
                    spot_id = int(placeholder["id"])
                    await db.execute(
                        "UPDATE spots SET name=?,active=1,created_by=? WHERE id=?",
                        (clean, actor_id, spot_id),
                    )
                    action = "RENAME_DEFAULT_SPOT"
                    details = f"Основной спот переименован: {clean}"
                else:
                    cur = await db.execute(
                        "INSERT INTO spots(name,active,created_at,created_by) VALUES(?,1,?,?)",
                        (clean, utc_now(), actor_id),
                    )
                    spot_id = int(cur.lastrowid)
                    action = "CREATE_SPOT"
                    details = f"Создан спот: {clean}"
            except aiosqlite.IntegrityError:
                await db.rollback()
                return None
            await db.execute(
                "INSERT INTO audit_log(actor_id,action,details,created_at,spot_id) VALUES(?,?,?,?,?)",
                (actor_id, action, details, utc_now(), spot_id),
            )
            await db.commit()
            return spot_id

    async def archive_spot(self, spot_id: int, actor_id: int) -> bool:
        """Soft-delete a spot: remove it from circulation but retain all data and history."""
        if actor_id != self.admin_id:
            return False
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute("SELECT name,active FROM spots WHERE id=?", (spot_id,))
            spot = await cur.fetchone()
            if not spot or not int(spot["active"]):
                await db.rollback()
                return False
            now = utc_now()
            await db.execute("UPDATE spots SET active=0 WHERE id=?", (spot_id,))
            # Revoking all memberships also frees the one-manager-per-spot and
            # one-employee-per-user constraints, without deleting their records.
            await db.execute(
                "UPDATE spot_memberships SET status='rejected' WHERE spot_id=? AND status IN ('approved','pending','blocked')",
                (spot_id,),
            )
            await db.execute(
                "UPDATE access_requests SET status='rejected',decided_at=?,decided_by=? "
                "WHERE spot_id=? AND status='pending'",
                (now, actor_id, spot_id),
            )
            await db.execute(
                "UPDATE users SET active_mode=NULL,active_spot_id=NULL WHERE active_spot_id=?",
                (spot_id,),
            )
            await db.execute(
                "INSERT INTO audit_log(actor_id,action,details,created_at,spot_id) VALUES(?,?,?,?,?)",
                (actor_id, "DELETE_SPOT", f"Спот архивирован: {spot['name']}. Данные сохранены.", now, spot_id),
            )
            await db.commit()
            return True

    async def list_spots(self, active_only: bool = True) -> list[dict[str, Any]]:
        query = "SELECT * FROM spots" + (" WHERE active=1" if active_only else "") + " ORDER BY name COLLATE NOCASE"
        async with self.connect() as db:
            cur = await db.execute(query)
            return [dict(row) for row in await cur.fetchall()]

    async def get_spot(self, spot_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            cur = await db.execute("SELECT * FROM spots WHERE id=?", (spot_id,))
            row = await cur.fetchone()
            return dict(row) if row else None

    async def user_memberships(self, telegram_id: int, role: str | None = None, approved_only: bool = False) -> list[dict[str, Any]]:
        clauses = ["m.telegram_id=?"]
        params: list[Any] = [telegram_id]
        if role:
            clauses.append("m.role=?")
            params.append(role)
        if approved_only:
            clauses.append("m.status='approved'")
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT m.*,s.name AS spot_name,s.active AS spot_active
                   FROM spot_memberships m JOIN spots s ON s.id=m.spot_id
                   WHERE """ + " AND ".join(clauses) + " ORDER BY s.name COLLATE NOCASE",
                params,
            )
            return [dict(row) for row in await cur.fetchall()]

    async def spot_members(self, spot_id: int, role: str | None = None, statuses: list[str] | None = None) -> list[dict[str, Any]]:
        clauses = ["m.spot_id=?"]
        params: list[Any] = [spot_id]
        if role:
            clauses.append("m.role=?")
            params.append(role)
        if statuses:
            clauses.append("m.status IN (" + ",".join("?" for _ in statuses) + ")")
            params.extend(statuses)
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT m.*,u.full_name,u.username
                   FROM spot_memberships m JOIN users u ON u.telegram_id=m.telegram_id
                   WHERE """ + " AND ".join(clauses) + " ORDER BY u.full_name COLLATE NOCASE",
                params,
            )
            return [dict(row) for row in await cur.fetchall()]

    async def submit_access_request(self, telegram_id: int, spot_id: int, role: str) -> str:
        if role not in {"manager", "employee"}:
            return "invalid_role"
        async with self.connect() as db:
            cur = await db.execute("SELECT active FROM spots WHERE id=?", (spot_id,))
            spot = await cur.fetchone()
            if not spot or not spot["active"]:
                return "spot_not_found"
            if role == "employee":
                cur = await db.execute(
                    "SELECT spot_id,status FROM spot_memberships WHERE telegram_id=? AND role='employee' "
                    "AND status IN ('pending','approved','blocked') LIMIT 1",
                    (telegram_id,),
                )
                membership = await cur.fetchone()
                if membership:
                    return "already_assigned" if int(membership["spot_id"]) != spot_id else "already_member"
            else:
                cur = await db.execute(
                    "SELECT 1 FROM spot_memberships WHERE telegram_id=? AND spot_id=? AND role='manager' AND status='approved'",
                    (telegram_id, spot_id),
                )
                if await cur.fetchone():
                    return "already_member"
                cur = await db.execute(
                    "SELECT 1 FROM spot_memberships WHERE spot_id=? AND role='manager' AND status='approved'",
                    (spot_id,),
                )
                if await cur.fetchone():
                    return "manager_exists"
            try:
                await db.execute(
                    "INSERT INTO access_requests(telegram_id,spot_id,role,status,created_at) VALUES(?,?,?,'pending',?)",
                    (telegram_id, spot_id, role, utc_now()),
                )
                if role == "employee":
                    await db.execute(
                        """INSERT INTO spot_memberships(telegram_id,spot_id,role,status,created_at)
                           VALUES(?,?,'employee','pending',?)
                           ON CONFLICT(telegram_id,spot_id,role) DO UPDATE SET
                           status='pending',created_at=excluded.created_at,approved_at=NULL,approved_by=NULL""",
                        (telegram_id, spot_id, utc_now()),
                    )
            except aiosqlite.IntegrityError:
                await db.rollback()
                return "request_exists"
            await db.commit()
            return "created"

    async def pending_requests(self, role: str, spot_id: int | None = None) -> list[dict[str, Any]]:
        clauses = ["r.status='pending'", "r.role=?"]
        params: list[Any] = [role]
        if spot_id is not None:
            clauses.append("r.spot_id=?")
            params.append(spot_id)
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT r.*,u.full_name,u.username,s.name AS spot_name
                   FROM access_requests r JOIN users u ON u.telegram_id=r.telegram_id
                   JOIN spots s ON s.id=r.spot_id WHERE """ + " AND ".join(clauses) + " ORDER BY r.created_at",
                params,
            )
            return [dict(row) for row in await cur.fetchall()]

    async def decide_access_request(self, request_id: int, actor_id: int, approved: bool) -> str:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute("SELECT * FROM access_requests WHERE id=? AND status='pending'", (request_id,))
            request = await cur.fetchone()
            if not request:
                return "not_found"
            spot_id = int(request["spot_id"])
            role = request["role"]
            cur = await db.execute("SELECT active FROM spots WHERE id=?", (spot_id,))
            spot_state = await cur.fetchone()
            if not spot_state or not int(spot_state["active"]):
                await db.rollback()
                return "spot_archived"
            if role == "manager" and actor_id != self.admin_id:
                return "forbidden"
            if role == "employee" and actor_id != self.admin_id:
                cur = await db.execute(
                    "SELECT 1 FROM spot_memberships WHERE telegram_id=? AND spot_id=? AND role='manager' AND status='approved'",
                    (actor_id, spot_id),
                )
                if not await cur.fetchone():
                    return "forbidden"
            if approved and role == "manager":
                cur = await db.execute("SELECT 1 FROM spot_memberships WHERE spot_id=? AND role='manager' AND status='approved'", (spot_id,))
                if await cur.fetchone():
                    return "manager_exists"
            if approved and role == "employee":
                cur = await db.execute(
                    "SELECT spot_id FROM spot_memberships WHERE telegram_id=? AND role='employee' "
                    "AND status IN ('pending','approved','blocked') LIMIT 1",
                    (request["telegram_id"],),
                )
                existing_employee = await cur.fetchone()
                if existing_employee and int(existing_employee["spot_id"]) != spot_id:
                    return "already_assigned"
            status = "approved" if approved else "rejected"
            await db.execute(
                "UPDATE access_requests SET status=?,decided_at=?,decided_by=? WHERE id=?",
                (status, utc_now(), actor_id, request_id),
            )
            try:
                await db.execute(
                    """INSERT INTO spot_memberships(telegram_id,spot_id,role,status,created_at,approved_at,approved_by)
                       VALUES(?,?,?,?,?,?,?)
                       ON CONFLICT(telegram_id,spot_id,role) DO UPDATE SET status=excluded.status,
                       approved_at=excluded.approved_at,approved_by=excluded.approved_by""",
                    (request["telegram_id"], spot_id, role, status, utc_now(), utc_now() if approved else None, actor_id),
                )
            except aiosqlite.IntegrityError:
                await db.rollback()
                return "conflict"
            await db.execute(
                "INSERT INTO audit_log(actor_id,action,details,created_at,spot_id) VALUES(?,?,?,?,?)",
                (actor_id, "APPROVE_MANAGER" if role == "manager" and approved else "REJECT_MANAGER" if role == "manager" else "APPROVE_EMPLOYEE" if approved else "REJECT_EMPLOYEE",
                 f"Пользователь Telegram ID {request['telegram_id']}", utc_now(), spot_id),
            )
            await db.commit()
            return status

    async def assign_manager(self, spot_id: int, telegram_id: int, actor_id: int) -> bool:
        if actor_id != self.admin_id:
            return False
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute("SELECT active FROM spots WHERE id=?", (spot_id,))
            spot = await cur.fetchone()
            if not spot or not int(spot["active"]):
                await db.rollback()
                return False
            cur = await db.execute("SELECT 1 FROM spot_memberships WHERE spot_id=? AND role='manager' AND status='approved'", (spot_id,))
            if await cur.fetchone():
                await db.rollback()
                return False
            try:
                now = utc_now()
                # Direct assignment supersedes all outstanding manager requests for this spot.
                await db.execute(
                    "UPDATE access_requests SET status='rejected',decided_at=?,decided_by=? "
                    "WHERE spot_id=? AND role='manager' AND status='pending'",
                    (now, actor_id, spot_id),
                )
                await db.execute(
                    """INSERT INTO spot_memberships(telegram_id,spot_id,role,status,created_at,approved_at,approved_by)
                       VALUES(?,?,'manager','approved',?,?,?)
                       ON CONFLICT(telegram_id,spot_id,role) DO UPDATE SET
                       status='approved',approved_at=excluded.approved_at,approved_by=excluded.approved_by""",
                    (telegram_id, spot_id, now, now, actor_id),
                )
            except aiosqlite.IntegrityError:
                await db.rollback()
                return False
            await db.execute(
                "INSERT INTO audit_log(actor_id,action,details,created_at,spot_id) VALUES(?,?,?,?,?)",
                (actor_id, "ASSIGN_MANAGER", f"Назначен управляющий: {telegram_id}", utc_now(), spot_id),
            )
            await db.commit()
            return True

    async def assign_employee(self, spot_id: int, telegram_id: int, actor_id: int) -> str:
        """Grant employee access; admin globally, manager only within own spot.

        A rejected membership is a revoked historical assignment and does not
        occupy the employee's single active spot slot. Re-granting in the same
        spot restores that membership instead of creating a duplicate.
        """
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            if actor_id != self.admin_id:
                cur = await db.execute(
                    "SELECT 1 FROM spot_memberships WHERE telegram_id=? AND spot_id=? AND role='manager' AND status='approved'",
                    (actor_id, spot_id),
                )
                if not await cur.fetchone():
                    await db.rollback()
                    return "forbidden"
            cur = await db.execute("SELECT active FROM spots WHERE id=?", (spot_id,))
            spot = await cur.fetchone()
            if not spot or not int(spot["active"]):
                await db.rollback()
                return "spot_not_found"
            cur = await db.execute("SELECT 1 FROM users WHERE telegram_id=?", (telegram_id,))
            if not await cur.fetchone():
                await db.rollback()
                return "user_not_found"

            # Pending, approved or blocked membership elsewhere still reserves
            # the employee's single spot. Revoked (rejected) records do not.
            cur = await db.execute(
                "SELECT spot_id,status FROM spot_memberships WHERE telegram_id=? AND role='employee' "
                "AND status IN ('pending','approved','blocked') LIMIT 1",
                (telegram_id,),
            )
            active_assignment = await cur.fetchone()
            if active_assignment and int(active_assignment["spot_id"]) != spot_id:
                await db.rollback()
                return "already_assigned"
            cur = await db.execute(
                "SELECT status FROM spot_memberships WHERE telegram_id=? AND spot_id=? AND role='employee' LIMIT 1",
                (telegram_id, spot_id),
            )
            same_spot = await cur.fetchone()
            previous_status = str(same_spot["status"]) if same_spot else None
            if previous_status == "approved":
                await db.rollback()
                return "already_member_here"
            now = utc_now()
            try:
                await db.execute(
                    """INSERT INTO spot_memberships(telegram_id,spot_id,role,status,created_at,approved_at,approved_by)
                       VALUES(?,?,'employee','approved',?,?,?)
                       ON CONFLICT(telegram_id,spot_id,role) DO UPDATE SET
                       status='approved',approved_at=excluded.approved_at,approved_by=excluded.approved_by""",
                    (telegram_id, spot_id, now, now, actor_id),
                )
            except aiosqlite.IntegrityError:
                await db.rollback()
                return "conflict"
            await db.execute(
                "UPDATE access_requests SET status='approved',decided_at=?,decided_by=? "
                "WHERE telegram_id=? AND spot_id=? AND role='employee' AND status='pending'",
                (now, actor_id, telegram_id, spot_id),
            )
            await db.execute(
                "INSERT INTO audit_log(actor_id,action,details,created_at,spot_id) VALUES(?,?,?,?,?)",
                (actor_id, "GRANT_EMPLOYEE", f"Выдан доступ сотруднику Telegram ID {telegram_id}", now, spot_id),
            )
            await db.commit()
            return "restored" if previous_status in {"blocked", "rejected"} else "created"

    async def set_membership_status(self, telegram_id: int, spot_id: int, role: str, status: str, actor_id: int) -> bool:
        if role not in {"manager", "employee"} or status not in {"approved", "blocked", "rejected"}:
            return False
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            if role == "manager":
                if actor_id != self.admin_id:
                    await db.rollback()
                    return False
            elif actor_id != self.admin_id:
                cur = await db.execute(
                    "SELECT 1 FROM spot_memberships WHERE telegram_id=? AND spot_id=? AND role='manager' AND status='approved'",
                    (actor_id, spot_id),
                )
                if not await cur.fetchone():
                    await db.rollback()
                    return False
            cur = await db.execute("SELECT active FROM spots WHERE id=?", (spot_id,))
            spot = await cur.fetchone()
            if not spot or (status == "approved" and not int(spot["active"])):
                await db.rollback()
                return False
            if role == "manager" and status == "approved":
                cur = await db.execute(
                    "SELECT 1 FROM spot_memberships WHERE spot_id=? AND role='manager' AND status='approved' AND telegram_id<>?",
                    (spot_id, telegram_id),
                )
                if await cur.fetchone():
                    await db.rollback()
                    return False
            if role == "employee" and status == "approved":
                cur = await db.execute(
                    "SELECT 1 FROM spot_memberships WHERE telegram_id=? AND role='employee' AND status IN ('pending','approved','blocked') AND spot_id<>?",
                    (telegram_id, spot_id),
                )
                if await cur.fetchone():
                    await db.rollback()
                    return False
            try:
                cur = await db.execute(
                    "UPDATE spot_memberships SET status=?,approved_at=?,approved_by=? WHERE telegram_id=? AND spot_id=? AND role=?",
                    (status, utc_now() if status == "approved" else None, actor_id if status == "approved" else None,
                     telegram_id, spot_id, role),
                )
            except aiosqlite.IntegrityError:
                await db.rollback()
                return False
            if cur.rowcount:
                action = (
                    "GRANT_MANAGER" if role == "manager" and status == "approved" else
                    "REVOKE_MANAGER" if role == "manager" and status == "rejected" else
                    "BLOCK_MANAGER" if role == "manager" and status == "blocked" else
                    "GRANT_EMPLOYEE" if role == "employee" and status == "approved" else
                    "REVOKE_EMPLOYEE" if role == "employee" and status == "rejected" else
                    "BLOCK_EMPLOYEE" if role == "employee" and status == "blocked" else
                    "UPDATE_ACCESS"
                )
                now = utc_now()
                await db.execute(
                    "INSERT INTO audit_log(actor_id,action,details,created_at,spot_id) VALUES(?,?,?,?,?)",
                    (actor_id, action, f"Пользователь Telegram ID {telegram_id}; роль: {role}; статус: {status}", now, spot_id),
                )
                if status in {"approved", "rejected"}:
                    request_status = "approved" if status == "approved" else "rejected"
                    await db.execute(
                        "UPDATE access_requests SET status=?,decided_at=?,decided_by=? "
                        "WHERE telegram_id=? AND spot_id=? AND role=? AND status='pending'",
                        (request_status, now, actor_id, telegram_id, spot_id, role),
                    )
                if status != "approved":
                    await db.execute(
                        "UPDATE users SET active_mode=NULL,active_spot_id=NULL "
                        "WHERE telegram_id=? AND active_spot_id=? AND active_mode=?",
                        (telegram_id, spot_id, role),
                    )
            await db.commit()
            return cur.rowcount > 0

    async def get_context(self, telegram_id: int) -> dict[str, Any] | None:
        user = await self.get_user(telegram_id)
        if not user:
            return None
        return {"mode": user.get("active_mode"), "spot_id": user.get("active_spot_id")}

    async def set_context(self, telegram_id: int, mode: str, spot_id: int | None = None) -> bool:
        if mode == "admin":
            if telegram_id != self.admin_id:
                return False
            spot_id = None
        elif mode in {"manager", "employee"}:
            if spot_id is None:
                return False
            async with self.connect() as db:
                cur = await db.execute(
                    "SELECT 1 FROM spot_memberships WHERE telegram_id=? AND spot_id=? AND role=? AND status='approved'",
                    (telegram_id, spot_id, mode),
                )
                if not await cur.fetchone():
                    return False
        else:
            return False
        async with self.connect() as db:
            await db.execute("UPDATE users SET active_mode=?,active_spot_id=? WHERE telegram_id=?", (mode, spot_id, telegram_id))
            await db.commit()
            return True

    async def clear_context(self, telegram_id: int) -> None:
        async with self.connect() as db:
            await db.execute("UPDATE users SET active_mode=NULL,active_spot_id=NULL WHERE telegram_id=?", (telegram_id,))
            await db.commit()

    async def spot_summary(self, spot_id: int) -> dict[str, Any]:
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT s.id,s.name,
                   (SELECT COUNT(*) FROM suppliers sp WHERE sp.spot_id=s.id AND sp.active=1) AS suppliers_count,
                   (SELECT COUNT(*) FROM products p JOIN suppliers sp ON sp.id=p.supplier_id WHERE sp.spot_id=s.id AND sp.active=1 AND p.active=1) AS products_count,
                   (SELECT COUNT(*) FROM stoplist st JOIN products p ON p.id=st.product_id JOIN suppliers sp ON sp.id=p.supplier_id WHERE sp.spot_id=s.id AND st.status='active') AS stopped_count,
                   (SELECT COUNT(*) FROM spot_memberships m WHERE m.spot_id=s.id AND m.role='employee' AND m.status='approved') AS employees_count,
                   (SELECT COUNT(*) FROM spot_memberships m WHERE m.spot_id=s.id AND m.role='manager' AND m.status='approved') AS managers_count
                   FROM spots s WHERE s.id=?""", (spot_id,)
            )
            row = await cur.fetchone()
            result = dict(row) if row else {}
            cur = await db.execute(
                "SELECT u.full_name,u.username,u.telegram_id FROM spot_memberships m JOIN users u ON u.telegram_id=m.telegram_id "
                "WHERE m.spot_id=? AND m.role='manager' AND m.status='approved' LIMIT 1", (spot_id,)
            )
            manager = await cur.fetchone()
            result["manager"] = dict(manager) if manager else None
            return result

    # ------------------------------------------------------------------
    # Catalogue and stop-list methods — every call is scoped to one spot.
    # ------------------------------------------------------------------

    async def add_supplier(self, spot_id: int, name: str, actor_id: int) -> str:
        clean = " ".join(str(name or "").split())
        key = normalize_catalog_name(clean)
        if not key:
            return "empty_name"
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute("SELECT id,name,active FROM suppliers WHERE spot_id=? ORDER BY id", (spot_id,))
            for row in await cur.fetchall():
                if normalize_catalog_name(row["name"]) == key:
                    if row["active"]:
                        return "duplicate"
                    await db.execute("UPDATE suppliers SET active=1 WHERE id=? AND spot_id=?", (row["id"], spot_id))
                    await self._audit(db, actor_id, spot_id, "RESTORE_SUPPLIER", None, f"Поставщик: {row['name']}")
                    await db.commit()
                    return "restored"
            try:
                await db.execute("INSERT INTO suppliers(name,active,spot_id) VALUES(?,1,?)", (clean, spot_id))
            except aiosqlite.IntegrityError:
                return "duplicate"
            await self._audit(db, actor_id, spot_id, "CREATE_SUPPLIER", None, f"Поставщик: {clean}")
            await db.commit()
            return "created"

    async def add_product_to_catalog(self, spot_id: int, supplier_id: int, name: str, actor_id: int) -> str:
        clean = " ".join(str(name or "").split())
        key = normalize_catalog_name(clean)
        if not key:
            return "empty_name"
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute("SELECT id FROM suppliers WHERE id=? AND spot_id=? AND active=1", (supplier_id, spot_id))
            if not await cur.fetchone():
                return "supplier_not_found"
            cur = await db.execute("SELECT id,name,active FROM products WHERE supplier_id=? ORDER BY id", (supplier_id,))
            for row in await cur.fetchall():
                if normalize_catalog_name(row["name"]) == key:
                    if row["active"]:
                        return "duplicate"
                    await db.execute("UPDATE products SET active=1 WHERE id=?", (row["id"],))
                    await self._audit(db, actor_id, spot_id, "RESTORE_PRODUCT", row["id"], "Продукция восстановлена в каталоге")
                    await db.commit()
                    return "restored"
            try:
                cur = await db.execute("INSERT INTO products(supplier_id,name,category,active) VALUES(?,?,NULL,1)", (supplier_id, clean))
            except aiosqlite.IntegrityError:
                return "duplicate"
            await self._audit(db, actor_id, spot_id, "CREATE_PRODUCT", cur.lastrowid, "Продукция добавлена вручную в каталог")
            await db.commit()
            return "created"

    async def suppliers_with_products(self, spot_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT DISTINCT s.id,s.name FROM suppliers s JOIN products p ON p.supplier_id=s.id AND p.active=1
                   WHERE s.spot_id=? AND s.active=1 ORDER BY s.name COLLATE NOCASE""", (spot_id,)
            )
            return [dict(r) for r in await cur.fetchall()]

    async def supplier_delete_summary(self, spot_id: int, supplier_id: int) -> dict[str, Any] | None:
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT s.id,s.name,COUNT(DISTINCT p.id) AS products_count,
                   COUNT(DISTINCT CASE WHEN st.id IS NOT NULL THEN p.id END) AS stopped_count
                   FROM suppliers s LEFT JOIN products p ON p.supplier_id=s.id AND p.active=1
                   LEFT JOIN stoplist st ON st.product_id=p.id AND st.status='active'
                   WHERE s.id=? AND s.spot_id=? AND s.active=1 GROUP BY s.id,s.name""", (supplier_id, spot_id)
            )
            row = await cur.fetchone()
            return dict(row) if row else None

    async def delete_product_from_catalog(self, spot_id: int, product_id: int, actor_id: int) -> str:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute(
                """SELECT p.name,p.active,s.name AS supplier FROM products p JOIN suppliers s ON s.id=p.supplier_id
                   WHERE p.id=? AND s.spot_id=? AND p.active=1 AND s.active=1""", (product_id, spot_id)
            )
            product = await cur.fetchone()
            if not product:
                return "not_found"
            cur = await db.execute("SELECT 1 FROM stoplist WHERE product_id=? AND status='active' LIMIT 1", (product_id,))
            if await cur.fetchone():
                return "active_stop"
            await db.execute("UPDATE products SET active=0 WHERE id=?", (product_id,))
            await self._audit(db, actor_id, spot_id, "DELETE_PRODUCT", product_id, f"Поставщик: {product['supplier']}")
            await db.commit()
            return "deleted"

    async def delete_supplier_from_catalog(self, spot_id: int, supplier_id: int, actor_id: int) -> str:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute("SELECT id,name FROM suppliers WHERE id=? AND spot_id=? AND active=1", (supplier_id, spot_id))
            supplier = await cur.fetchone()
            if not supplier:
                return "not_found"
            cur = await db.execute(
                """SELECT COUNT(DISTINCT p.id) FROM products p JOIN stoplist st ON st.product_id=p.id AND st.status='active'
                   WHERE p.supplier_id=? AND p.active=1""", (supplier_id,)
            )
            stopped_count = int((await cur.fetchone())[0])
            if stopped_count:
                return "active_stops"
            cur = await db.execute("SELECT COUNT(*) FROM products WHERE supplier_id=? AND active=1", (supplier_id,))
            products_count = int((await cur.fetchone())[0])
            await db.execute("UPDATE products SET active=0 WHERE supplier_id=? AND active=1", (supplier_id,))
            await db.execute("UPDATE suppliers SET active=0 WHERE id=?", (supplier_id,))
            await self._audit(db, actor_id, spot_id, "DELETE_SUPPLIER", None, f"Поставщик: {supplier['name']}; скрыто товаров: {products_count}")
            await db.commit()
            return "deleted"

    async def supplier_by_name(self, spot_id: int, name: str) -> dict[str, Any] | None:
        key = normalize_catalog_name(name)
        async with self.connect() as db:
            cur = await db.execute("SELECT id,name FROM suppliers WHERE spot_id=? AND active=1", (spot_id,))
            for row in await cur.fetchall():
                if normalize_catalog_name(row["name"]) == key:
                    return dict(row)
        return None

    async def catalog_for_supplier(self, spot_id: int, supplier_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT p.id AS product_id,p.name AS product,CASE WHEN st.id IS NULL THEN 0 ELSE 1 END AS is_stopped
                   FROM products p JOIN suppliers s ON s.id=p.supplier_id
                   LEFT JOIN stoplist st ON st.product_id=p.id AND st.status='active'
                   WHERE p.supplier_id=? AND s.spot_id=? AND p.active=1 AND s.active=1
                   ORDER BY p.name COLLATE NOCASE""", (supplier_id, spot_id)
            )
            return [dict(r) for r in await cur.fetchall()]

    async def suppliers(self, spot_id: int, only_with_stopped: bool = False) -> list[dict[str, Any]]:
        query = "SELECT id,name FROM suppliers WHERE spot_id=? AND active=1 ORDER BY name COLLATE NOCASE"
        if only_with_stopped:
            query = """SELECT DISTINCT s.id,s.name FROM suppliers s JOIN products p ON p.supplier_id=s.id
                       JOIN stoplist st ON st.product_id=p.id AND st.status='active'
                       WHERE s.spot_id=? AND s.active=1 ORDER BY s.name COLLATE NOCASE"""
        async with self.connect() as db:
            cur = await db.execute(query, (spot_id,))
            return [dict(r) for r in await cur.fetchall()]

    async def products_for_supplier(self, spot_id: int, supplier_id: int, stopped_only: bool = False) -> list[dict[str, Any]]:
        join = "JOIN stoplist st ON st.product_id=p.id AND st.status='active'" if stopped_only else ""
        query = f"""SELECT p.id,p.name,p.category FROM products p JOIN suppliers s ON s.id=p.supplier_id {join}
                    WHERE p.supplier_id=? AND s.spot_id=? AND p.active=1 AND s.active=1 ORDER BY p.name COLLATE NOCASE"""
        async with self.connect() as db:
            cur = await db.execute(query, (supplier_id, spot_id))
            return [dict(r) for r in await cur.fetchall()]

    async def add_to_stop(self, spot_id: int, product_id: int, actor_id: int, reason: str | None = None) -> bool:
        async with self.connect() as db:
            cur = await db.execute(
                "SELECT p.id FROM products p JOIN suppliers s ON s.id=p.supplier_id WHERE p.id=? AND s.spot_id=? AND p.active=1 AND s.active=1",
                (product_id, spot_id),
            )
            if not await cur.fetchone():
                return False
            cur = await db.execute("SELECT id FROM stoplist WHERE product_id=? AND status='active'", (product_id,))
            if await cur.fetchone():
                return False
            cur = await db.execute(
                "INSERT OR IGNORE INTO stoplist(product_id,status,reason,added_by,added_at) VALUES(?,'active',?,?,?)",
                (product_id, reason, actor_id, utc_now()),
            )
            if cur.rowcount == 0:
                return False
            await self._audit(db, actor_id, spot_id, "ADD_STOP", product_id, reason or "Ручное добавление")
            await db.commit()
            return True

    async def remove_from_stop(self, spot_id: int, product_id: int, actor_id: int) -> bool:
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT st.id FROM stoplist st JOIN products p ON p.id=st.product_id JOIN suppliers s ON s.id=p.supplier_id
                   WHERE st.product_id=? AND s.spot_id=? AND st.status='active'""", (product_id, spot_id)
            )
            row = await cur.fetchone()
            if not row:
                return False
            await db.execute("UPDATE stoplist SET status='resolved',removed_by=?,removed_at=? WHERE id=?", (actor_id, utc_now(), row["id"]))
            await self._audit(db, actor_id, spot_id, "REMOVE_STOP", product_id, "Ручное снятие из стоп-листа")
            await db.commit()
            return True

    async def stoplist_grouped(self, spot_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT s.name AS supplier,p.id AS product_id,p.name AS product,p.category,st.reason,st.added_at
                   FROM stoplist st JOIN products p ON p.id=st.product_id JOIN suppliers s ON s.id=p.supplier_id
                   WHERE st.status='active' AND s.spot_id=? ORDER BY s.name COLLATE NOCASE,p.name COLLATE NOCASE""", (spot_id,)
            )
            return [dict(r) for r in await cur.fetchall()]

    async def audit_recent(self, spot_id: int, limit: int = 5000) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT a.*,p.name AS product FROM audit_log a LEFT JOIN products p ON p.id=a.product_id
                   WHERE a.spot_id=? ORDER BY a.id DESC LIMIT ?""", (spot_id, limit)
            )
            return [dict(r) for r in await cur.fetchall()]

    async def employees_chat_ids(self, spot_id: int) -> list[int]:
        async with self.connect() as db:
            cur = await db.execute(
                "SELECT telegram_id FROM spot_memberships WHERE spot_id=? AND role='employee' AND status='approved'",
                (spot_id,),
            )
            return [int(r[0]) for r in await cur.fetchall()]

    async def active_spot_ids(self) -> list[int]:
        async with self.connect() as db:
            cur = await db.execute("SELECT id FROM spots WHERE active=1 ORDER BY id")
            return [int(r[0]) for r in await cur.fetchall()]

    async def _audit(self, db: aiosqlite.Connection, actor_id: int, spot_id: int, action: str, product_id: int | None, details: str | None) -> None:
        await db.execute(
            "INSERT INTO audit_log(actor_id,action,product_id,details,created_at,spot_id) VALUES(?,?,?,?,?,?)",
            (actor_id, action, product_id, details, utc_now(), spot_id),
        )
