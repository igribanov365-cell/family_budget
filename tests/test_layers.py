import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "family_budget"))

from database.database import init_db  # noqa: E402
from repositories import account_repository, regular_payment_repository  # noqa: E402
from services import (  # noqa: E402
    account_service, auth_service, category_service, regular_payment_service,
    report_service, transaction_service, user_service,
)
from services.errors import ServiceError  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("FAMILY_BUDGET_DB", str(tmp_path / "test.db"))
    init_db(force=True)


def head():
    return auth_service.authenticate("papa", "1234")


def mama():
    return auth_service.authenticate("mama", "1234")


def son():
    return auth_service.authenticate("son", "1234")


def balance(account_id):
    return account_repository.get_by_id(account_id).balance


# ---------- авторизация и пользователи ----------
def test_authentication():
    assert head().role == "Глава"
    assert auth_service.authenticate("papa", "wrong") is None


def test_register_validation():
    auth_service.register("Дочь", "daughter", "pass1", "d@example.com")
    with pytest.raises(ServiceError):
        auth_service.register("Другая", "daughter", "pass2")       # дубликат логина
    with pytest.raises(ServiceError):
        auth_service.register("Тест", "t1", "123")                 # короткий пароль
    with pytest.raises(ServiceError):
        auth_service.register("Тест", "t2", "pass", "bad-email")   # плохой email


def test_user_management_rights():
    with pytest.raises(ServiceError):
        user_service.get_all_users(mama())
    with pytest.raises(ServiceError):
        user_service.delete_user(head(), 2)      # у мамы есть счета и транзакции
    with pytest.raises(ServiceError):
        user_service.update_user(head(), 1, "Папа", None, "Член семьи")  # последний Глава


# ---------- транзакции и баланс счёта ----------
def test_expense_decreases_and_income_increases_balance():
    transaction_service.add_transaction(mama(), 2, 3, 1000, "2026-01-01", "Карта", "хлеб")
    assert balance(2) == 51000
    transaction_service.add_transaction(mama(), 2, 2, 500, "2026-01-02", "Карта", None)
    assert balance(2) == 51500


def test_insufficient_funds():
    with pytest.raises(ServiceError):
        transaction_service.add_transaction(son(), 3, 5, 99999, "2026-01-01", "Наличные", "")
    assert balance(3) == 1500


def test_cannot_use_foreign_account():
    with pytest.raises(ServiceError):
        transaction_service.add_transaction(mama(), 1, 3, 100, "2026-01-01", "Карта", "")


def test_add_transaction_validation():
    with pytest.raises(ServiceError):
        transaction_service.add_transaction(mama(), 2, 3, -5, "2026-01-01", "Карта", "")
    with pytest.raises(ServiceError):
        transaction_service.add_transaction(mama(), 2, 3, 5, "01.01.2026", "Карта", "")
    with pytest.raises(ServiceError):
        transaction_service.add_transaction(mama(), 2, 999, 5, "2026-01-01", "Карта", "")
    with pytest.raises(ServiceError):
        transaction_service.add_transaction(mama(), 2, 3, 5, "2026-01-01", "Бартер", "")


def test_update_recalculates_balance():
    tid = transaction_service.add_transaction(mama(), 2, 3, 1000, "2026-01-01", "Карта", "")
    assert balance(2) == 51000
    # расход 1000 -> расход 400: баланс +600
    transaction_service.update_transaction(mama(), tid, 3, 400, "2026-01-01", "Карта", "")
    assert balance(2) == 51600
    # расход -> доход той же суммы: баланс +800
    transaction_service.update_transaction(mama(), tid, 2, 400, "2026-01-01", "Карта", "")
    assert balance(2) == 52400


def test_delete_reverts_balance_and_blocks_negative():
    tid = transaction_service.add_transaction(mama(), 2, 3, 1000, "2026-01-01", "Карта", "")
    transaction_service.delete_transaction(mama(), tid)
    assert balance(2) == 52000
    with pytest.raises(ServiceError):
        transaction_service.delete_transaction(head(), 1)  # зарплата папы 80000 — баланс уйдёт в минус


def test_visibility_and_edit_rights():
    mine = transaction_service.get_transactions(mama())
    assert mine and all(t.user_id == mama().user_id for t in mine)
    assert len(transaction_service.get_transactions(head())) == 6
    with pytest.raises(ServiceError):
        transaction_service.delete_transaction(mama(), 1)   # транзакция папы


# ---------- категории ----------
def test_categories_rules():
    with pytest.raises(ServiceError):
        category_service.create_category(mama(), "Спорт", "Расход")
    sport = category_service.create_category(head(), "Спорт", "Расход")
    category_service.create_category(head(), "Бассейн", "Расход", parent_id=sport)
    with pytest.raises(ServiceError):
        category_service.create_category(head(), "спорт", "Расход")                  # дубликат
    with pytest.raises(ServiceError):
        category_service.create_category(head(), "Премия", "Доход", parent_id=sport)  # другой тип
    with pytest.raises(ServiceError):
        category_service.create_category(head(), "Ласты", "Расход", parent_id=6)      # 3-й уровень


def test_cannot_delete_used_category():
    with pytest.raises(ServiceError):
        category_service.delete_category(head(), 1)   # есть транзакции
    with pytest.raises(ServiceError):
        category_service.delete_category(head(), 5)   # есть подкатегория
    new_id = category_service.create_category(head(), "Прочее", "Расход")
    category_service.delete_category(head(), new_id)


# ---------- счета ----------
def test_accounts_rules():
    assert [a.user_id for a in account_service.get_accounts(mama())] == [2]
    assert len(account_service.get_accounts(head())) == 4
    with pytest.raises(ServiceError):
        account_service.create_account(mama(), "Чужой", 0, "RUB", owner_id=1)
    with pytest.raises(ServiceError):
        account_service.create_account(mama(), "Карта мамы", 0)   # дубликат названия
    new_id = account_service.create_account(mama(), "Накопления", 100, "usd")
    assert account_repository.get_by_id(new_id).currency == "USD"
    account_service.delete_account(mama(), new_id)
    with pytest.raises(ServiceError):
        account_service.delete_account(mama(), 2)             # есть транзакции
    with pytest.raises(ServiceError):
        account_service.delete_account(mama(), 1)             # чужой счёт


# ---------- регулярные платежи ----------
def test_add_months_end_of_month():
    assert regular_payment_service.add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert regular_payment_service.add_months(date(2026, 12, 15), 1) == date(2027, 1, 15)


def test_execute_regular_payment():
    today = date(2026, 5, 20)
    tid = regular_payment_service.execute_payment(head(), 1, 1, "Карта", today=today)
    assert tid
    assert balance(1) == 72000 - 8000
    nxt = regular_payment_repository.get_by_id(1).next_date
    assert nxt > today.isoformat() and nxt.endswith("-10")
    with pytest.raises(ServiceError):
        regular_payment_service.execute_payment(head(), 2, 1, "Карта")   # платёж мамы


def test_regular_payment_validation_and_rights():
    with pytest.raises(ServiceError):
        regular_payment_service.create_payment(mama(), 3, 100, "год", "2026-01-01")
    with pytest.raises(ServiceError):
        regular_payment_service.delete_payment(mama(), 1)   # платёж папы
    new_id = regular_payment_service.create_payment(mama(), 3, 100, "неделя", "2026-01-01")
    regular_payment_service.delete_payment(mama(), new_id)


# ---------- отчёт ----------
def test_report_scopes():
    r = report_service.get_report(head())
    assert (r["income"], r["expense"], r["balance"]) == (157000, 38000, 119000)
    assert r["accounts_total"] == 128500
    m = report_service.get_report(mama())
    assert (m["income"], m["expense"]) == (77000, 25000)
    assert m["accounts_total"] == 52000
