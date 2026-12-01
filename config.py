
import os
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Load environment variables from .env
load_dotenv(os.path.join(BASE_DIR, ".env"))


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    if not SECRET_KEY:
        # Never ship a known secret; generate a per-process one so a
        # missing env var cannot silently use a public default.
        import secrets
        SECRET_KEY = secrets.token_hex(32)

    SQLALCHEMY_DATABASE_URI = (
        "sqlite:///" +
        os.path.join(BASE_DIR, "instance", "home_finance.db")
    )

    SQLALCHEMY_TRACK_MODIFICATIONS = False
