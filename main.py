import os
from typing import List, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader
from fastmcp import FastMCP
from pydantic import BaseModel, Field

from db import (
    Budget, BudgetRepository, Expense,
    ExpenseRepository, User, UserRepository, init_db,
)

init_db()

app = FastAPI(title="Expense Tracker API", description="Multi-user expense tracking with API key auth")

ADMIN_KEY = os.environ.get("ADMIN_KEY", "admin-change-me-in-production")
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_current_user(api_key: str = Security(_api_key_header)) -> User:
    if not api_key:
        raise HTTPException(status_code=401, detail="Missing X-API-Key header.")
    user = UserRepository.get_by_api_key(api_key)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid API key.")
    return user


def require_admin(api_key: str = Security(_api_key_header)) -> None:
    if api_key != ADMIN_KEY:
        raise HTTPException(status_code=403, detail="Admin key required.")

class ExpenseCreate(BaseModel):
    amount: float = Field(..., gt=0)
    category: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    date: Optional[str] = None
    tags: Optional[List[str]] = Field(default_factory=list)
    currency: str = Field("USD", max_length=3)
    notes: str = ""


class ExpenseUpdate(BaseModel):
    amount: Optional[float] = Field(None, gt=0)
    category: Optional[str] = Field(None, min_length=1)
    description: Optional[str] = Field(None, min_length=1)
    date: Optional[str] = None
    tags: Optional[List[str]] = None
    currency: Optional[str] = Field(None, max_length=3)
    notes: Optional[str] = None


class BudgetCreate(BaseModel):
    category: str = Field(..., min_length=1)
    limit_amount: float = Field(..., gt=0)
    period: Literal["daily", "weekly", "monthly", "yearly"] = "monthly"
    currency: str = Field("USD", max_length=3)


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=1, description="Your display name")
    email: str = Field(..., description="Your email address")
    password: str = Field(..., min_length=8, description="Password (min 8 characters)")


class LoginRequest(BaseModel):
    email: str
    password: str


@app.post("/register/", summary="Register and get your API key", tags=["Auth"])
def register(body: RegisterRequest) -> dict:
    try:
        user = UserRepository.create(body.name, body.email, body.password)
    except Exception:
        raise HTTPException(status_code=400, detail="Name or email is already taken.")
    return {
        "message": "Registered! Save your API key — use it in X-API-Key header for all requests.",
        "name": user.name,
        "email": user.email,
        "api_key": user.api_key,
    }


@app.post("/login/", summary="Login and retrieve your API key", tags=["Auth"])
def login(body: LoginRequest) -> dict:
    user = UserRepository.get_by_credentials(body.email, body.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    return {
        "message": "Login successful.",
        "name": user.name,
        "email": user.email,
        "api_key": user.api_key,
    }

@app.post("/users/", summary="Create a new user and generate their API key", tags=["Admin"])
def create_user(name: str, _: None = Depends(require_admin)) -> dict:
    user = UserRepository.create(name)
    return {"id": user.id, "name": user.name, "api_key": user.api_key}


@app.get("/users/", summary="List all users", tags=["Admin"])
def list_users(_: None = Depends(require_admin)) -> List[dict]:
    return [u.model_dump() for u in UserRepository.list()]


@app.delete("/users/{user_id}", summary="Delete a user and all their data", tags=["Admin"])
def delete_user(user_id: int, _: None = Depends(require_admin)) -> dict:
    if not UserRepository.delete(user_id):
        raise HTTPException(status_code=404, detail=f"User {user_id} not found.")
    return {"message": f"User {user_id} deleted."}


@app.post("/expenses/", summary="Add a new expense", tags=["Expenses"])
def add_expense(body: ExpenseCreate, user: User = Depends(get_current_user)) -> dict:
    expense = Expense(**body.model_dump())
    saved = ExpenseRepository.add(expense, user_id=user.id)
    return {"message": f"Expense #{saved.id} added.", "id": saved.id}


@app.get("/expenses/", summary="List and filter your expenses", tags=["Expenses"])
def list_expenses(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    category: Optional[str] = None,
    tags: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    search: Optional[str] = None,
    limit: int = 50,
    user: User = Depends(get_current_user),
) -> List[dict]:
    tag_list = tags.split(",") if tags else None
    expenses = ExpenseRepository.list(
        user.id,
        start_date=start_date, end_date=end_date, category=category,
        tags=tag_list, min_amount=min_amount, max_amount=max_amount,
        search=search, limit=limit,
    )
    return [e.model_dump() for e in expenses]


@app.patch("/expenses/{expense_id}", summary="Update an existing expense", tags=["Expenses"])
def update_expense(expense_id: int, body: ExpenseUpdate, user: User = Depends(get_current_user)) -> dict:
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(status_code=400, detail="No fields provided to update.")
    if not ExpenseRepository.update(expense_id, user.id, **fields):
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found.")
    return {"message": f"Expense #{expense_id} updated."}


@app.delete("/expenses/{expense_id}", summary="Delete an expense", tags=["Expenses"])
def delete_expense(expense_id: int, user: User = Depends(get_current_user)) -> dict:
    if not ExpenseRepository.delete(expense_id, user.id):
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found.")
    return {"message": f"Expense #{expense_id} deleted."}


@app.get("/expenses/summary/", summary="Get aggregated spending summary", tags=["Expenses"])
def get_expense_summary(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    group_by: Literal["category", "date", "month"] = "category",
    user: User = Depends(get_current_user),
) -> List[dict]:
    return ExpenseRepository.summary(user.id, start_date=start_date, end_date=end_date, group_by=group_by)


@app.get("/categories/", summary="Get all your unique categories", tags=["Expenses"])
def get_categories(user: User = Depends(get_current_user)) -> List[str]:
    return ExpenseRepository.get_categories(user.id)


@app.post("/budgets/", summary="Set or update a budget", tags=["Budgets"])
def set_budget(body: BudgetCreate, user: User = Depends(get_current_user)) -> dict:
    saved = BudgetRepository.set(Budget(**body.model_dump()), user_id=user.id)
    return {"message": f"Budget set for '{saved.category}' ({saved.period})."}


@app.get("/budgets/", summary="List all your budgets", tags=["Budgets"])
def list_budgets(user: User = Depends(get_current_user)) -> List[dict]:
    return [b.model_dump() for b in BudgetRepository.list(user.id)]


@app.delete("/budgets/{budget_id}", summary="Delete a budget", tags=["Budgets"])
def delete_budget(budget_id: int, user: User = Depends(get_current_user)) -> dict:
    if not BudgetRepository.delete(budget_id, user.id):
        raise HTTPException(status_code=404, detail=f"Budget #{budget_id} not found.")
    return {"message": f"Budget #{budget_id} deleted."}


@app.get("/budgets/status/", summary="Check spending vs budget limits", tags=["Budgets"])
def get_budget_status(user: User = Depends(get_current_user)) -> List[dict]:
    return [s.model_dump() for s in BudgetRepository.get_status(user.id)]


import os

_local_api_key = os.environ.get("EXPENSE_API_KEY", "")
mcp = FastMCP.from_fastapi(
    app,
    name="ExpenseTrackerMCP",
    httpx_client_kwargs={"headers": {"X-API-Key": _local_api_key}} if _local_api_key else {},
)

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "api":
        import uvicorn
        uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
    else:
        mcp.run()
