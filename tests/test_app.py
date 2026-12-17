from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend import app as genera


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    genera.Base.metadata.create_all(engine)
    monkeypatch.setattr(genera, "SessionLocal", sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
    monkeypatch.setattr(genera.settings, "upload_dir", tmp_path / "uploads")
    with TestClient(genera.app) as test_client:
        yield test_client
    engine.dispose()


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def verify_registered_user(client: TestClient, email: str, code: str) -> dict:
    result = client.post("/api/auth/verify-email", json={"email": email, "code": code})
    assert result.status_code == 200
    return result.json()


def test_combined_app_serves_frontend(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert '<div id="root"></div>' in response.text


def test_cors_allows_local_frontend_origins(client: TestClient) -> None:
    for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
        response = client.options("/api/auth/login", headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin


def test_registration_reports_missing_email_delivery(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(genera, "email_delivery_configured", lambda: False)
    response = client.post("/api/auth/register", json={
        "name": "New Donor",
        "email": "new-donor@example.com",
        "password": "generous-password-1",
        "role": "donor",
    })
    assert response.status_code == 503
    assert "SMTP" in response.json()["detail"]
    db = genera.SessionLocal()
    assert db.scalar(genera.select(genera.User).where(genera.User.email == "new-donor@example.com")) is None
    db.close()


def test_bill_lifecycle_and_role_permissions(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    hindsight_calls = []

    class FakeBanks:
        async def get_bank_profile(self, **kwargs):
            hindsight_calls.append(("get_bank", kwargs))
            from hindsight_client_api.exceptions import ApiException

            raise ApiException(status=404, reason="Not found")

        async def create_or_update_bank(self, **kwargs):
            hindsight_calls.append(("create_bank", kwargs))

    class FakeHindsight:
        def __init__(self, base_url, api_key=None):
            assert base_url == "http://hindsight.test"
            assert api_key == "mock-hindsight-key"
            self.banks = FakeBanks()

        def retain(self, **kwargs):
            hindsight_calls.append(("retain", kwargs))

        def recall(self, **kwargs):
            hindsight_calls.append(("recall", kwargs))
            from types import SimpleNamespace

            return SimpleNamespace(results=[SimpleNamespace(text="Donor is interested in education bills")])

        def close(self):
            hindsight_calls.append(("close", {}))

    import hindsight_client

    monkeypatch.setattr(genera.settings, "hindsight_base_url", "http://hindsight.test")
    monkeypatch.setattr(genera.settings, "hindsight_api_key", "mock-hindsight-key")
    monkeypatch.setattr(genera, "_hindsight_bank_ready", False)
    sent_otps: dict[str, str] = {}
    monkeypatch.setattr(genera, "email_delivery_configured", lambda: True)
    monkeypatch.setattr(genera, "send_otp_email", lambda email, code, purpose: sent_otps.__setitem__(email, code))
    monkeypatch.setattr(hindsight_client, "Hindsight", FakeHindsight)
    donor_response = client.post("/api/auth/register", json={
        "name": "Avery Donor", "email": "avery@example.com", "password": "generous-password-1", "role": "donor",
    })
    uploader_response = client.post("/api/auth/register", json={
        "name": "Sam Uploader", "email": "sam@example.com", "password": "community-password-1", "role": "uploader",
    })
    assert donor_response.status_code == 201
    assert uploader_response.status_code == 201
    donor = verify_registered_user(client, "avery@example.com", sent_otps["avery@example.com"])
    uploader = verify_registered_user(client, "sam@example.com", sent_otps["sam@example.com"])

    db = genera.SessionLocal()
    admin = genera.User(
        name="GENERA Admin", email="admin@example.com",
        password_hash=genera.hash_password("admin-password-1"), role="admin", email_verified=True,
    )
    db.add(admin)
    db.commit()
    db.close()
    admin_login = client.post("/api/auth/login", json={
        "email": "admin@example.com", "password": "admin-password-1",
    }).json()

    assert client.get("/api/bills").status_code == 401
    assert client.post("/api/auth/login", json={
        "email": "avery@example.com", "password": "incorrect-password-1",
    }).status_code == 401
    assert client.post("/api/auth/register", json={
        "name": "Bad Admin", "email": "bad-admin@example.com", "password": "admin-password-1", "role": "admin",
    }).status_code == 422
    assert client.post("/api/bills", headers=auth_header(uploader["token"]), data={
        "provider": "Northside Clinic", "category": "medical", "amount": "123.50",
    }, files={"file": ("spoofed.pdf", b"not a PDF", "application/pdf")}).status_code == 415

    file_bytes = b"%PDF-1.4\nGENERA utility bill amount due balance due community test"
    upload = client.post("/api/bills", headers=auth_header(uploader["token"]), data={
        "provider": "Northside Clinic", "category": "medical", "amount": "123.50",
        "due_date": "2027-01-15", "description": "Urgent care balance",
    }, files={"file": ("clinic-bill.pdf", file_bytes, "application/pdf")})
    assert upload.status_code == 201
    bill = upload.json()
    assert bill["status"] == "pending_review"
    assert client.post("/api/bills", headers=auth_header(uploader["token"]), data={
        "provider": "Northside Clinic", "category": "medical", "amount": "123.50",
        "due_date": "2027-01-15",
    }, files={"file": ("duplicate.pdf", file_bytes, "application/pdf")}).status_code == 409
    assert client.post("/api/payments/create-order", headers=auth_header(uploader["token"]), json={"bill_id": bill["id"]}).status_code == 403

    near_duplicate = client.post("/api/bills", headers=auth_header(uploader["token"]), data={
        "provider": "Northside Clinic", "category": "medical", "amount": "123.50",
        "due_date": "2027-01-15",
    }, files={"file": ("similar-bill.pdf", b"%PDF-1.4\nA different bill with the same details", "application/pdf")})
    assert near_duplicate.status_code == 201
    assert "Possible duplicate" in near_duplicate.json()["ai_notes"]
    rejected = client.patch(f"/api/admin/bills/{near_duplicate.json()['id']}/reject", headers=auth_header(admin_login["token"]), json={})
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    approved = client.patch(f"/api/admin/bills/{bill['id']}/approve", headers=auth_header(admin_login["token"]), json={})
    assert approved.status_code == 200
    assert approved.json()["status"] == "verified"
    assert len(client.get("/api/bills", headers=auth_header(donor["token"])).json()) == 1
    assert len(client.get("/api/recommendations", headers=auth_header(donor["token"])).json()) == 1
    assert any(call[0] == "create_bank" for call in hindsight_calls)

    import razorpay

    class FakeRazorpayClient:
        def __init__(self, auth):
            self.order = SimpleNamespace(create=lambda payload: {
                "id": "order_test_123",
                "amount": payload["amount"],
                "currency": payload["currency"],
            })

    monkeypatch.setattr(genera.settings, "razorpay_test_mode", True)
    monkeypatch.setattr(genera.settings, "razorpay_key_id", "rzp_test_123")
    monkeypatch.setattr(genera.settings, "razorpay_key_secret", "test-secret")
    monkeypatch.setattr(razorpay, "Client", FakeRazorpayClient)
    order = client.post("/api/payments/create-order", headers=auth_header(donor["token"]), json={"bill_id": bill["id"]})
    assert order.status_code == 200
    order_id = order.json()["order_id"]
    payment_id = "pay_test_123"
    signature = genera.hmac.new(
        b"test-secret",
        f"{order_id}|{payment_id}".encode(),
        genera.hashlib.sha256,
    ).hexdigest()
    payment = client.post("/api/payments/verify", headers=auth_header(donor["token"]), json={
        "razorpay_order_id": order_id,
        "razorpay_payment_id": payment_id,
        "razorpay_signature": signature,
    })
    assert payment.status_code == 200
    assert payment.json()["status"] == "captured"
    assert client.post("/api/payments/create-order", headers=auth_header(donor["token"]), json={"bill_id": bill["id"]}).status_code == 409
    assert len(client.get("/api/payments/history", headers=auth_header(donor["token"])).json()) == 1
    uploader_notifications = client.get("/api/notifications", headers=auth_header(uploader["token"])).json()
    assert len(uploader_notifications) == 3
    marked_read = client.patch(f"/api/notifications/{uploader_notifications[0]['id']}/read", headers=auth_header(uploader["token"]))
    assert marked_read.status_code == 200
    assert client.get("/api/notifications", headers=auth_header(uploader["token"])).json()[0]["is_read"] is True
    assert client.get(bill["file_url"], headers=auth_header(donor["token"])).status_code == 404
    assert client.get(bill["file_url"], headers=auth_header(uploader["token"])).content == file_bytes
    assert client.get(bill["file_url"], headers=auth_header(admin_login["token"])).content == file_bytes

    profile = client.put("/api/profile", headers=auth_header(donor["token"]), json={
        "name": "Avery", "preferences": ["medical", "education"],
    })
    assert profile.status_code == 200
    assert profile.json()["preferences"] == ["medical", "education"]
    assert any(call[0] == "retain" for call in hindsight_calls)
    assert any(call[0] == "recall" for call in hindsight_calls)