
from datetime import date
from calendar import monthrange
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from flask import (
    abort,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    send_file
)
from flask_login import login_required, current_user
from sqlalchemy.orm import joinedload

from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    LongTable
)

from xml.sax.saxutils import escape

from app.extensions import db
from app.models import (
    Loan,
    LoanInstallment,
    LoanPayment,
    LoanInterestAccrual
)
from app.routes import loans_bp


CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def add_months(original_date, months):
    month_index = original_date.month - 1 + months
    year = original_date.year + month_index // 12
    month = month_index % 12 + 1
    day = min(original_date.day, monthrange(year, month)[1])
    return date(year, month, day)


def get_paid_amounts(installment):
    payments = LoanPayment.query.filter_by(
        installment_id=installment.id
    ).all()

    principal_paid = sum(
        (Decimal(str(p.principal_paid)) for p in payments), ZERO
    )
    interest_paid = sum(
        (Decimal(str(p.interest_paid)) for p in payments), ZERO
    )

    return money(principal_paid), money(interest_paid)


def get_personal_loan_totals(loan):
    accruals = LoanInterestAccrual.query.filter_by(
        loan_id=loan.id
    ).all()

    payments = LoanPayment.query.filter_by(
        loan_id=loan.id
    ).all()

    total_interest = sum(
        (Decimal(str(a.interest_amount)) for a in accruals), ZERO
    )
    interest_paid = sum(
        (Decimal(str(p.interest_paid)) for p in payments), ZERO
    )
    principal_paid = sum(
        (Decimal(str(p.principal_paid)) for p in payments), ZERO
    )

    remaining_interest = max(ZERO, money(total_interest - interest_paid))
    remaining_principal = max(
        ZERO,
        money(Decimal(str(loan.principal_amount)) - principal_paid)
    )

    return remaining_interest, remaining_principal


def create_personal_interest_accruals(loan, payment_date):
    """
    Create one monthly interest accrual for each completed loan month.
    Each period is recorded only once.
    """

    month_number = 1

    while add_months(loan.loan_date, month_number) <= payment_date:

        period_start = add_months(loan.loan_date, month_number - 1)

        existing = LoanInterestAccrual.query.filter_by(
            loan_id=loan.id,
            period_start=period_start
        ).first()

        if existing:
            month_number += 1
            continue

        # Principal already repaid before this interest period began.
        previous_principal_paid = db.session.query(
            db.func.coalesce(db.func.sum(LoanPayment.principal_paid), 0)
        ).filter(
            LoanPayment.loan_id == loan.id,
            LoanPayment.payment_date < period_start
        ).scalar()

        outstanding_principal = money(
            Decimal(str(loan.principal_amount))
            - Decimal(str(previous_principal_paid or 0))
        )

        if outstanding_principal <= ZERO:
            month_number += 1
            continue

        rate = Decimal(str(loan.monthly_interest_rate))

        interest = money(
            outstanding_principal * rate / Decimal("100")
        )

        accrual = LoanInterestAccrual(
            loan_id=loan.id,
            period_start=period_start,
            principal_basis=outstanding_principal,
            interest_rate=rate,
            interest_amount=interest
        )

        db.session.add(accrual)
        month_number += 1


def get_payment_history_data():
    today = date.today()
    default_start = date(today.year, 1, 1)
    start_text = request.args.get("start_date")
    end_text = request.args.get("end_date")
    try:
        start_date = (
            date.fromisoformat(start_text)
            if start_text else (default_start if start_text is None else None)
        )
        end_date = (
            date.fromisoformat(end_text)
            if end_text else (today if end_text is None else None)
        )
    except ValueError:
        abort(400, description="Enter valid payment history dates.")

    if start_date and end_date and start_date > end_date:
        abort(400, description="The start date must be on or before the end date.")

    user_loans = (
        Loan.query
        .filter_by(user_id=current_user.id)
        .order_by(Loan.counterparty.asc(), Loan.id.asc())
        .all()
    )
    loans = user_loans
    selected_loan_id = request.args.get("loan_id", "").strip()
    selected_loan = None
    if selected_loan_id:
        try:
            selected_loan_id = int(selected_loan_id)
        except ValueError:
            abort(400, description="Select a valid loan.")
        selected_loan = next(
            (loan for loan in loans if loan.id == selected_loan_id),
            None
        )
        if selected_loan is None:
            abort(404)
        loans = [selected_loan]

    loan_ids = [loan.id for loan in loans]
    query = (
        LoanPayment.query
        .join(Loan)
        .options(
            joinedload(LoanPayment.loan),
            joinedload(LoanPayment.installment),
        )
        .filter(Loan.user_id == current_user.id)
    )
    if loan_ids:
        query = query.filter(LoanPayment.loan_id.in_(loan_ids))
    else:
        query = query.filter(LoanPayment.id == -1)
    if start_date:
        query = query.filter(LoanPayment.payment_date >= start_date)
    if end_date:
        query = query.filter(LoanPayment.payment_date <= end_date)
    payments = query.order_by(
        LoanPayment.payment_date.desc(),
        LoanPayment.id.desc()
    ).all()

    all_payments = (
        LoanPayment.query
        .filter(LoanPayment.loan_id.in_(loan_ids))
        .order_by(
            LoanPayment.payment_date.asc(),
            LoanPayment.id.asc()
        )
        .all()
        if loan_ids else []
    )
    loans_by_id = {loan.id: loan for loan in loans}
    cumulative_principal = {}
    balance_after = {}
    for payment in all_payments:
        cumulative_principal[payment.loan_id] = (
            cumulative_principal.get(payment.loan_id, Decimal("0"))
            + Decimal(str(payment.principal_paid or 0))
        )
        balance_after[payment.id] = max(
            Decimal(str(loans_by_id[payment.loan_id].principal_amount))
            - cumulative_principal[payment.loan_id],
            Decimal("0")
        )

    principal_paid_by_loan = {}
    for payment in all_payments:
        principal_paid_by_loan[payment.loan_id] = (
            principal_paid_by_loan.get(payment.loan_id, Decimal("0"))
            + Decimal(str(payment.principal_paid or 0))
        )
    remaining_balance = sum(
        (
            max(
                Decimal(str(loan.principal_amount))
                - principal_paid_by_loan.get(loan.id, Decimal("0")),
                Decimal("0")
            )
            for loan in loans
        ),
        Decimal("0")
    )
    total_payments = sum(
        (
            Decimal(str(payment.principal_paid or 0))
            + Decimal(str(payment.interest_paid or 0))
            for payment in payments
        ),
        Decimal("0")
    )

    return {
        "loans": user_loans,
        "filtered_loans": loans,
        "selected_loan": selected_loan,
        "selected_loan_id": selected_loan_id or "",
        "start_date": start_date,
        "end_date": end_date,
        "payments": payments,
        "balance_after": balance_after,
        "total_payments": total_payments,
        "payment_count": len(payments),
        "remaining_balance": remaining_balance,
    }


@loans_bp.route("/<int:loan_id>/payments")
@login_required
def payments(loan_id):

    loan = Loan.query.filter_by(
        id=loan_id,
        user_id=current_user.id
    ).first_or_404()

    payment_list = LoanPayment.query.filter_by(
        loan_id=loan.id
    ).order_by(
        LoanPayment.payment_date.desc(),
        LoanPayment.id.desc()
    ).all()

    total_principal_paid = sum(
        (Decimal(str(p.principal_paid)) for p in payment_list), ZERO
    )
    total_interest_paid = sum(
        (Decimal(str(p.interest_paid)) for p in payment_list), ZERO
    )
    principal_remaining = max(
        ZERO,
        Decimal(str(loan.principal_amount)) - total_principal_paid
    )

    return render_template(
        "loans/payments.html",
        loan=loan,
        payments=payment_list,
        total_principal_paid=money(total_principal_paid),
        total_interest_paid=money(total_interest_paid),
        principal_remaining=money(principal_remaining),
    )


@loans_bp.route("/payments/history")
@login_required
def payment_history():
    return render_template(
        "loans/payment_history.html",
        **get_payment_history_data()
    )


@loans_bp.route("/payments/history/export-pdf")
@login_required
def export_payment_history_pdf():
    history = get_payment_history_data()
    font_name = "HeiseiMin-W3"
    pdfmetrics.registerFont(UnicodeCIDFont(font_name))
    pdf_buffer = BytesIO()
    document = SimpleDocTemplate(
        pdf_buffer,
        pagesize=landscape(A4),
        rightMargin=28,
        leftMargin=28,
        topMargin=28,
        bottomMargin=28
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "LoanHistoryTitle",
        parent=styles["Title"],
        fontName=font_name,
        fontSize=18,
        leading=22,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#9a6a18")
    )
    body_style = ParagraphStyle(
        "LoanHistoryBody",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=8,
        leading=10
    )
    table_data = [[
        "Payment Date",
        "Loan Type",
        "Counterparty",
        "Payment",
        "Balance After",
        "Note",
    ]]
    for payment in history["payments"]:
        total = (
            Decimal(str(payment.principal_paid or 0))
            + Decimal(str(payment.interest_paid or 0))
        )
        table_data.append([
            payment.payment_date.isoformat(),
            payment.loan.loan_type.title(),
            Paragraph(escape(payment.loan.counterparty), body_style),
            f"¥{total:,.0f}",
            f"¥{history['balance_after'].get(payment.id, Decimal('0')):,.0f}",
            Paragraph(escape(payment.note or ""), body_style),
        ])
    if len(table_data) == 1:
        table_data.append(["No payments found", "", "", "", "", ""])

    payment_table = LongTable(
        table_data,
        colWidths=[86, 78, 150, 100, 105, 225],
        repeatRows=1
    )
    payment_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#172554")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#c79b42")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (3, 1), (4, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story = [
        Paragraph("KD HOME FINANCE", title_style),
        Paragraph("Loan Payment History", body_style),
        Paragraph(
            f"Total payments: ¥{history['total_payments']:,.0f} "
            f"| Records: {history['payment_count']} "
            f"| Remaining principal: ¥{history['remaining_balance']:,.0f}",
            body_style
        ),
        Spacer(1, 14),
        payment_table,
    ]
    document.build(story)
    pdf_buffer.seek(0)
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"loan-payment-history-{date.today().isoformat()}.pdf"
    )


@loans_bp.route("/<int:loan_id>/payments/add", methods=["GET", "POST"])
@login_required
def add_payment(loan_id):

    loan = Loan.query.filter_by(
        id=loan_id,
        user_id=current_user.id
    ).first_or_404()

    if not loan.is_active:
        flash("This loan is already completed.", "warning")
        return redirect(url_for("loans.payments", loan_id=loan.id))

    installment_options = []

    if loan.repayment_method == "four_installments":

        installments = LoanInstallment.query.filter_by(
            loan_id=loan.id
        ).order_by(
            LoanInstallment.installment_number
        ).all()

        for installment in installments:

            principal_paid, interest_paid = get_paid_amounts(installment)

            remaining_principal = max(
                ZERO,
                money(Decimal(str(installment.principal_due)) - principal_paid)
            )

            remaining_interest = max(
                ZERO,
                money(Decimal(str(installment.interest_due)) - interest_paid)
            )

            remaining_total = money(
                remaining_principal + remaining_interest
            )

            if remaining_total > ZERO:
                installment_options.append({
                    "installment": installment,
                    "remaining_principal": remaining_principal,
                    "remaining_interest": remaining_interest,
                    "remaining_total": remaining_total
                })

    if request.method == "POST":

        try:
            amount = money(request.form.get("amount", "0"))

            payment_date = date.fromisoformat(
                request.form.get("payment_date", "")
            )

            note = request.form.get("note", "").strip()

            if amount <= ZERO:
                raise ValueError("Payment amount must be greater than zero.")

            if payment_date < loan.loan_date:
                raise ValueError("Payment date cannot be before the loan date.")

            principal_paid = ZERO
            interest_paid = ZERO
            installment = None

            if loan.repayment_method == "four_installments":

                installment_id = request.form.get("installment_id", type=int)

                if not installment_id:
                    raise ValueError("Please select an installment.")

                installment = LoanInstallment.query.filter_by(
                    id=installment_id,
                    loan_id=loan.id
                ).first()

                if not installment:
                    raise ValueError("Invalid installment selected.")

                principal_paid_so_far, interest_paid_so_far = get_paid_amounts(
                    installment
                )

                remaining_principal = max(
                    ZERO,
                    money(
                        Decimal(str(installment.principal_due))
                        - principal_paid_so_far
                    )
                )

                remaining_interest = max(
                    ZERO,
                    money(
                        Decimal(str(installment.interest_due))
                        - interest_paid_so_far
                    )
                )

                remaining_total = money(
                    remaining_principal + remaining_interest
                )

                if amount > remaining_total:
                    raise ValueError(
                        f"Payment exceeds the remaining installment amount "
                        f"(¥{remaining_total:,.0f})."
                    )

                # Pay interest first, then principal.
                interest_paid = min(amount, remaining_interest)
                principal_paid = money(amount - interest_paid)

                new_principal_remaining = money(
                    remaining_principal - principal_paid
                )
                new_interest_remaining = money(
                    remaining_interest - interest_paid
                )

                if (
                    new_principal_remaining == ZERO
                    and new_interest_remaining == ZERO
                ):
                    installment.status = "paid"
                else:
                    installment.status = "partial"

            else:
                # Personal flexible loan.
                create_personal_interest_accruals(loan, payment_date)

                remaining_interest, remaining_principal = (
                    get_personal_loan_totals(loan)
                )

                remaining_total = money(
                    remaining_interest + remaining_principal
                )

                if amount > remaining_total:
                    raise ValueError(
                        f"Payment exceeds the remaining loan amount "
                        f"(¥{remaining_total:,.0f})."
                    )

                # Pay accrued interest first, then principal.
                interest_paid = min(amount, remaining_interest)
                principal_paid = money(amount - interest_paid)

            payment = LoanPayment(
                loan_id=loan.id,
                installment_id=installment.id if installment else None,
                principal_paid=principal_paid,
                interest_paid=interest_paid,
                payment_date=payment_date,
                note=note
            )

            db.session.add(payment)
            db.session.flush()

            # Mark the loan inactive when all principal and interest
            # have been paid.
            if loan.repayment_method == "four_installments":

                unpaid_installments = LoanInstallment.query.filter(
                    LoanInstallment.loan_id == loan.id,
                    LoanInstallment.status != "paid"
                ).count()

                if unpaid_installments == 0:
                    loan.is_active = False

            else:
                remaining_interest, remaining_principal = (
                    get_personal_loan_totals(loan)
                )

                if (
                    remaining_interest == ZERO
                    and remaining_principal == ZERO
                ):
                    loan.is_active = False

            db.session.commit()

            flash("Loan payment recorded successfully.", "success")

            return redirect(
                url_for("loans.payments", loan_id=loan.id)
            )

        except (ValueError, InvalidOperation) as error:
            db.session.rollback()
            flash(str(error), "danger")

        except Exception:
            db.session.rollback()
            flash(
                "Something went wrong while recording the payment.",
                "danger"
            )

    return render_template(
        "loans/add_payment.html",
        loan=loan,
        installment_options=installment_options,
        today=date.today()
    )


# --------------------------------------------------
# Export Loan Payment History to PDF
# --------------------------------------------------
@loans_bp.route("/<int:loan_id>/payments/export-pdf")
@login_required
def export_payments_pdf(loan_id):

    loan = Loan.query.filter_by(
        id=loan_id,
        user_id=current_user.id
    ).first_or_404()

    payments = LoanPayment.query.filter_by(
        loan_id=loan.id
    ).order_by(
        LoanPayment.payment_date.asc(),
        LoanPayment.id.asc()
    ).all()

    installments = LoanInstallment.query.filter_by(
        loan_id=loan.id
    ).order_by(
        LoanInstallment.installment_number
    ).all()

    # Register Japanese-compatible PDF font
    font_name = "HeiseiMin-W3"
    pdfmetrics.registerFont(UnicodeCIDFont(font_name))

    # Calculate totals
    total_principal_paid = sum(
        (Decimal(str(p.principal_paid)) for p in payments), ZERO
    )
    total_interest_paid = sum(
        (Decimal(str(p.interest_paid)) for p in payments), ZERO
    )
    total_paid = total_principal_paid + total_interest_paid

    # Create PDF in memory
    pdf_buffer = BytesIO()

    document = SimpleDocTemplate(
        pdf_buffer,
        pagesize=A4,
        rightMargin=35,
        leftMargin=35,
        topMargin=35,
        bottomMargin=35
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        fontName=font_name,
        fontSize=20,
        leading=26,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#172554")
    )

    heading_style = ParagraphStyle(
        "ReportHeading",
        parent=styles["Heading2"],
        fontName=font_name,
        fontSize=13,
        leading=18,
        textColor=colors.HexColor("#172554"),
        spaceBefore=12,
        spaceAfter=8
    )

    normal_style = ParagraphStyle(
        "ReportNormal",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=9,
        leading=13
    )

    small_style = ParagraphStyle(
        "ReportSmall",
        parent=normal_style,
        fontSize=7,
        leading=9
    )

    story = []

    # Report title
    story.append(Paragraph("KD HOME FINANCE", title_style))
    story.append(Paragraph("Loan Payment History", normal_style))
    story.append(Spacer(1, 18))

    # Loan details
    story.append(Paragraph("Loan Details", heading_style))

    loan_data = [
        ["Field", "Value"],
        ["Counterparty", escape(loan.counterparty or "")],
        ["Loan Type", escape(loan.loan_type.title())],
        ["Direction", escape(loan.direction.title())],
        ["Principal Amount", f"¥{loan.principal_amount:,.0f}"],
        ["Monthly Interest Rate", f"{loan.monthly_interest_rate}%"],
        ["Repayment Method", escape(loan.repayment_method.title())],
        ["Loan Date", escape(loan.loan_date.strftime("%d %b %Y"))],
        ["Status", "Active" if loan.is_active else "Completed"],
    ]

    loan_table = Table(loan_data, colWidths=[150, 350])
    loan_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#172554")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))

    story.append(loan_table)
    story.append(Spacer(1, 18))

    # Payment history
    story.append(Paragraph("Payment History", heading_style))

    detail_data = [
        [
            "ID",
            "Payment Date",
            "Installment",
            "Principal Paid (JPY)",
            "Interest Paid (JPY)",
            "Total Payment (JPY)",
            "Note"
        ]
    ]

    for payment in payments:
        payment_total = (payment.principal_paid or ZERO) + (payment.interest_paid or ZERO)
        installment_text = f"#{payment.installment.installment_number}" if payment.installment else "Flexible"

        detail_data.append([
            Paragraph(str(payment.id), small_style),
            Paragraph(str(payment.payment_date), small_style),
            Paragraph(escape(installment_text), small_style),
            Paragraph(f"¥{payment.principal_paid:,.0f}", small_style),
            Paragraph(f"¥{payment.interest_paid:,.0f}", small_style),
            Paragraph(f"¥{payment_total:,.0f}", small_style),
            Paragraph(escape(payment.note or ""), small_style)
        ])

    if len(detail_data) == 1:
        detail_data.append([
            Paragraph("No payments recorded", small_style),
            "", "", "", "", "", ""
        ])

    detail_data.append([
        Paragraph("Total", small_style),
        "",
        "",
        Paragraph(f"¥{total_principal_paid:,.0f}", small_style),
        Paragraph(f"¥{total_interest_paid:,.0f}", small_style),
        Paragraph(f"¥{total_paid:,.0f}", small_style),
        ""
    ])

    details_table = LongTable(
        detail_data,
        colWidths=[40, 70, 60, 90, 90, 90, 100],
        repeatRows=1
    )

    details_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#172554")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (3, 1), (5, -1), "RIGHT"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e8edf7")),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor("#172554")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6)
    ]))

    story.append(details_table)

    # Build and return PDF
    document.build(story)
    pdf_buffer.seek(0)

    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"loan_payment_history_{loan_id}.pdf"
    )
