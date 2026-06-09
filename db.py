import hashlib
import os
import secrets
import sqlite3
import json
from contextlib import contextmanager
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Literal, List, Dict, Optional

from pydantic import BaseModel, Field, field_validator

# ── Database Path Configuration ────────────────────────────────────────────────

env_db_path = os.environ.get("EXPENSE_DB_PATH")
if env_db_path:
    DB_PATH = Path(env_db_path)
else:
    # Check if the current directory is writable, otherwise use /tmp
    local_path = Path(__file__).parent / "expenses.db"
    try:
        test_file = Path(__file__).parent / ".test_write"
        test_file.touch()
        test_file.unlink()
        DB_PATH = local_path
    except OSError:
        DB_PATH = Path("/tmp/expenses.db")

# Ensure the parent directory exists
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

class User(BaseModel):
    id: int | None = None
    name: str
    email: str
    api_key: str
    created_at: str | None = None


class Expense(BaseModel):
    id: int | None = None
    user_id: int | None = None
    amount: float = Field(..., gt=0)
    category: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    date: str = Field(default_factory=lambda: date.today().isoformat())
    tags: list[str] = Field(default_factory=list)
    currency: str = Field(default="USD", max_length=3)
    notes: str = ""
    created_at: str | None = None
    updated_at: str | None = None

    @field_validator("date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        datetime.fromisoformat(v)
        return v

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, v: str) -> str:
        return v.upper()


class Budget(BaseModel):
    id: int | None = None
    user_id: int | None = None
    category: str = Field(..., min_length=1)
    limit_amount: float = Field(..., gt=0)
    period: Literal["daily", "weekly", "monthly", "yearly"] = "monthly"
    currency: str = Field(default="USD", max_length=3)
    created_at: str | None = None

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, v: str) -> str:
        return v.upper()


class BudgetStatus(BaseModel):
    budget: Budget
    spent: float
    remaining: float
    percentage_used: float
    is_exceeded: bool

@contextmanager
def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                name          TEXT    NOT NULL UNIQUE,
                email         TEXT    NOT NULL UNIQUE,
                password_hash TEXT    NOT NULL,
                password_salt TEXT    NOT NULL,
                api_key       TEXT    NOT NULL UNIQUE,
                created_at    TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS expenses (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL DEFAULT 0,
                amount      REAL    NOT NULL CHECK (amount > 0),
                category    TEXT    NOT NULL,
                description TEXT    NOT NULL,
                date        TEXT    NOT NULL,
                tags        TEXT    NOT NULL DEFAULT '[]',
                currency    TEXT    NOT NULL DEFAULT 'USD',
                notes       TEXT    NOT NULL DEFAULT '',
                created_at  TEXT    NOT NULL,
                updated_at  TEXT    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_expenses_user     ON expenses (user_id);
            CREATE INDEX IF NOT EXISTS idx_expenses_date     ON expenses (date);
            CREATE INDEX IF NOT EXISTS idx_expenses_category ON expenses (category);

            CREATE TABLE IF NOT EXISTS budgets (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id      INTEGER NOT NULL DEFAULT 0,
                category     TEXT    NOT NULL,
                limit_amount REAL    NOT NULL CHECK (limit_amount > 0),
                period       TEXT    NOT NULL DEFAULT 'monthly',
                currency     TEXT    NOT NULL DEFAULT 'USD',
                created_at   TEXT    NOT NULL,
                UNIQUE (user_id, category, period)
            );
        """)

        user_migrations = [
            ("users", "email", "TEXT NOT NULL DEFAULT ''"),
            ("users", "password_hash", "TEXT NOT NULL DEFAULT ''"),
            ("users", "password_salt", "TEXT NOT NULL DEFAULT ''"),
        ]
        for table, col, definition in user_migrations:
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")
            except Exception:
                pass

        for table in ("expenses", "budgets"):
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")
            except Exception:
                pass  


def _hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000).hex()


def _verify_password(password: str, salt: str, stored_hash: str) -> bool:
    return secrets.compare_digest(_hash_password(password, salt), stored_hash)

class UserRepository:

    @staticmethod
    def _to_model(row: sqlite3.Row) -> User:
        d = dict(row)
        d.pop("password_hash", None)  
        d.pop("password_salt", None)
        return User(**d)

    @staticmethod
    def create(name: str, email: str, password: str) -> User:
        salt = secrets.token_hex(32)
        password_hash = _hash_password(password, salt)
        api_key = secrets.token_urlsafe(32)
        now = datetime.utcnow().isoformat()
        with get_connection() as conn:
            cur = conn.execute(
                "INSERT INTO users (name, email, password_hash, password_salt, api_key, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (name.strip(), email.strip().lower(), password_hash, salt, api_key, now),
            )
        return User(id=cur.lastrowid, name=name.strip(), email=email.strip().lower(), api_key=api_key, created_at=now)

    @staticmethod
    def get_by_credentials(email: str, password: str) -> Optional[User]:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE email = ?", (email.strip().lower(),)
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        if not _verify_password(password, d["password_salt"], d["password_hash"]):
            return None
        return UserRepository._to_model(row)

    @staticmethod
    def get_by_api_key(api_key: str) -> Optional[User]:
        with get_connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE api_key = ?", (api_key,)).fetchone()
        return UserRepository._to_model(row) if row else None

    @staticmethod
    def list() -> List[User]:
        with get_connection() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY name").fetchall()
        return [UserRepository._to_model(r) for r in rows]

    @staticmethod
    def delete(user_id: int) -> bool:
        with get_connection() as conn:
            cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        return cur.rowcount > 0


class ExpenseRepository:

    @staticmethod
    def _to_model(row: sqlite3.Row) -> Expense:
        d = dict(row)
        d["tags"] = json.loads(d["tags"])
        return Expense(**d)

    @staticmethod
    def add(expense: Expense, user_id: int) -> Expense:
        now = datetime.utcnow().isoformat()
        with get_connection() as conn:
            cur = conn.execute(
                """INSERT INTO expenses
                   (user_id, amount, category, description, date, tags, currency, notes, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, expense.amount, expense.category.strip(), expense.description.strip(),
                 expense.date, json.dumps(expense.tags), expense.currency, expense.notes, now, now),
            )
            expense.id = cur.lastrowid
            expense.user_id = user_id
            expense.created_at = expense.updated_at = now
        return expense

    @staticmethod
    def get_by_id(expense_id: int, user_id: int) -> Optional[Expense]:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM expenses WHERE id = ? AND user_id = ?", (expense_id, user_id)
            ).fetchone()
        return ExpenseRepository._to_model(row) if row else None

    @staticmethod
    def list(
        user_id: int,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        category: str | None = None,
        tags: list[str] | None = None,
        min_amount: float | None = None,
        max_amount: float | None = None,
        search: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Expense]:
        clauses, params = ["user_id = ?"], [user_id]

        if start_date:
            clauses.append("date >= ?"); params.append(start_date)
        if end_date:
            clauses.append("date <= ?"); params.append(end_date)
        if category:
            clauses.append("LOWER(category) = LOWER(?)"); params.append(category)
        if min_amount is not None:
            clauses.append("amount >= ?"); params.append(min_amount)
        if max_amount is not None:
            clauses.append("amount <= ?"); params.append(max_amount)
        if search:
            clauses.append("(LOWER(description) LIKE LOWER(?) OR LOWER(notes) LIKE LOWER(?))")
            params.extend([f"%{search}%", f"%{search}%"])

        where = "WHERE " + " AND ".join(clauses)
        query = f"SELECT * FROM expenses {where} ORDER BY date DESC, id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with get_connection() as conn:
            rows = conn.execute(query, params).fetchall()

        expenses = [ExpenseRepository._to_model(r) for r in rows]

        if tags:
            tags_lower = {t.lower() for t in tags}
            expenses = [e for e in expenses if tags_lower.intersection(t.lower() for t in e.tags)]

        return expenses

    @staticmethod
    def update(expense_id: int, user_id: int, **fields) -> Optional[Expense]:
        existing = ExpenseRepository.get_by_id(expense_id, user_id)
        if not existing:
            return None
        updated = existing.model_copy(update={**fields, "updated_at": datetime.utcnow().isoformat()})
        with get_connection() as conn:
            conn.execute(
                """UPDATE expenses SET
                   amount=?, category=?, description=?, date=?,
                   tags=?, currency=?, notes=?, updated_at=?
                   WHERE id=? AND user_id=?""",
                (updated.amount, updated.category, updated.description, updated.date,
                 json.dumps(updated.tags), updated.currency, updated.notes,
                 updated.updated_at, expense_id, user_id),
            )
        return updated

    @staticmethod
    def delete(expense_id: int, user_id: int) -> bool:
        with get_connection() as conn:
            cur = conn.execute(
                "DELETE FROM expenses WHERE id = ? AND user_id = ?", (expense_id, user_id)
            )
        return cur.rowcount > 0

    @staticmethod
    def summary(
        user_id: int,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        group_by: Literal["category", "date", "month"] = "category",
    ) -> List[Dict]:
        clauses, params = ["user_id = ?"], [user_id]
        if start_date:
            clauses.append("date >= ?"); params.append(start_date)
        if end_date:
            clauses.append("date <= ?"); params.append(end_date)

        where = "WHERE " + " AND ".join(clauses)
        group_expr = {"category": "category", "month": "strftime('%Y-%m', date)", "date": "date"}[group_by]

        query = f"""
            SELECT {group_expr} AS {group_by},
                   COUNT(*) AS count,
                   ROUND(SUM(amount), 2) AS total,
                   ROUND(AVG(amount), 2) AS average,
                   ROUND(MIN(amount), 2) AS minimum,
                   ROUND(MAX(amount), 2) AS maximum
            FROM expenses {where}
            GROUP BY {group_expr}
            ORDER BY total DESC
        """
        with get_connection() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def get_categories(user_id: int) -> List[str]:
        with get_connection() as conn:
            rows = conn.execute(
                "SELECT DISTINCT category FROM expenses WHERE user_id = ? ORDER BY category",
                (user_id,),
            ).fetchall()
        return [r["category"] for r in rows]


class BudgetRepository:

    @staticmethod
    def _to_model(row: sqlite3.Row) -> Budget:
        return Budget(**dict(row))

    @staticmethod
    def set(budget: Budget, user_id: int) -> Budget:
        now = datetime.utcnow().isoformat()
        with get_connection() as conn:
            cur = conn.execute(
                """INSERT INTO budgets (user_id, category, limit_amount, period, currency, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(user_id, category, period) DO UPDATE SET
                       limit_amount = excluded.limit_amount,
                       currency     = excluded.currency""",
                (user_id, budget.category.strip(), budget.limit_amount, budget.period, budget.currency, now),
            )
            budget.id = cur.lastrowid
            budget.user_id = user_id
            budget.created_at = now
        return budget

    @staticmethod
    def list(user_id: int) -> List[Budget]:
        with get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM budgets WHERE user_id = ? ORDER BY category", (user_id,)
            ).fetchall()
        return [BudgetRepository._to_model(r) for r in rows]

    @staticmethod
    def delete(budget_id: int, user_id: int) -> bool:
        with get_connection() as conn:
            cur = conn.execute(
                "DELETE FROM budgets WHERE id = ? AND user_id = ?", (budget_id, user_id)
            )
        return cur.rowcount > 0

    @staticmethod
    def get_status(user_id: int) -> List[BudgetStatus]:
        budgets = BudgetRepository.list(user_id)
        today = date.today()
        statuses: List[BudgetStatus] = []

        for b in budgets:
            if b.period == "daily":
                start, end = today.isoformat(), today.isoformat()
            elif b.period == "weekly":
                start = (today - timedelta(days=today.weekday())).isoformat()
                end = today.isoformat()
            elif b.period == "monthly":
                start = today.replace(day=1).isoformat()
                end = today.isoformat()
            else:
                start = today.replace(month=1, day=1).isoformat()
                end = today.isoformat()

            expenses = ExpenseRepository.list(
                user_id, start_date=start, end_date=end, category=b.category, limit=10_000
            )
            spent = round(sum(e.amount for e in expenses), 2)
            remaining = round(b.limit_amount - spent, 2)
            pct = round((spent / b.limit_amount) * 100, 2) if b.limit_amount else 0.0

            statuses.append(BudgetStatus(
                budget=b,
                spent=spent,
                remaining=remaining,
                percentage_used=pct,
                is_exceeded=spent > b.limit_amount,
            ))

        return statuses
