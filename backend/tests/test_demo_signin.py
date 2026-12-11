"""Reserved synthetic addresses work only in demo login, without bypassing credentials."""
import pytest
from pydantic import ValidationError
from core.config import settings
from database import SessionLocal
from models import User
from schemas.auth import LoginIn, SignupIn
from seed_data import DEMO_PASSWORD


def test_reserved_domain_rejected_without_demo_mode(monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    with pytest.raises(ValidationError):
        LoginIn(email="fixture@example.invalid", password="anything")


def test_demo_email_still_requires_valid_syntax_and_signup_stays_strict(monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    assert LoginIn(email="fixture@EXAMPLE.INVALID", password="anything").email == "fixture@example.invalid"
    for email in ("bad@@example.invalid", "@example.invalid", "bad address@example.invalid"):
        with pytest.raises(ValidationError): LoginIn(email=email, password="anything")
    with pytest.raises(ValidationError):
        SignupIn(name="Test Fixture", email="fixture@example.invalid", password=DEMO_PASSWORD)


def test_demo_login_authenticates_existing_account_and_rejects_wrong_password(client, make_user, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    user=make_user("advisor")
    email=f"fixture-{user.user_id}@example.invalid"
    with SessionLocal() as db:
        db.get(User,user.user_id).email=email
        db.commit()
    bad=client.post("/api/v1/auth/login",json={"email":email,"password":"Wrong password!"})
    assert bad.status_code==401
    good=client.post("/api/v1/auth/login",json={"email":email,"password":DEMO_PASSWORD})
    assert good.status_code==200,good.text
    assert good.json()["user"]["id"]==user.user_id
    assert good.json()["user"]["role"]=="advisor"
