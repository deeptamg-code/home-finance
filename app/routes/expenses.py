
import calendar
import csv
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from io import StringIO

from flask import (
    render_template,
    request,
    redirect,
    url_for,
    flash,
    make_response,
)
from flask_login import login_required, current_user
from sqlalchemy import or_
from sqlalchemy.orm import joinedload

from app.routes import expenses_bp
from app.extensions import db
from app.models import Expense, Category


# ==========================================
# Get expense categories
# ==========================================
def get_expense_categories():

    categories = Category.query.filter_by(
        user_id=current_user.id,
        category_type="expense"
    ).all()

    # Create default categories if none exist
    if not categories:

        default_categories = [
            "Food",
            "Transportation",
            "Rent",
            "Utilities",
            "Shopping",
            "Entertainment",
            "Other"
        ]

        for name in default_categories:
            db.session.add(
                Category(
                    user_id=current_user.id,
                    name=name,
                    category_type="expense"
                )
            )

        db.session.commit()

    return (
        Category.query
        .filter_by(
            user_id=current_user.id,
            category_type="expense"
        )
        .order_by(Category.name.asc())
        .all()
    )


# ==========================================
# Validate expense form
# ==========================================
def validate_expense_form():

    title = request.form.get("title", "").strip()
    category_id = request.form.get("category_id", type=int)
    amount_text = request.form.get("amount", "").strip()
    expense_date_text = request.form.get("expense_date", "").strip()
    note = request.form.get("note", "").strip()

    if not title:
        return None, "Please enter an expense title."

    category = Category.query.filter_by(
        id=category_id,
        user_id=current_user.id,
        category_type="expense"
    ).first()

    if not category:
        return None, "Please select a valid expense category."

    try:
        amount = Decimal(amount_text)

        if not amount.is_finite() or amount <= 0:
            raise InvalidOperation

        amount = amount.quantize(Decimal("0.01"))

    except (InvalidOperation, ValueError):
        return None, "Please enter a valid amount greater than zero."

    try:
        expense_date = date.fromisoformat(expense_date_text)

    except ValueError:
        return None, "Please enter a valid expense date."

    return {
        "title": title,
        "category": category,
        "amount": amount,
        "expense_date": expense_date,
        "note": note if note else None
    }, None


# ==========================================
# Expense History
# ==========================================
@expenses_bp.route("/")
@login_required
def index():

    expenses = (
        Expense.query
        .options(joinedload(Expense.category))
        .filter_by(user_id=current_user.id)
        .order_by(
            Expense.expense_date.desc(),
            Expense.id.desc()
        )
        .all()
    )

    today = date.today()
    current_month_start = today.replace(day=1)
    if today.month == 1:
        last_month_start = date(today.year - 1, 12, 1)
    else:
        last_month_start = date(today.year, today.month - 1, 1)
    year_start = date(today.year, 1, 1)

    def amount_for(records):
        return sum(
            (Decimal(str(expense.amount or 0)) for expense in records),
            Decimal("0")
        )

    current_month_expenses = [
        expense for expense in expenses
        if current_month_start <= expense.expense_date <= today
    ]
    last_month_expenses = [
        expense for expense in expenses
        if last_month_start <= expense.expense_date < current_month_start
    ]
    year_to_date_expenses = [
        expense for expense in expenses
        if year_start <= expense.expense_date <= today
    ]

    this_month_total = amount_for(current_month_expenses)
    last_month_total = amount_for(last_month_expenses)
    year_to_date_total = amount_for(year_to_date_expenses)

    if last_month_total:
        month_change = (
            (this_month_total - last_month_total)
            / last_month_total * Decimal("100")
        )
    else:
        month_change = None

    monthly_totals = defaultdict(lambda: Decimal("0"))
    for expense in year_to_date_expenses:
        key = (expense.expense_date.year, expense.expense_date.month)
        monthly_totals[key] += Decimal(str(expense.amount or 0))

    trend = []
    for months_ago in reversed(range(12)):
        month_index = today.year * 12 + today.month - 1 - months_ago
        year, month_index = divmod(month_index, 12)
        month = month_index + 1
        trend.append({
            "label": calendar.month_abbr[month],
            "amount": monthly_totals[(year, month)],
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
            float(item["amount"] / chart_maximum)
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

    category_totals = defaultdict(lambda: Decimal("0"))
    for expense in current_month_expenses:
        category_name = (
            expense.category.name if expense.category else "Uncategorized"
        )
        category_totals[category_name] += Decimal(str(expense.amount or 0))

    palette = ("#f1bd55", "#31d091", "#6ca9ff", "#d994ff", "#ff8b67", "#78d8dc")
    category_breakdown = []
    gradient_segments = []
    gradient_position = Decimal("0")
    if this_month_total:
        for index, (name, amount) in enumerate(
            sorted(category_totals.items(), key=lambda item: item[1], reverse=True)
        ):
            percentage = amount / this_month_total * Decimal("100")
            next_position = gradient_position + percentage
            color = palette[index % len(palette)]
            category_breakdown.append({
                "name": name,
                "amount": amount,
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
        "expenses/index.html",
        expenses=expenses,
        today=today,
        this_month_total=this_month_total,
        last_month_total=last_month_total,
        year_to_date_total=year_to_date_total,
        average_monthly=year_to_date_total / Decimal(today.month),
        month_change=month_change,
        trend=chart_points,
        trend_line=trend_line,
        trend_area=trend_area,
        category_breakdown=category_breakdown,
        category_gradient=category_gradient,
        category_names=sorted({
            expense.category.name
            for expense in expenses
            if expense.category
        }),
    )


@expenses_bp.route("/export")
@login_required
def export_csv():
    expenses_query = (
        Expense.query
        .options(joinedload(Expense.category))
        .filter_by(user_id=current_user.id)
    )

    category_name = request.args.get("category", "").strip()
    if category_name:
        if category_name.casefold() == "uncategorized":
            expenses_query = expenses_query.filter(Expense.category_id.is_(None))
        else:
            expenses_query = expenses_query.filter(
                Expense.category.has(Category.name == category_name)
            )

    search_term = request.args.get("search", "").strip()
    if search_term:
        search_pattern = f"%{search_term}%"
        expenses_query = expenses_query.filter(
            or_(
                Expense.title.ilike(search_pattern),
                Expense.note.ilike(search_pattern),
                Expense.category.has(Category.name.ilike(search_pattern)),
            )
        )

    expenses = expenses_query.order_by(
        Expense.expense_date.desc(),
        Expense.id.desc()
    ).all()

    def safe_csv_value(value):
        value = str(value or "")
        if value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(("Date", "Category", "Description", "Note", "Amount (JPY)"))
    for expense in expenses:
        writer.writerow((
            safe_csv_value(expense.expense_date.isoformat()),
            safe_csv_value(expense.category.name if expense.category else "Uncategorized"),
            safe_csv_value(expense.title),
            safe_csv_value(expense.note),
            safe_csv_value(expense.amount),
        ))

    response = make_response(output.getvalue().encode("utf-8-sig"))
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = (
        f"attachment; filename=expense-history-{date.today().isoformat()}.csv"
    )
    return response


# ==========================================
# Add Expense
# ==========================================
@expenses_bp.route("/add", methods=["GET", "POST"])
@login_required
def add():

    categories = get_expense_categories()

    if request.method == "POST":

        data, error = validate_expense_form()

        if error:
            flash(error, "danger")

            return render_template(
                "expenses/add.html",
                categories=categories,
                expense=None,
                today=date.today(),
            )

        expense = Expense(
            user_id=current_user.id,
            category_id=data["category"].id,
            title=data["title"],
            amount=data["amount"],
            expense_date=data["expense_date"],
            note=data["note"]
        )

        try:
            db.session.add(expense)
            db.session.commit()

            flash("Expense added successfully!", "success")

            return redirect(url_for("expenses.index"))

        except Exception:
            db.session.rollback()

            flash(
                "Could not save expense. Please try again.",
                "danger"
            )

    return render_template(
        "expenses/add.html",
        categories=categories,
        expense=None,
        today=date.today(),
    )


# ==========================================
# Edit Expense
# ==========================================
@expenses_bp.route(
    "/<int:expense_id>/edit",
    methods=["GET", "POST"]
)
@login_required
def edit(expense_id):

    expense = Expense.query.filter_by(
        id=expense_id,
        user_id=current_user.id
    ).first_or_404()

    categories = get_expense_categories()

    if request.method == "POST":

        data, error = validate_expense_form()

        if error:
            flash(error, "danger")

            return render_template(
                "expenses/add.html",
                categories=categories,
                expense=expense,
                today=date.today(),
                page_title="Edit Expense",
                submit_label="Update Expense",
            )

        expense.category_id = data["category"].id
        expense.title = data["title"]
        expense.amount = data["amount"]
        expense.expense_date = data["expense_date"]
        expense.note = data["note"]

        try:
            db.session.commit()

            flash("Expense updated successfully!", "success")

            return redirect(url_for("expenses.index"))

        except Exception:
            db.session.rollback()

            flash(
                "Could not update expense. Please try again.",
                "danger"
            )

    return render_template(
        "expenses/add.html",
        categories=categories,
        expense=expense,
        today=date.today(),
        page_title="Edit Expense",
        submit_label="Update Expense",
    )


# ==========================================
# Delete Expense
# ==========================================
@expenses_bp.route(
    "/<int:expense_id>/delete",
    methods=["POST"]
)
@login_required
def delete(expense_id):

    expense = Expense.query.filter_by(
        id=expense_id,
        user_id=current_user.id
    ).first_or_404()

    try:
        db.session.delete(expense)
        db.session.commit()

        flash("Expense deleted successfully!", "success")

    except Exception:
        db.session.rollback()

        flash(
            "Could not delete expense. Please try again.",
            "danger"
        )

    return redirect(url_for("expenses.index"))
