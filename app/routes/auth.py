
from datetime import date, timedelta

from flask import render_template, request, redirect, url_for, flash
from flask_login import login_user, logout_user, current_user, login_required
from sqlalchemy import or_

from app.financial_summary import (
    get_current_financial_summary,
    get_period_summary,
)
from app.routes import auth_bp
from app.extensions import db
from app.models import User, FinancialSettings


# -----------------------------
# User Registration
# -----------------------------
@auth_bp.route("/register", methods=["GET", "POST"])
def register():

    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not email or not password:
            flash("Please fill in all required fields.", "danger")
            return redirect(url_for("auth.register"))

        if len(password) < 8:
            flash("Password must be at least 8 characters.", "danger")
            return redirect(url_for("auth.register"))

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return redirect(url_for("auth.register"))

        existing_user = User.query.filter_by(email=email).first()

        if existing_user:
            flash("This email is already registered.", "danger")
            return redirect(url_for("auth.register"))

        try:
            user = User(
                username=username,
                email=email
            )

            user.set_password(password)

            db.session.add(user)
            db.session.flush()

            settings = FinancialSettings(
                user_id=user.id,
                currency="JPY",
                opening_cash_balance=0
            )

            db.session.add(settings)
            db.session.commit()

            flash("Registration successful! Please log in.", "success")

            return redirect(url_for("auth.login"))

        except Exception:
            db.session.rollback()
            flash("Registration failed. Please try again.", "danger")

    return render_template("auth/register.html")


# -----------------------------
# User Login
# -----------------------------
@auth_bp.route("/login", methods=["GET", "POST"])
def login():

    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        identifier = username or email
        user = User.query.filter(
            or_(
                User.email == identifier.lower(),
                User.username == identifier
            )
        ).first()

        if user and user.check_password(password):

            login_user(user)

            flash("Welcome back!", "success")

            return redirect(url_for("main.dashboard"))

        flash("Invalid email or password.", "danger")

    return render_template("auth/login.html")


# -----------------------------
# User Logout
# -----------------------------
@auth_bp.route("/logout", methods=["GET", "POST"])
def logout():

    if request.method == "GET":
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login"))

        return render_template("auth/logout.html", user=current_user)

    if current_user.is_authenticated:
        logout_user()
        flash("You have been logged out.", "success")

    return redirect(url_for("auth.login"))


# -----------------------------
# User Profile
# -----------------------------
@auth_bp.route("/profile")
@login_required
def profile():
    today = date.today()
    settings = current_user.financial_settings
    financial_summary = get_current_financial_summary(
        current_user.id,
        today,
        settings.opening_cash_balance if settings else 0
    )
    year_summary = get_period_summary(
        current_user.id,
        date(today.year, 1, 1),
        today + timedelta(days=1)
    )

    return render_template(
        "auth/profile.html",
        user=current_user,
        settings=settings,
        financial_summary=financial_summary,
        year_to_date_net_cash_movement=year_summary["net_cash_movement"],
    )


# -----------------------------
# Edit Profile
# -----------------------------
@auth_bp.route("/profile/edit", methods=["GET", "POST"])
@login_required
def edit_profile():

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()

        if not username or not email:
            flash("Please fill in all required fields.", "danger")
            return redirect(url_for("auth.edit_profile"))

        existing_user = User.query.filter(
            User.email == email,
            User.id != current_user.id
        ).first()

        if existing_user:
            flash("This email is already registered.", "danger")
            return redirect(url_for("auth.edit_profile"))

        try:
            current_user.username = username
            current_user.email = email
            db.session.commit()

            flash("Profile updated successfully!", "success")
            return redirect(url_for("auth.profile"))

        except Exception:
            db.session.rollback()
            flash("Failed to update profile. Please try again.", "danger")

    return render_template("auth/edit_profile.html", user=current_user)


# -----------------------------
# Password Change
# -----------------------------
@auth_bp.route("/profile/password", methods=["GET", "POST"])
@login_required
def change_password():

    if request.method == "POST":

        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not current_password or not new_password or not confirm_password:
            flash("Please fill in all fields.", "danger")
            return redirect(url_for("auth.change_password"))

        if not current_user.check_password(current_password):
            flash("Current password is incorrect.", "danger")
            return redirect(url_for("auth.change_password"))

        if len(new_password) < 8:
            flash("New password must be at least 8 characters.", "danger")
            return redirect(url_for("auth.change_password"))

        if new_password != confirm_password:
            flash("New passwords do not match.", "danger")
            return redirect(url_for("auth.change_password"))

        try:
            current_user.set_password(new_password)
            db.session.commit()

            flash("Password changed successfully!", "success")
            return redirect(url_for("auth.profile"))

        except Exception:
            db.session.rollback()
            flash("Failed to change password. Please try again.", "danger")

    return render_template("auth/change_password.html", user=current_user)


# -----------------------------
# Security Settings
# -----------------------------
@auth_bp.route("/profile/security")
@login_required
def security_settings():

    return render_template("auth/security.html", user=current_user)
