
import calendar
from datetime import date
from calendar import monthrange
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from flask import abort, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.routes import loans_bp
from app.models import (
    Loan,
    LoanInstallment,
    LoanPayment,
    LoanInterestAccrual
)


# --------------------------------------------------
# Helper: Add months safely to a date
# --------------------------------------------------
def add_months(original_date, months):

    month_index = original_date.month - 1 + months

    year = original_date.year + month_index // 12
    month = month_index % 12 + 1

    last_day = monthrange(year, month)[1]
    day = min(original_date.day, last_day)

    return date(year, month, day)


# --------------------------------------------------
# Helper: Generate four installment records
# --------------------------------------------------
def generate_installments(loan):

    principal = Decimal(str(loan.principal_amount))
    rate = Decimal(str(loan.monthly_interest_rate))

    installment_count = 4

    equal_principal = (
        principal / Decimal(installment_count)
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    outstanding_principal = principal

    for number in range(1, installment_count + 1):

        if number == installment_count:
            principal_due = outstanding_principal
        else:
            principal_due = equal_principal

        interest_due = (
            outstanding_principal * rate / Decimal("100")
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        due_date = add_months(
            loan.first_due_date,
            number - 1
        )

        db.session.add(
            LoanInstallment(
                loan_id=loan.id,
                installment_number=number,
                principal_due=principal_due,
                interest_due=interest_due,
                due_date=due_date,
                status="pending"
            )
        )

        outstanding_principal -= principal_due


# --------------------------------------------------
# Helper: Check whether financial terms are locked
# --------------------------------------------------
def loan_has_financial_history(loan):

    has_payments = (
        LoanPayment.query
        .filter_by(loan_id=loan.id)
        .first()
        is not None
    )

    has_interest_accruals = (
        LoanInterestAccrual.query
        .filter_by(loan_id=loan.id)
        .first()
        is not None
    )

    return has_payments or has_interest_accruals


def get_loan_metrics(loan, today=None):
    today = today or date.today()
    payments = loan.payments
    principal_paid = sum(
        (Decimal(str(payment.principal_paid or 0)) for payment in payments),
        Decimal("0")
    )
    interest_paid = sum(
        (Decimal(str(payment.interest_paid or 0)) for payment in payments),
        Decimal("0")
    )
    principal_amount = Decimal(str(loan.principal_amount or 0))
    principal_remaining = max(
        principal_amount - principal_paid,
        Decimal("0")
    )
    installment_balances = {}

    if loan.repayment_method == "four_installments":
        total_interest = Decimal("0")
        interest_remaining = Decimal("0")
        for installment in loan.installments:
            installment_payments = [
                payment for payment in payments
                if payment.installment_id == installment.id
            ]
            installment_principal_paid = sum(
                (
                    Decimal(str(payment.principal_paid or 0))
                    for payment in installment_payments
                ),
                Decimal("0")
            )
            installment_interest_paid = sum(
                (
                    Decimal(str(payment.interest_paid or 0))
                    for payment in installment_payments
                ),
                Decimal("0")
            )
            principal_due = Decimal(str(installment.principal_due or 0))
            interest_due = Decimal(str(installment.interest_due or 0))
            remaining_principal = max(
                principal_due - installment_principal_paid,
                Decimal("0")
            )
            remaining_interest = max(
                interest_due - installment_interest_paid,
                Decimal("0")
            )
            remaining_total = remaining_principal + remaining_interest
            total_interest += interest_due
            interest_remaining += remaining_interest
            installment_balances[installment.id] = {
                "remaining_principal": remaining_principal,
                "remaining_interest": remaining_interest,
                "remaining_total": remaining_total,
            }

        interest_ytd = sum(
            (
                Decimal(str(installment.interest_due or 0))
                for installment in loan.installments
                if installment.due_date.year == today.year
                and installment.due_date <= today
            ),
            Decimal("0")
        )
    else:
        total_interest = sum(
            (
                Decimal(str(accrual.interest_amount or 0))
                for accrual in loan.interest_accruals
            ),
            Decimal("0")
        )
        interest_remaining = max(
            total_interest - interest_paid,
            Decimal("0")
        )
        interest_ytd = sum(
            (
                Decimal(str(accrual.interest_amount or 0))
                for accrual in loan.interest_accruals
                if accrual.period_start.year == today.year
                and accrual.period_start <= today
            ),
            Decimal("0")
        )

    unpaid_installments = [
        installment for installment in loan.installments
        if installment_balances.get(installment.id, {}).get(
            "remaining_total", Decimal("0")
        ) > 0
    ]
    next_installment = min(
        unpaid_installments,
        key=lambda installment: (installment.due_date, installment.installment_number),
        default=None
    )

    return {
        "principal_paid": principal_paid,
        "interest_paid": interest_paid,
        "principal_remaining": principal_remaining,
        "interest_total": total_interest,
        "interest_remaining": interest_remaining,
        "total_paid": principal_paid + interest_paid,
        "outstanding_balance": principal_remaining + interest_remaining,
        "interest_ytd": interest_ytd,
        "installment_balances": installment_balances,
        "unpaid_installments": unpaid_installments,
        "next_installment": next_installment,
        "next_payment_amount": (
            installment_balances[next_installment.id]["remaining_total"]
            if next_installment else Decimal("0")
        ),
    }


def build_loan_overview(loans, today):
    loan_rows = [
        {"loan": loan, **get_loan_metrics(loan, today)}
        for loan in loans
    ]
    borrowed_rows = [
        row for row in loan_rows
        if row["loan"].direction == "borrowed"
    ]
    total_borrowed = sum(
        (row["principal_remaining"] for row in borrowed_rows),
        Decimal("0")
    )
    total_lent = sum(
        (
            row["principal_remaining"]
            for row in loan_rows
            if row["loan"].direction == "lent"
        ),
        Decimal("0")
    )
    total_outstanding = sum(
        (row["outstanding_balance"] for row in borrowed_rows),
        Decimal("0")
    )
    monthly_installment = sum(
        (
            row["next_payment_amount"]
            for row in borrowed_rows
            if row["loan"].is_active
        ),
        Decimal("0")
    )
    total_interest_ytd = sum(
        (row["interest_ytd"] for row in borrowed_rows),
        Decimal("0")
    )

    upcoming_payments = []
    all_unpaid_payments = []
    overdue_count = 0
    for row in borrowed_rows:
        if not row["loan"].is_active:
            continue
        for installment in row["unpaid_installments"]:
            amount = row["installment_balances"][installment.id]["remaining_total"]
            payment = {
                "loan": row["loan"],
                "installment": installment,
                "amount": amount,
            }
            all_unpaid_payments.append(payment)
            if installment.due_date < today:
                overdue_count += 1
            else:
                upcoming_payments.append(payment)

    upcoming_payments.sort(
        key=lambda item: (
            item["installment"].due_date,
            item["loan"].id,
            item["installment"].installment_number
        )
    )
    next_payment_date = min(
        (
            item["installment"].due_date
            for item in all_unpaid_payments
        ),
        default=None
    )

    category_totals = defaultdict(lambda: Decimal("0"))
    for row in borrowed_rows:
        category_totals[row["loan"].loan_type] += row["principal_remaining"]

    palette = {
        "personal": "#2583f7",
        "bank": "#24c88b",
        "finance": "#b477ed",
    }
    category_breakdown = []
    gradient_segments = []
    gradient_position = Decimal("0")
    if total_borrowed > 0:
        for loan_type, amount in sorted(
            category_totals.items(),
            key=lambda item: item[1],
            reverse=True
        ):
            if amount <= 0:
                continue
            percentage = amount / total_borrowed * Decimal("100")
            next_position = gradient_position + percentage
            color = palette[loan_type]
            category_breakdown.append({
                "name": loan_type.title(),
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

    month_index = today.year * 12 + today.month - 1
    first_month_index = min(
        (
            row["loan"].loan_date.year * 12 + row["loan"].loan_date.month - 1
            for row in borrowed_rows
        ),
        default=month_index - 11
    )
    first_month_index = min(first_month_index, month_index - 11)
    trend_all = []
    for current_index in range(first_month_index, month_index + 1):
        year, month_offset = divmod(current_index, 12)
        month = month_offset + 1
        month_end = min(
            date(year, month, monthrange(year, month)[1]),
            today
        )
        balance = Decimal("0")
        for row in borrowed_rows:
            loan = row["loan"]
            if loan.loan_date > month_end:
                continue
            paid_before = sum(
                (
                    Decimal(str(payment.principal_paid or 0))
                    for payment in loan.payments
                    if payment.payment_date <= month_end
                ),
                Decimal("0")
            )
            balance += max(
                Decimal(str(loan.principal_amount or 0)) - paid_before,
                Decimal("0")
            )
        trend_all.append({
            "label": calendar.month_abbr[month],
            "month": month,
            "year": year,
            "amount": balance,
        })

    trend = trend_all[-12:]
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

    return {
        "loan_rows": loan_rows,
        "total_borrowed": total_borrowed,
        "total_lent": total_lent,
        "total_outstanding": total_outstanding,
        "monthly_installment": monthly_installment,
        "total_interest_ytd": total_interest_ytd,
        "active_loan_count": sum(
            1 for loan in loans if loan.is_active
        ),
        "upcoming_payments": upcoming_payments[:4],
        "next_payment_date": next_payment_date,
        "overdue_count": overdue_count,
        "category_breakdown": category_breakdown,
        "category_gradient": category_gradient,
        "trend": chart_points,
        "trend_all": [
            {
                "label": item["label"],
                "month": item["month"],
                "year": item["year"],
                "amount": float(item["amount"]),
            }
            for item in trend_all
        ],
        "trend_line": trend_line,
        "trend_area": trend_area,
        "today": today,
    }


def get_user_loans():
    return (
        Loan.query
        .options(
            selectinload(Loan.installments),
            selectinload(Loan.payments),
            selectinload(Loan.interest_accruals),
        )
        .filter_by(user_id=current_user.id)
        .order_by(Loan.loan_date.desc(), Loan.id.desc())
        .all()
    )


# --------------------------------------------------
# Loan List
# --------------------------------------------------
@loans_bp.route("/")
@login_required
def index():
    loans = get_user_loans()
    overview = build_loan_overview(loans, date.today())

    return render_template(
        "loans/index.html",
        loans=loans,
        **overview
    )


@loans_bp.route("/type/<loan_type>")
@login_required
def by_type(loan_type):
    if loan_type not in {"personal", "bank", "finance"}:
        abort(404)

    all_loans = get_user_loans()
    loans = [
        loan for loan in all_loans
        if loan.loan_type == loan_type
    ]
    overview = build_loan_overview(loans, date.today())

    return render_template(
        "loans/type_index.html",
        loans=loans,
        loan_type=loan_type,
        loan_title=f"{loan_type.title()} Loans",
        loan_subtitle=(
            "Individuals: borrowed and lent money"
            if loan_type == "personal"
            else f"Manage your {loan_type} loans"
        ),
        **overview
    )


@loans_bp.route("/bank-finance")
@login_required
def bank_finance():
    loans = [
        loan for loan in get_user_loans()
        if loan.loan_type in {"bank", "finance"}
    ]
    overview = build_loan_overview(loans, date.today())
    return render_template(
        "loans/type_index.html",
        loans=loans,
        loan_type="bank-finance",
        loan_title="Bank & Finance Loans",
        loan_subtitle="Manage your bank and finance loans",
        **overview
    )


@loans_bp.route("/<int:loan_id>/details")
@login_required
def details(loan_id):
    loan = Loan.query.options(
        selectinload(Loan.installments),
        selectinload(Loan.payments),
        selectinload(Loan.interest_accruals),
    ).filter_by(
        id=loan_id,
        user_id=current_user.id
    ).first_or_404()
    metrics = get_loan_metrics(loan)
    next_installment = metrics["next_installment"]
    return render_template(
        "loans/details.html",
        loan=loan,
        metrics=metrics,
        next_installment=next_installment,
        today=date.today(),
    )


# --------------------------------------------------
# Installment Schedule
# --------------------------------------------------
@loans_bp.route("/<int:loan_id>/schedule")
@login_required
def schedule(loan_id):
    loan = Loan.query.options(
        selectinload(Loan.installments),
        selectinload(Loan.payments),
        selectinload(Loan.interest_accruals),
    ).filter_by(
        id=loan_id,
        user_id=current_user.id
    ).first_or_404()
    installments = sorted(
        loan.installments,
        key=lambda item: item.installment_number
    )
    metrics = get_loan_metrics(loan)

    total_principal = sum(
        (item.principal_due for item in installments),
        Decimal("0.00")
    )

    total_interest = sum(
        (item.interest_due for item in installments),
        Decimal("0.00")
    )

    total_due = total_principal + total_interest

    return render_template(
        "loans/schedule.html",
        loan=loan,
        installments=installments,
        total_principal=total_principal,
        total_interest=total_interest,
        total_due=total_due,
        metrics=metrics,
        today=date.today(),
    )


# --------------------------------------------------
# Add Loan
# --------------------------------------------------
@loans_bp.route("/add", methods=["GET", "POST"])
@login_required
def add():

    if request.method == "POST":

        loan_type = request.form.get("loan_type", "").strip()
        direction = request.form.get("direction", "").strip()
        counterparty = request.form.get("counterparty", "").strip()
        repayment_method = request.form.get(
            "repayment_method", ""
        ).strip()
        note = request.form.get("note", "").strip()

        if loan_type not in ["personal", "bank", "finance"]:
            flash("Please select a valid loan type.", "danger")
            return redirect(url_for("loans.add"))

        if direction not in ["borrowed", "lent"]:
            flash("Please select a valid loan direction.", "danger")
            return redirect(url_for("loans.add"))

        if not counterparty:
            flash("Please enter the lender or borrower name.", "danger")
            return redirect(url_for("loans.add"))

        expected_method = (
            "flexible"
            if loan_type == "personal"
            else "four_installments"
        )

        if repayment_method != expected_method:
            flash("Invalid repayment method.", "danger")
            return redirect(url_for("loans.add"))

        try:
            principal_amount = Decimal(
                request.form.get("principal_amount", "").strip()
            )

            monthly_interest_rate = Decimal(
                request.form.get(
                    "monthly_interest_rate", ""
                ).strip()
            )

            if (
                not principal_amount.is_finite()
                or not monthly_interest_rate.is_finite()
            ):
                raise InvalidOperation

        except (InvalidOperation, ValueError):
            flash("Please enter valid financial amounts.", "danger")
            return redirect(url_for("loans.add"))

        if principal_amount <= 0:
            flash("Principal amount must be greater than zero.", "danger")
            return redirect(url_for("loans.add"))

        if monthly_interest_rate < 0:
            flash("Interest rate cannot be negative.", "danger")
            return redirect(url_for("loans.add"))

        try:
            loan_date = date.fromisoformat(
                request.form.get("loan_date", "").strip()
            )

            first_due_date_value = request.form.get(
                "first_due_date", ""
            ).strip()

            first_due_date = (
                date.fromisoformat(first_due_date_value)
                if first_due_date_value
                else None
            )

        except ValueError:
            flash("Please enter valid dates.", "danger")
            return redirect(url_for("loans.add"))

        if loan_type in ["bank", "finance"]:

            if not first_due_date:
                flash(
                    "Please select the first installment due date.",
                    "danger"
                )
                return redirect(url_for("loans.add"))

            if first_due_date < loan_date:
                flash(
                    "The first due date cannot be before the loan date.",
                    "danger"
                )
                return redirect(url_for("loans.add"))

        loan = Loan(
            user_id=current_user.id,
            loan_type=loan_type,
            direction=direction,
            counterparty=counterparty,
            principal_amount=principal_amount,
            monthly_interest_rate=monthly_interest_rate,
            repayment_method=repayment_method,
            loan_date=loan_date,
            first_due_date=first_due_date,
            installment_count=4,
            note=note,
            is_active=True
        )

        try:
            db.session.add(loan)
            db.session.flush()

            if loan_type in ["bank", "finance"]:
                generate_installments(loan)

            db.session.commit()

        except Exception:
            db.session.rollback()
            flash(
                "Unable to save the loan. Please check your information.",
                "danger"
            )
            return redirect(url_for("loans.add"))

        flash(
            "Loan and installment schedule saved successfully!",
            "success"
        )

        return redirect(url_for("loans.index"))

    return render_template(
        "loans/add.html",
        loan=None,
        today=date.today(),
        terms_locked=False,
    )


# --------------------------------------------------
# Edit Loan
# --------------------------------------------------
@loans_bp.route("/<int:loan_id>/edit", methods=["GET", "POST"])
@login_required
def edit(loan_id):

    loan = Loan.query.filter_by(
        id=loan_id,
        user_id=current_user.id
    ).first_or_404()

    terms_locked = loan_has_financial_history(loan)

    if request.method == "POST":

        counterparty = request.form.get(
            "counterparty", ""
        ).strip()

        note = request.form.get("note", "").strip()

        if not counterparty:
            flash(
                "Please enter the lender or borrower name.",
                "danger"
            )
            return redirect(
                url_for("loans.edit", loan_id=loan.id)
            )

        # These two fields are safe to update even when
        # payment or interest history already exists.
        loan.counterparty = counterparty
        loan.note = note

        if not terms_locked:

            loan_type = request.form.get(
                "loan_type", ""
            ).strip()

            direction = request.form.get(
                "direction", ""
            ).strip()

            repayment_method = request.form.get(
                "repayment_method", ""
            ).strip()

            if loan_type not in ["personal", "bank", "finance"]:
                flash("Please select a valid loan type.", "danger")
                return redirect(
                    url_for("loans.edit", loan_id=loan.id)
                )

            if direction not in ["borrowed", "lent"]:
                flash("Please select a valid loan direction.", "danger")
                return redirect(
                    url_for("loans.edit", loan_id=loan.id)
                )

            expected_method = (
                "flexible"
                if loan_type == "personal"
                else "four_installments"
            )

            if repayment_method != expected_method:
                flash("Invalid repayment method.", "danger")
                return redirect(
                    url_for("loans.edit", loan_id=loan.id)
                )

            try:
                principal_amount = Decimal(
                    request.form.get(
                        "principal_amount", ""
                    ).strip()
                )

                monthly_interest_rate = Decimal(
                    request.form.get(
                        "monthly_interest_rate", ""
                    ).strip()
                )

                if (
                    not principal_amount.is_finite()
                    or not monthly_interest_rate.is_finite()
                ):
                    raise InvalidOperation

            except (InvalidOperation, ValueError):
                flash(
                    "Please enter valid financial amounts.",
                    "danger"
                )
                return redirect(
                    url_for("loans.edit", loan_id=loan.id)
                )

            if principal_amount <= 0:
                flash(
                    "Principal amount must be greater than zero.",
                    "danger"
                )
                return redirect(
                    url_for("loans.edit", loan_id=loan.id)
                )

            if monthly_interest_rate < 0:
                flash(
                    "Interest rate cannot be negative.",
                    "danger"
                )
                return redirect(
                    url_for("loans.edit", loan_id=loan.id)
                )

            try:
                loan_date = date.fromisoformat(
                    request.form.get("loan_date", "").strip()
                )

                first_due_date_value = request.form.get(
                    "first_due_date", ""
                ).strip()

                first_due_date = (
                    date.fromisoformat(first_due_date_value)
                    if first_due_date_value
                    else None
                )

            except ValueError:
                flash("Please enter valid dates.", "danger")
                return redirect(
                    url_for("loans.edit", loan_id=loan.id)
                )

            if loan_type in ["bank", "finance"]:

                if not first_due_date:
                    flash(
                        "Please select the first installment due date.",
                        "danger"
                    )
                    return redirect(
                        url_for("loans.edit", loan_id=loan.id)
                    )

                if first_due_date < loan_date:
                    flash(
                        "The first due date cannot be before the loan date.",
                        "danger"
                    )
                    return redirect(
                        url_for("loans.edit", loan_id=loan.id)
                    )

            # Update the loan's financial details.
            loan.loan_type = loan_type
            loan.direction = direction
            loan.principal_amount = principal_amount
            loan.monthly_interest_rate = monthly_interest_rate
            loan.repayment_method = repayment_method
            loan.loan_date = loan_date
            loan.first_due_date = first_due_date
            loan.installment_count = 4

            # No payments or accruals exist, so the old
            # installment schedule can safely be regenerated.
            old_installments = LoanInstallment.query.filter_by(
                loan_id=loan.id
            ).all()

            for installment in old_installments:
                db.session.delete(installment)

            if loan_type in ["bank", "finance"]:
                db.session.flush()
                generate_installments(loan)

        try:
            db.session.commit()

        except Exception:
            db.session.rollback()
            flash(
                "Unable to update the loan. Please try again.",
                "danger"
            )
            return redirect(
                url_for("loans.edit", loan_id=loan.id)
            )

        flash("Loan updated successfully!", "success")
        return redirect(url_for("loans.index"))

    return render_template(
        "loans/edit.html",
        loan=loan,
        terms_locked=terms_locked,
        today=date.today(),
    )


# --------------------------------------------------
# Delete Loan
# --------------------------------------------------
@loans_bp.route("/<int:loan_id>/delete", methods=["POST"])
@login_required
def delete(loan_id):

    # Only allow users to delete their own loans.
    loan = Loan.query.filter_by(
        id=loan_id,
        user_id=current_user.id
    ).first_or_404()

    # Protect existing payment and interest history.
    if loan_has_financial_history(loan):

        flash(
            "This loan cannot be deleted because it has payment "
            "or interest history.",
            "danger"
        )

        return redirect(url_for("loans.index"))

    try:

        # Delete installment records first.
        installments = LoanInstallment.query.filter_by(
            loan_id=loan.id
        ).all()

        for installment in installments:
            db.session.delete(installment)

        # Delete the loan.
        db.session.delete(loan)

        db.session.commit()

        flash("Loan deleted successfully!", "success")

    except Exception:

        db.session.rollback()

        flash(
            "Unable to delete this loan. Please try again.",
            "danger"
        )

    return redirect(url_for("loans.index"))
