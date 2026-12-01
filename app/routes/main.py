
import calendar
from datetime import date, timedelta
from decimal import Decimal

from flask import render_template
from flask_login import login_required, current_user
from sqlalchemy import func
from sqlalchemy.orm import joinedload

from app.routes import main_bp
from app.extensions import db
from app.models import (
    Income,
    Expense,
    Loan,
    LoanPayment,
    SavingsGoal,
    SavingsTransaction,
)


@main_bp.route("/")
@login_required
def dashboard():

    today = date.today()
    month_start = today.replace(day=1)
    user_id = current_user.id

    # Helper: return total amount, or zero if there are no records.
    def get_total(query):
        return query.scalar() or 0

    # ----------------------------------
    # 1. Income
    # ----------------------------------
    total_income = get_total(
        db.session.query(func.coalesce(func.sum(Income.amount), 0))
        .filter(
            Income.user_id == user_id,
            Income.income_date <= today
        )
    )

    monthly_income = get_total(
        db.session.query(func.coalesce(func.sum(Income.amount), 0))
        .filter(
            Income.user_id == user_id,
            Income.income_date >= month_start,
            Income.income_date <= today
        )
    )

    # ----------------------------------
    # 2. Expenses
    # ----------------------------------
    total_expenses = get_total(
        db.session.query(func.coalesce(func.sum(Expense.amount), 0))
        .filter(
            Expense.user_id == user_id,
            Expense.expense_date <= today
        )
    )

    monthly_expenses = get_total(
        db.session.query(func.coalesce(func.sum(Expense.amount), 0))
        .filter(
            Expense.user_id == user_id,
            Expense.expense_date >= month_start,
            Expense.expense_date <= today
        )
    )

    monthly_savings_allocation = max(
        Decimal("0"),
        Decimal(str(monthly_income or 0))
        - Decimal(str(monthly_expenses or 0))
    )

    # ----------------------------------
    # 3. Borrowed and lent loan amounts
    # ----------------------------------
    borrowed_total = get_total(
        db.session.query(func.coalesce(func.sum(Loan.principal_amount), 0))
        .filter(
            Loan.user_id == user_id,
            Loan.direction == "borrowed",
            Loan.loan_date <= today
        )
    )

    lent_total = get_total(
        db.session.query(func.coalesce(func.sum(Loan.principal_amount), 0))
        .filter(
            Loan.user_id == user_id,
            Loan.direction == "lent",
            Loan.loan_date <= today
        )
    )

    # ----------------------------------
    # 4. Actual loan payments
    # ----------------------------------
    borrowed_payments = get_total(
        db.session.query(
            func.coalesce(
                func.sum(
                    LoanPayment.principal_paid +
                    LoanPayment.interest_paid
                ), 0
            )
        )
        .join(Loan, LoanPayment.loan_id == Loan.id)
        .filter(
            Loan.user_id == user_id,
            Loan.direction == "borrowed",
            LoanPayment.payment_date <= today
        )
    )

    borrowed_principal_paid = get_total(
        db.session.query(
            func.coalesce(func.sum(LoanPayment.principal_paid), 0)
        )
        .join(Loan, LoanPayment.loan_id == Loan.id)
        .filter(
            Loan.user_id == user_id,
            Loan.direction == "borrowed",
            LoanPayment.payment_date <= today
        )
    )

    lent_collections = get_total(
        db.session.query(
            func.coalesce(
                func.sum(
                    LoanPayment.principal_paid +
                    LoanPayment.interest_paid
                ), 0
            )
        )
        .join(Loan, LoanPayment.loan_id == Loan.id)
        .filter(
            Loan.user_id == user_id,
            Loan.direction == "lent",
            LoanPayment.payment_date <= today
        )
    )

    # ----------------------------------
    # 5. Savings
    # ----------------------------------
    savings_opening = get_total(
        db.session.query(
            func.coalesce(func.sum(SavingsGoal.opening_balance), 0)
        )
        .filter(SavingsGoal.user_id == user_id)
    )
    activity_totals = (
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
    activity_totals = {
        transaction_type: Decimal(str(amount))
        for transaction_type, amount in activity_totals
    }
    savings_deposits = activity_totals.get("deposit", Decimal("0"))
    savings_withdrawals = activity_totals.get("withdrawal", Decimal("0"))
    all_savings = (
        savings_opening + savings_deposits
        - savings_withdrawals
    )

    # ----------------------------------
    # 6. Opening cash balance
    # ----------------------------------
    opening_cash = (
        current_user.financial_settings.opening_cash_balance
    )

    # ----------------------------------
    # 7. Calculate cash balance
    # ----------------------------------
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

    # ----------------------------------
    # 8. Total available wealth
    # ----------------------------------
    total_available_wealth = cash_balance + all_savings
    outstanding_borrowed_loans = max(
        0,
        borrowed_total - borrowed_principal_paid
    )
    cashflow_scale = max(
        monthly_income,
        monthly_expenses,
        monthly_savings_allocation,
        1
    )

    # Build a six-month chart using the same recorded income and expense data.
    monthly_chart = []
    for months_ago in reversed(range(6)):
        month_index = today.year * 12 + today.month - 1 - months_ago
        chart_year, chart_month_index = divmod(month_index, 12)
        chart_month = chart_month_index + 1
        chart_start = date(chart_year, chart_month, 1)
        if chart_month == 12:
            chart_end = date(chart_year + 1, 1, 1)
        else:
            chart_end = date(chart_year, chart_month + 1, 1)
        chart_end = min(chart_end, today + timedelta(days=1))

        chart_income = get_total(
            db.session.query(func.coalesce(func.sum(Income.amount), 0))
            .filter(
                Income.user_id == user_id,
                Income.income_date >= chart_start,
                Income.income_date < chart_end
            )
        )
        chart_expenses = get_total(
            db.session.query(func.coalesce(func.sum(Expense.amount), 0))
            .filter(
                Expense.user_id == user_id,
                Expense.expense_date >= chart_start,
                Expense.expense_date < chart_end
            )
        )
        monthly_chart.append({
            "label": calendar.month_abbr[chart_month],
            "income": chart_income,
            "expenses": chart_expenses,
        })

    chart_maximum = max(
        (max(month["income"], month["expenses"]) for month in monthly_chart),
        default=0
    ) or 1
    for month in monthly_chart:
        month["income_height"] = max(
            3, float(month["income"] / chart_maximum * 100)
        ) if month["income"] else 0
        month["expenses_height"] = max(
            3, float(month["expenses"] / chart_maximum * 100)
        ) if month["expenses"] else 0

    savings_goals = SavingsGoal.query.filter_by(
        user_id=user_id
    ).order_by(SavingsGoal.id.desc()).limit(3).all()
    goal_activity = (
        db.session.query(
            SavingsTransaction.goal_id,
            SavingsTransaction.transaction_type,
            func.coalesce(func.sum(SavingsTransaction.amount), 0)
        )
        .filter(
            SavingsTransaction.user_id == user_id,
            SavingsTransaction.transaction_date <= today
        )
        .group_by(
            SavingsTransaction.goal_id,
            SavingsTransaction.transaction_type
        )
        .all()
    )
    goal_activity_totals = {}
    for goal_id, transaction_type, amount in goal_activity:
        goal_activity_totals[(goal_id, transaction_type)] = Decimal(str(amount))

    savings_goal_overview = []
    for goal in savings_goals:
        goal_balance = (
            Decimal(str(goal.opening_balance or 0))
            + goal_activity_totals.get((goal.id, "deposit"), Decimal("0"))
            - goal_activity_totals.get((goal.id, "withdrawal"), Decimal("0"))
        )
        target = Decimal(str(goal.target_amount or 0))
        savings_goal_overview.append({
            "name": goal.name,
            "balance": f"¥{goal_balance:,.0f}",
            "progress": min(
                100, max(0, float(goal_balance / target * 100))
            ) if target > 0 else 0,
            "target": f"¥{target:,.0f}",
        })

    borrowed_loan_count = Loan.query.filter_by(
        user_id=user_id,
        direction="borrowed",
        is_active=True
    ).count()

    recent_transactions = []
    recent_incomes = (
        Income.query.options(joinedload(Income.category))
        .filter(Income.user_id == user_id, Income.income_date <= today)
        .order_by(Income.income_date.desc(), Income.created_at.desc(), Income.id.desc())
        .limit(5)
        .all()
    )
    recent_expenses = (
        Expense.query.options(joinedload(Expense.category))
        .filter(Expense.user_id == user_id, Expense.expense_date <= today)
        .order_by(Expense.expense_date.desc(), Expense.created_at.desc(), Expense.id.desc())
        .limit(5)
        .all()
    )
    recent_savings = (
        SavingsTransaction.query.options(joinedload(SavingsTransaction.goal))
        .filter(
            SavingsTransaction.user_id == user_id,
            SavingsTransaction.transaction_date <= today
        )
        .order_by(
            SavingsTransaction.transaction_date.desc(),
            SavingsTransaction.created_at.desc(),
            SavingsTransaction.id.desc()
        )
        .limit(5)
        .all()
    )
    for item in recent_incomes:
        recent_transactions.append({
            "date": item.income_date,
            "created_at": item.created_at,
            "id": item.id,
            "type": "Income",
            "detail": item.category.name if item.category else item.title,
            "description": item.title,
            "amount": f"+¥{item.amount:,.0f}",
            "amount_class": "positive",
        })
    for item in recent_expenses:
        recent_transactions.append({
            "date": item.expense_date,
            "created_at": item.created_at,
            "id": item.id,
            "type": "Expense",
            "detail": item.category.name if item.category else item.title,
            "description": item.title,
            "amount": f"-¥{item.amount:,.0f}",
            "amount_class": "negative",
        })
    for item in recent_savings:
        is_deposit = item.transaction_type == "deposit"
        recent_transactions.append({
            "date": item.transaction_date,
            "created_at": item.created_at,
            "id": item.id,
            "type": "Savings",
            "detail": item.goal.name if item.goal else "Savings",
            "description": item.note or item.transaction_type.title(),
            "amount": (
                f"-¥{item.amount:,.0f}" if is_deposit
                else f"+¥{item.amount:,.0f}"
            ),
            "amount_class": "negative" if is_deposit else "positive",
        })
    recent_transactions.sort(
        key=lambda item: (item["date"], item["created_at"], item["id"]),
        reverse=True
    )
    recent_transactions = recent_transactions[:3]

    # ----------------------------------
    # 9. Display dashboard
    # ----------------------------------
    return render_template(
        "dashboard/index.html",
        user=current_user,
        cash_balance=f"¥{cash_balance:,.0f}",
        monthly_income=f"¥{monthly_income:,.0f}",
        total_available_wealth=f"¥{total_available_wealth:,.0f}",
        monthly_expenses=f"¥{monthly_expenses:,.0f}",
        outstanding_borrowed_loans=f"¥{outstanding_borrowed_loans:,.0f}",
        monthly_income_amount=monthly_income,
        monthly_expenses_amount=monthly_expenses,
        monthly_savings_allocation=monthly_savings_allocation,
        savings_allocation_display=f"¥{monthly_savings_allocation:,.0f}",
        cashflow_scale=cashflow_scale,
        total_savings=f"¥{all_savings:,.0f}",
        monthly_chart=monthly_chart,
        recent_transactions=recent_transactions,
        savings_goal_overview=savings_goal_overview,
        savings_goal_count=SavingsGoal.query.filter_by(user_id=user_id).count(),
        borrowed_loan_count=borrowed_loan_count,
        today=today,
    )
