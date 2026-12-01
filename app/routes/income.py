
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

from app.routes import income_bp
from app.extensions import db
from app.models import Income, Category


def get_income_categories():
    """Get this user's income categories, creating defaults if needed."""

    categories = Category.query.filter_by(
        user_id=current_user.id,
        category_type="income"
    ).all()

    if not categories:
        default_categories = [
            "Salary",
            "Part-time Job",
            "Business",
            "Bonus",
            "Other"
        ]

        for name in default_categories:
            db.session.add(Category(
                user_id=current_user.id,
                name=name,
                category_type="income"
            ))

        db.session.commit()

    return (
        Category.query
        .filter_by(
            user_id=current_user.id,
            category_type="income"
        )
        .order_by(Category.name.asc())
        .all()
    )


def validate_income_form():
    """Validate submitted income data."""

    title = request.form.get("title", "").strip()
    category_id = request.form.get("category_id", type=int)
    amount_text = request.form.get("amount", "").strip()
    income_date_text = request.form.get("income_date", "").strip()
    note = request.form.get("note", "").strip()

    if not title:
        return None, "Please enter an income title."

    category = Category.query.filter_by(
        id=category_id,
        user_id=current_user.id,
        category_type="income"
    ).first()

    if not category:
        return None, "Please select a valid income category."

    try:
        amount = Decimal(amount_text)

        if not amount.is_finite() or amount <= 0:
            raise InvalidOperation

        amount = amount.quantize(Decimal("0.01"))

    except (InvalidOperation, ValueError):
        return None, "Please enter a valid amount greater than zero."

    try:
        income_date = date.fromisoformat(income_date_text)
    except ValueError:
        return None, "Please enter a valid income date."

    return {
        "title": title,
        "category": category,
        "amount": amount,
        "income_date": income_date,
        "note": note if note else None
    }, None


@income_bp.route("/")
@login_required
def index():

    incomes = (
        Income.query
        .options(joinedload(Income.category))
        .filter_by(user_id=current_user.id)
        .order_by(Income.income_date.desc(), Income.id.desc())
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
            (Decimal(str(income.amount or 0)) for income in records),
            Decimal("0")
        )

    current_month_incomes = [
        income for income in incomes
        if current_month_start <= income.income_date <= today
    ]
    last_month_incomes = [
        income for income in incomes
        if last_month_start <= income.income_date < current_month_start
    ]
    year_to_date_incomes = [
        income for income in incomes
        if year_start <= income.income_date <= today
    ]

    this_month_total = amount_for(current_month_incomes)
    last_month_total = amount_for(last_month_incomes)
    year_to_date_total = amount_for(year_to_date_incomes)

    if last_month_total:
        month_change = (
            (this_month_total - last_month_total)
            / last_month_total * Decimal("100")
        )
    else:
        month_change = None

    monthly_totals = defaultdict(lambda: Decimal("0"))
    for income in year_to_date_incomes:
        key = (income.income_date.year, income.income_date.month)
        monthly_totals[key] += Decimal(str(income.amount or 0))

    trend = []
    for months_ago in reversed(range(12)):
        month_index = today.year * 12 + today.month - 1 - months_ago
        year, month_index = divmod(month_index, 12)
        month = month_index + 1
        trend.append({
            "label": calendar.month_abbr[month],
            "amount": monthly_totals[(year, month)],
        })

    chart_width = 800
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
    for income in current_month_incomes:
        category_name = income.category.name if income.category else "Uncategorized"
        category_totals[category_name] += Decimal(str(income.amount or 0))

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
        "income/index.html",
        incomes=incomes,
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
            income.category.name
            for income in incomes
            if income.category
        }),
    )


@income_bp.route("/export")
@login_required
def export_csv():
    incomes_query = (
        Income.query
        .options(joinedload(Income.category))
        .filter_by(user_id=current_user.id)
    )

    category_name = request.args.get("category", "").strip()
    if category_name:
        if category_name.casefold() == "uncategorized":
            incomes_query = incomes_query.filter(Income.category_id.is_(None))
        else:
            incomes_query = incomes_query.filter(
                Income.category.has(Category.name == category_name)
            )

    search_term = request.args.get("search", "").strip()
    if search_term:
        search_pattern = f"%{search_term}%"
        incomes_query = incomes_query.filter(
            or_(
                Income.title.ilike(search_pattern),
                Income.note.ilike(search_pattern),
                Income.category.has(Category.name.ilike(search_pattern)),
            )
        )

    incomes = incomes_query.order_by(
        Income.income_date.desc(),
        Income.id.desc()
    ).all()

    def safe_csv_value(value):
        value = str(value or "")
        if value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(("Date", "Category", "Description", "Note", "Amount (JPY)"))
    for income in incomes:
        writer.writerow((
            safe_csv_value(income.income_date.isoformat()),
            safe_csv_value(income.category.name if income.category else "Uncategorized"),
            safe_csv_value(income.title),
            safe_csv_value(income.note),
            safe_csv_value(income.amount),
        ))

    response = make_response(output.getvalue().encode("utf-8-sig"))
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = (
        f"attachment; filename=income-history-{date.today().isoformat()}.csv"
    )
    return response


@income_bp.route("/add", methods=["GET", "POST"])
@login_required
def add():

    categories = get_income_categories()

    if request.method == "POST":

        data, error = validate_income_form()

        if error:
            flash(error, "danger")
            return render_template(
                "income/add.html",
                categories=categories,
                today=date.today(),
            )

        income = Income(
            user_id=current_user.id,
            category_id=data["category"].id,
            title=data["title"],
            amount=data["amount"],
            income_date=data["income_date"],
            note=data["note"]
        )

        try:
            db.session.add(income)
            db.session.commit()

            flash("Income added successfully!", "success")
            return redirect(url_for("income.index"))

        except Exception:
            db.session.rollback()
            flash("Could not save income. Please try again.", "danger")

    return render_template(
        "income/add.html",
        categories=categories,
        today=date.today(),
    )


@income_bp.route("/<int:income_id>/edit", methods=["GET", "POST"])
@login_required
def edit(income_id):

    # Only find an income record belonging to the logged-in user.
    income = Income.query.filter_by(
        id=income_id,
        user_id=current_user.id
    ).first_or_404()

    categories = get_income_categories()

    if request.method == "POST":

        data, error = validate_income_form()

        if error:
            flash(error, "danger")
            return render_template(
                "income/add.html",
                categories=categories,
                income=income,
                today=date.today(),
                page_title="Edit Income",
                submit_label="Update Income"
            )

        income.title = data["title"]
        income.category_id = data["category"].id
        income.amount = data["amount"]
        income.income_date = data["income_date"]
        income.note = data["note"]

        try:
            db.session.commit()

            flash("Income updated successfully!", "success")
            return redirect(url_for("income.index"))

        except Exception:
            db.session.rollback()
            flash("Could not update income. Please try again.", "danger")

    return render_template(
        "income/add.html",
        categories=categories,
        income=income,
        today=date.today(),
        page_title="Edit Income",
        submit_label="Update Income"
    )


@income_bp.route("/<int:income_id>/delete", methods=["POST"])
@login_required
def delete(income_id):

    # Only delete an income record belonging to the logged-in user.
    income = Income.query.filter_by(
        id=income_id,
        user_id=current_user.id
    ).first_or_404()

    try:
        db.session.delete(income)
        db.session.commit()

        flash("Income deleted successfully!", "success")

    except Exception:
        db.session.rollback()
        flash("Could not delete income. Please try again.", "danger")

    return redirect(url_for("income.index"))
