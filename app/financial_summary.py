from decimal import Decimal

from sqlalchemy import func

from app.extensions import db
from app.models import (
    Expense,
    Income,
    Loan,
    LoanPayment,
    SavingsGoal,
    SavingsTransaction,
)


ZERO = Decimal("0.00")


def _sum_amount(items, field_name):
    return sum(
        (getattr(item, field_name) or ZERO for item in items),
        ZERO
    )


def get_period_summary(user_id, start_date, end_date):
    incomes = Income.query.filter(
        Income.user_id == user_id,
        Income.income_date >= start_date,
        Income.income_date < end_date
    ).all()
    expenses = Expense.query.filter(
        Expense.user_id == user_id,
        Expense.expense_date >= start_date,
        Expense.expense_date < end_date
    ).all()
    loans = Loan.query.filter(
        Loan.user_id == user_id,
        Loan.loan_date >= start_date,
        Loan.loan_date < end_date
    ).all()
    payments = (
        LoanPayment.query
        .join(Loan, LoanPayment.loan_id == Loan.id)
        .filter(
            Loan.user_id == user_id,
            LoanPayment.payment_date >= start_date,
            LoanPayment.payment_date < end_date
        )
        .all()
    )
    savings_transactions = SavingsTransaction.query.filter(
        SavingsTransaction.user_id == user_id,
        SavingsTransaction.transaction_date >= start_date,
        SavingsTransaction.transaction_date < end_date
    ).all()

    total_income = _sum_amount(incomes, "amount")
    total_expenses = _sum_amount(expenses, "amount")
    borrowed_total = sum(
        (
            loan.principal_amount
            for loan in loans
            if loan.direction == "borrowed"
        ),
        ZERO
    )
    lent_total = sum(
        (
            loan.principal_amount
            for loan in loans
            if loan.direction == "lent"
        ),
        ZERO
    )
    borrowed_repayments = ZERO
    lent_collections = ZERO
    for payment in payments:
        payment_total = (
            payment.principal_paid or ZERO
        ) + (
            payment.interest_paid or ZERO
        )
        if payment.loan.direction == "borrowed":
            borrowed_repayments += payment_total
        else:
            lent_collections += payment_total

    savings_deposits = sum(
        (
            transaction.amount
            for transaction in savings_transactions
            if transaction.transaction_type == "deposit"
        ),
        ZERO
    )
    savings_withdrawals = sum(
        (
            transaction.amount
            for transaction in savings_transactions
            if transaction.transaction_type == "withdrawal"
        ),
        ZERO
    )
    total_cash_in = (
        total_income
        + borrowed_total
        + lent_collections
        + savings_withdrawals
    )
    total_cash_out = (
        total_expenses
        + lent_total
        + borrowed_repayments
        + savings_deposits
    )

    return {
        "total_income": total_income,
        "total_expenses": total_expenses,
        "savings_increase": savings_deposits - savings_withdrawals,
        "net_cash_movement": total_cash_in - total_cash_out,
    }


def get_current_financial_summary(user_id, today, opening_cash):
    def total(query):
        return Decimal(str(query.scalar() or 0))

    total_income = total(
        db.session.query(func.coalesce(func.sum(Income.amount), 0))
        .filter(Income.user_id == user_id, Income.income_date <= today)
    )
    total_expenses = total(
        db.session.query(func.coalesce(func.sum(Expense.amount), 0))
        .filter(Expense.user_id == user_id, Expense.expense_date <= today)
    )
    borrowed_total = total(
        db.session.query(func.coalesce(func.sum(Loan.principal_amount), 0))
        .filter(
            Loan.user_id == user_id,
            Loan.direction == "borrowed",
            Loan.loan_date <= today
        )
    )
    lent_total = total(
        db.session.query(func.coalesce(func.sum(Loan.principal_amount), 0))
        .filter(
            Loan.user_id == user_id,
            Loan.direction == "lent",
            Loan.loan_date <= today
        )
    )
    borrowed_payments = total(
        db.session.query(
            func.coalesce(
                func.sum(LoanPayment.principal_paid + LoanPayment.interest_paid),
                0
            )
        )
        .join(Loan, LoanPayment.loan_id == Loan.id)
        .filter(
            Loan.user_id == user_id,
            Loan.direction == "borrowed",
            LoanPayment.payment_date <= today
        )
    )
    lent_collections = total(
        db.session.query(
            func.coalesce(
                func.sum(LoanPayment.principal_paid + LoanPayment.interest_paid),
                0
            )
        )
        .join(Loan, LoanPayment.loan_id == Loan.id)
        .filter(
            Loan.user_id == user_id,
            Loan.direction == "lent",
            LoanPayment.payment_date <= today
        )
    )
    savings_opening = total(
        db.session.query(func.coalesce(func.sum(SavingsGoal.opening_balance), 0))
        .filter(SavingsGoal.user_id == user_id)
    )
    savings_activity = (
        db.session.query(
            SavingsTransaction.transaction_type,
            func.coalesce(func.sum(SavingsTransaction.amount), 0)
        )
        .filter(
            SavingsTransaction.user_id == user_id,
            SavingsTransaction.transaction_date <= today
        )
        .group_by(SavingsTransaction.transaction_type)
        .all()
    )
    savings_totals = {
        transaction_type: Decimal(str(amount))
        for transaction_type, amount in savings_activity
    }
    savings_deposits = savings_totals.get("deposit", ZERO)
    savings_withdrawals = savings_totals.get("withdrawal", ZERO)
    total_savings = savings_opening + savings_deposits - savings_withdrawals
    opening_cash = opening_cash or ZERO
    cash_balance = (
        opening_cash
        + total_income
        + borrowed_total
        + lent_collections
        - total_expenses
        - lent_total
        - borrowed_payments
        - savings_deposits
        + savings_withdrawals
    )

    return {
        "cash_balance": cash_balance,
        "total_savings": total_savings,
        "total_available_wealth": cash_balance + total_savings,
    }
