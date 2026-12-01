
import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from flask import render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.routes import savings_bp
from app.models import SavingsGoal, SavingsTransaction


# --------------------------------------------------
# Helper: Calculate the current balance of a goal
# --------------------------------------------------
def get_goal_balance(goal):

    deposits = (
        db.session.query(db.func.coalesce(db.func.sum(SavingsTransaction.amount), 0))
        .filter_by(
            goal_id=goal.id,
            user_id=current_user.id,
            transaction_type="deposit"
        )
        .scalar()
    )

    withdrawals = (
        db.session.query(db.func.coalesce(db.func.sum(SavingsTransaction.amount), 0))
        .filter_by(
            goal_id=goal.id,
            user_id=current_user.id,
            transaction_type="withdrawal"
        )
        .scalar()
    )

    opening_balance = goal.opening_balance or Decimal("0")

    return (
        Decimal(str(opening_balance))
        + Decimal(str(deposits))
        - Decimal(str(withdrawals))
    )


def validate_goal_form():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    target_date_text = request.form.get("target_date", "").strip()

    try:
        target_amount = Decimal(
            request.form.get("target_amount", "0").strip()
        )
        opening_balance = Decimal(
            request.form.get("opening_balance", "0").strip() or "0"
        )
        if not target_amount.is_finite() or not opening_balance.is_finite():
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        return None, "Please enter valid amounts."

    try:
        target_date = (
            date.fromisoformat(target_date_text)
            if target_date_text else None
        )
    except ValueError:
        return None, "Please enter a valid target date."

    if not name:
        return None, "Please enter a savings goal name."

    if target_amount <= 0:
        return None, "Target amount must be greater than zero."

    if opening_balance < 0:
        return None, "Opening balance cannot be negative."

    return {
        "name": name,
        "description": description,
        "target_amount": target_amount,
        "opening_balance": opening_balance,
        "target_date": target_date,
    }, None


# --------------------------------------------------
# Savings Goals: List
# --------------------------------------------------
@savings_bp.route("/")
@login_required
def index():
    today = date.today()
    goals = SavingsGoal.query.filter_by(
        user_id=current_user.id
    ).order_by(SavingsGoal.id.desc()).all()

    goal_balances = {
        goal.id: get_goal_balance(goal)
        for goal in goals
    }

    goal_cards = []
    for goal in goals:
        balance = goal_balances[goal.id]
        target = Decimal(str(goal.target_amount or 0))
        goal_cards.append({
            "goal": goal,
            "balance": balance,
            "progress": min(
                max(float(balance / target * 100), 0),
                100
            ) if target else 0,
            "remaining": max(target - balance, Decimal("0")),
            "complete": target > 0 and balance >= target,
        })

    total_savings = sum(goal_balances.values(), Decimal("0"))
    transactions = (
        SavingsTransaction.query
        .options(joinedload(SavingsTransaction.goal))
        .filter(
            SavingsTransaction.user_id == current_user.id,
            SavingsTransaction.transaction_date <= today
        )
        .order_by(
            SavingsTransaction.transaction_date.desc(),
            SavingsTransaction.id.desc()
        )
        .all()
    )

    monthly_flows = defaultdict(lambda: Decimal("0"))
    for transaction in transactions:
        amount = Decimal(str(transaction.amount))
        if transaction.transaction_type == "withdrawal":
            amount = -amount
        key = (
            transaction.transaction_date.year,
            transaction.transaction_date.month
        )
        monthly_flows[key] += amount

    current_month_flow = monthly_flows[(today.year, today.month)]
    month_index = today.year * 12 + today.month - 1
    previous_month_index = month_index - 1
    previous_year, previous_month_index = divmod(previous_month_index, 12)
    previous_month_flow = monthly_flows[
        (previous_year, previous_month_index + 1)
    ]
    month_change = (
        (current_month_flow - previous_month_flow)
        / previous_month_flow * Decimal("100")
        if previous_month_flow > 0 else None
    )

    trend = []
    for months_ago in reversed(range(12)):
        current_index = month_index - months_ago
        year, month_offset = divmod(current_index, 12)
        month = month_offset + 1
        month_end = min(
            date(year, month, calendar.monthrange(year, month)[1]),
            today
        )
        opening_total = sum(
            (
                Decimal(str(goal.opening_balance or 0))
                for goal in goals
                if goal.created_at.date() <= month_end
            ),
            Decimal("0")
        )
        activity_total = sum(
            (
                Decimal(str(transaction.amount))
                * (Decimal("-1") if transaction.transaction_type == "withdrawal" else Decimal("1"))
                for transaction in transactions
                if transaction.transaction_date <= month_end
            ),
            Decimal("0")
        )
        trend.append({
            "label": calendar.month_abbr[month],
            "amount": opening_total + activity_total,
        })

    chart_top = 18
    chart_bottom = 178
    chart_left = 42
    chart_right = 784
    chart_maximum = max(
        (item["amount"] for item in trend),
        default=Decimal("0")
    )
    chart_maximum = max(chart_maximum, Decimal("1"))
    chart_points = []
    for index, item in enumerate(trend):
        x = chart_left + (
            (chart_right - chart_left) * index / (len(trend) - 1)
        )
        y = chart_bottom - (
            float(max(item["amount"], Decimal("0")) / chart_maximum)
            * (chart_bottom - chart_top)
        )
        chart_points.append({
            **item,
            "x": round(x, 2),
            "y": round(y, 2),
        })
    trend_line = " ".join(
        f'{point["x"]},{point["y"]}' for point in chart_points
    )
    trend_area = (
        f'M {chart_points[0]["x"]},{chart_bottom} '
        f'L {trend_line.replace(" ", " L ")} '
        f'L {chart_points[-1]["x"]},{chart_bottom} Z'
    )

    palette = ("#f1bd55", "#31d091", "#6ca9ff", "#d994ff", "#ff8b67", "#78d8dc")
    positive_goals = [
        item for item in goal_cards
        if item["balance"] > 0
    ]
    positive_total = sum(
        (item["balance"] for item in positive_goals),
        Decimal("0")
    )
    category_breakdown = []
    gradient_segments = []
    gradient_position = Decimal("0")
    for index, item in enumerate(
        sorted(positive_goals, key=lambda value: value["balance"], reverse=True)
    ):
        percentage = item["balance"] / positive_total * Decimal("100")
        next_position = gradient_position + percentage
        color = palette[index % len(palette)]
        category_breakdown.append({
            "name": item["goal"].name,
            "amount": item["balance"],
            "percentage": round(float(percentage), 1),
            "color": color,
        })
        gradient_segments.append(
            f"{color} {gradient_position:.2f}% {next_position:.2f}%"
        )
        gradient_position = next_position

    category_gradient = (
        "conic-gradient(" + ", ".join(gradient_segments) + ")"
        if gradient_segments
        else "conic-gradient(#25303c 0% 100%)"
    )

    return render_template(
        "savings/index.html",
        goals=goals,
        goal_cards=goal_cards,
        goal_balances=goal_balances,
        today=today,
        total_savings=total_savings,
        goals_in_progress=sum(not item["complete"] for item in goal_cards),
        current_month_flow=current_month_flow,
        month_change=month_change,
        trend=chart_points,
        trend_line=trend_line,
        trend_area=trend_area,
        category_breakdown=category_breakdown,
        category_gradient=category_gradient,
        recent_transactions=transactions[:6],
        positive_total=positive_total,
    )


# --------------------------------------------------
# Savings Goals: Add
# --------------------------------------------------
@savings_bp.route("/add", methods=["GET", "POST"])
@login_required
def add():

    if request.method == "POST":
        data, error = validate_goal_form()
        if error:
            flash(error, "danger")
            return redirect(url_for("savings.add"))

        goal = SavingsGoal(
            user_id=current_user.id,
            name=data["name"],
            target_amount=data["target_amount"],
            opening_balance=data["opening_balance"],
            target_date=data["target_date"],
            description=data["description"]
        )

        db.session.add(goal)
        db.session.commit()

        flash("Savings goal added successfully!", "success")
        return redirect(url_for("savings.index"))

    return render_template(
        "savings/add.html",
        goal=None,
        today=date.today(),
    )


# --------------------------------------------------
# Savings Goals: Edit
# --------------------------------------------------
@savings_bp.route("/<int:goal_id>/edit", methods=["GET", "POST"])
@login_required
def edit(goal_id):

    goal = SavingsGoal.query.filter_by(
        id=goal_id,
        user_id=current_user.id
    ).first_or_404()

    if request.method == "POST":
        data, error = validate_goal_form()
        if error:
            flash(error, "danger")
            return redirect(url_for("savings.edit", goal_id=goal.id))

        goal.name = data["name"]
        goal.target_amount = data["target_amount"]
        goal.opening_balance = data["opening_balance"]
        goal.target_date = data["target_date"]
        goal.description = data["description"]

        db.session.commit()

        flash("Savings goal updated successfully!", "success")
        return redirect(url_for("savings.index"))

    return render_template(
        "savings/edit.html",
        goal=goal
    )


# --------------------------------------------------
# Savings Goals: Delete
# Only goals without transaction history can be deleted.
# --------------------------------------------------
@savings_bp.route("/<int:goal_id>/delete", methods=["POST"])
@login_required
def delete(goal_id):

    goal = SavingsGoal.query.filter_by(
        id=goal_id,
        user_id=current_user.id
    ).first_or_404()

    has_transactions = SavingsTransaction.query.filter_by(
        goal_id=goal.id,
        user_id=current_user.id
    ).first()

    if has_transactions:
        flash(
            "This goal cannot be deleted because it has transaction history.",
            "danger"
        )
        return redirect(url_for("savings.index"))

    db.session.delete(goal)
    db.session.commit()

    flash("Savings goal deleted successfully!", "success")
    return redirect(url_for("savings.index"))


# --------------------------------------------------
# Savings Goals: Deposit / Withdrawal
# --------------------------------------------------
@savings_bp.route("/<int:goal_id>/transaction", methods=["GET", "POST"])
@login_required
def transaction(goal_id):

    goal = SavingsGoal.query.filter_by(
        id=goal_id,
        user_id=current_user.id
    ).first_or_404()

    current_balance = get_goal_balance(goal)
    today = date.today()

    if request.method == "POST":

        transaction_type = request.form.get("transaction_type", "").strip()
        note = request.form.get("note", "").strip()

        try:
            amount = Decimal(
                request.form.get("amount", "0").strip()
            )

            if not amount.is_finite():
                raise InvalidOperation

        except (InvalidOperation, ValueError):
            flash("Please enter a valid amount.", "danger")
            return redirect(
                url_for("savings.transaction", goal_id=goal.id)
            )

        if transaction_type not in ["deposit", "withdrawal"]:
            flash("Please select a valid transaction type.", "danger")
            return redirect(
                url_for("savings.transaction", goal_id=goal.id)
            )

        if amount <= 0:
            flash("Amount must be greater than zero.", "danger")
            return redirect(
                url_for("savings.transaction", goal_id=goal.id)
            )

        transaction_date_text = request.form.get(
            "transaction_date",
            ""
        ).strip()
        try:
            transaction_date = (
                date.fromisoformat(transaction_date_text)
                if transaction_date_text else today
            )
        except ValueError:
            flash("Please enter a valid transaction date.", "danger")
            return redirect(
                url_for("savings.transaction", goal_id=goal.id)
            )

        if transaction_date > today:
            flash("Transaction date cannot be in the future.", "danger")
            return redirect(
                url_for("savings.transaction", goal_id=goal.id)
            )

        if transaction_type == "withdrawal" and amount > current_balance:
            flash("Withdrawal amount cannot exceed the current balance.", "danger")
            return redirect(
                url_for("savings.transaction", goal_id=goal.id)
            )

        new_transaction = SavingsTransaction(
            user_id=current_user.id,
            goal_id=goal.id,
            transaction_type=transaction_type,
            amount=amount,
            transaction_date=transaction_date,
            note=note
        )

        db.session.add(new_transaction)
        db.session.commit()

        flash("Savings transaction added successfully!", "success")
        return redirect(url_for("savings.index"))

    return render_template(
        "savings/transaction.html",
        goal=goal,
        current_balance=current_balance,
        goals=SavingsGoal.query.filter_by(
            user_id=current_user.id
        ).order_by(
            SavingsGoal.name.asc(),
            SavingsGoal.id.asc()
        ).all(),
        today=today,
    )


# --------------------------------------------------
# Savings Goals: Transaction History
# --------------------------------------------------
@savings_bp.route("/<int:goal_id>/history")
@login_required
def history(goal_id):

    goal = SavingsGoal.query.filter_by(
        id=goal_id,
        user_id=current_user.id
    ).first_or_404()

    transactions = (
        SavingsTransaction.query
        .filter_by(
            goal_id=goal.id,
            user_id=current_user.id
        )
        .order_by(
            SavingsTransaction.transaction_date.desc(),
            SavingsTransaction.id.desc()
        )
        .all()
    )

    current_balance = get_goal_balance(goal)
    balance_after_by_id = {}
    running_balance = Decimal(str(goal.opening_balance or 0))

    for transaction in reversed(transactions):
        amount = Decimal(str(transaction.amount))
        if transaction.transaction_type == "withdrawal":
            running_balance -= amount
        else:
            running_balance += amount
        balance_after_by_id[transaction.id] = running_balance

    history_entries = [
        {
            "transaction": transaction,
            "balance_after": balance_after_by_id[transaction.id],
        }
        for transaction in transactions
    ]

    return render_template(
        "savings/history.html",
        goal=goal,
        transactions=transactions,
        history_entries=history_entries,
        current_balance=current_balance,
        goals=SavingsGoal.query.filter_by(
            user_id=current_user.id
        ).order_by(
            SavingsGoal.name.asc(),
            SavingsGoal.id.asc()
        ).all(),
        today=date.today(),
    )
