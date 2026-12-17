from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets
import smtplib
import ssl
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.config import Settings, settings
from database.models import (
	Base,
	Bill,
	Notification,
	OTPCode,
	Payment,
	RazorpayPayment,
	RevokedSession,
	User,
)
from database.session import SessionLocal, engine


settings.upload_dir.mkdir(parents=True, exist_ok=True)
app = FastAPI(title="GENERA API", version="1.0.0")
app.add_middleware(
	CORSMiddleware,
	allow_origins=[origin.strip().rstrip("/") for origin in settings.frontend_origins.split(",") if origin.strip()],
	allow_credentials=True,
	allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
	allow_headers=["Authorization", "Content-Type"],
)
DIST_DIR = Path(__file__).resolve().parent.parent / "dist"
ASSETS_DIR = DIST_DIR / "assets"
if ASSETS_DIR.is_dir():
	app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="frontend-assets")
bearer = HTTPBearer(auto_error=False)
ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
CATEGORIES = {"electricity", "medical", "education", "water", "other"}
_hindsight_bank_ready = False


def get_db() -> Iterator[Session]:
	with SessionLocal() as db:
		yield db


def hash_password(password: str) -> str:
	salt = secrets.token_bytes(16)
	digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
	return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
	try:
		salt_hex, digest_hex = stored.split(":", 1)
		expected = bytes.fromhex(digest_hex)
		actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
		return hmac.compare_digest(actual, expected)
	except (ValueError, TypeError):
		return False


def otp_hash(email: str, code: str, purpose: str) -> str:
	value = f"{email.lower()}:{purpose}:{code}:{settings.secret_key}"
	return hashlib.sha256(value.encode()).hexdigest()


def email_delivery_configured() -> bool:
	return all((settings.smtp_host, settings.smtp_username, settings.smtp_password, settings.smtp_from_email))


def send_otp_email(email: str, code: str, purpose: str) -> None:
	if not email_delivery_configured():
		raise RuntimeError("Email delivery is not configured")
	message = EmailMessage()
	message["From"] = settings.smtp_from_email
	message["To"] = email
	message["Subject"] = "Your GENERA verification code"
	message.set_content(
		f"Your GENERA {purpose.replace('_', ' ')} code is {code}. "
		"It expires in 10 minutes. Do not share this code."
	)
	context = ssl.create_default_context()
	with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
		if settings.smtp_use_tls:
			smtp.starttls(context=context)
		smtp.login(settings.smtp_username, settings.smtp_password)
		smtp.send_message(message)


def _encode_base64url(value: bytes) -> str:
	return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _decode_base64url(value: str) -> bytes:
	return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def make_token(user: User) -> str:
	header = _encode_base64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
	payload = _encode_base64url(json.dumps({
		"sub": user.id,
		"role": user.role,
		"jti": secrets.token_hex(16),
		"iat": int(time.time()),
		"exp": int(time.time()) + 60 * 60 * 12,
	}).encode())
	message = f"{header}.{payload}"
	signature = hmac.new(settings.secret_key.encode(), message.encode(), hashlib.sha256).digest()
	return f"{message}.{_encode_base64url(signature)}"


def current_user(
	credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
	db: Session = Depends(get_db),
) -> User:
	if not credentials:
		raise HTTPException(status_code=401, detail="Sign in to continue")
	try:
		header, payload, signature = credentials.credentials.split(".")
		message = f"{header}.{payload}"
		expected = hmac.new(settings.secret_key.encode(), message.encode(), hashlib.sha256).digest()
		supplied = _decode_base64url(signature)
		if not hmac.compare_digest(expected, supplied):
			raise ValueError
		claims = json.loads(_decode_base64url(payload))
		if int(claims["exp"]) < time.time():
			raise ValueError
		jti = claims.get("jti")
		if not jti or db.get(RevokedSession, jti):
			raise ValueError
		user = db.get(User, int(claims["sub"]))
		if user is None:
			raise ValueError
		return user
	except (ValueError, KeyError, TypeError, json.JSONDecodeError):
		raise HTTPException(status_code=401, detail="Your session is invalid or expired") from None


def require_role(*roles: str) -> Callable[..., User]:
	def check(user: User = Depends(current_user)) -> User:
		if user.role not in roles:
			raise HTTPException(status_code=403, detail="You do not have permission to do that")
		return user

	return check


def public_user(user: User) -> dict[str, Any]:
	return {
		"id": user.id,
		"name": user.name,
		"email": user.email,
		"role": user.role,
		"email_verified": user.email_verified,
		"preferences": json.loads(user.preferences),
		"created_at": user.created_at.isoformat(),
	}


def public_bill(bill: Bill, db: Session) -> dict[str, Any]:
	payment = db.scalar(select(Payment).where(Payment.bill_id == bill.id))
	return {
		"id": bill.id,
		"provider": bill.provider,
		"category": bill.category,
		"amount": bill.amount,
		"currency": bill.currency,
		"due_date": bill.due_date.isoformat() if bill.due_date else None,
		"description": bill.description,
		"filename": bill.original_filename,
		"status": bill.status,
		"ai_confidence": bill.ai_confidence,
		"ai_notes": bill.ai_notes,
		"created_at": bill.created_at.isoformat(),
		"uploader": "Community member",
		"file_url": f"/api/bills/{bill.id}/file",
		"payment": payment.status if payment else None,
	}


class RegisterPayload(BaseModel):
	name: str = Field(min_length=2, max_length=100)
	email: EmailStr
	password: str = Field(min_length=10, max_length=128)
	role: str


class LoginPayload(BaseModel):
	email: EmailStr
	password: str


class OTPPayload(BaseModel):
	email: EmailStr
	code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ForgotPasswordPayload(BaseModel):
	email: EmailStr


class ResetPasswordPayload(BaseModel):
	email: EmailStr
	code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
	password: str = Field(min_length=10, max_length=128)


class ProfilePayload(BaseModel):
	name: str = Field(min_length=2, max_length=100)
	preferences: list[str] = Field(default_factory=list, max_length=5)


class ReviewPayload(BaseModel):
	note: str | None = Field(default=None, max_length=500)


class CreatePaymentPayload(BaseModel):
	bill_id: int = Field(gt=0)


class VerifyPaymentPayload(BaseModel):
	razorpay_order_id: str = Field(min_length=1, max_length=80)
	razorpay_payment_id: str = Field(min_length=1, max_length=80)
	razorpay_signature: str = Field(min_length=1, max_length=255)


@app.get("/api/health")
def health() -> dict[str, Any]:
	result: dict[str, Any] = {
		"status": "ok",
		"service": "genera-api",
		"mongodb": "not_configured",
	}
	if settings.mongodb_uri:
		try:
			from pymongo import MongoClient

			client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=2000)
			client.admin.command("ping")
			result["mongodb"] = "connected"
			client.close()
		except Exception:
			result["mongodb"] = "unavailable"
	return result


@app.post("/api/auth/register", status_code=201)
def register(payload: RegisterPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
	email = str(payload.email).lower()
	if payload.role not in {"donor", "uploader"}:
		raise HTTPException(status_code=422, detail="Choose donor or uploader")
	if db.scalar(select(User).where(User.email == email)):
		raise HTTPException(status_code=409, detail="An account with this email already exists")
	user = User(
		name=payload.name.strip(),
		email=email,
		password_hash=hash_password(payload.password),
		role=payload.role,
		email_verified=False,
	)
	db.add(user)
	code = f"{secrets.randbelow(1000000):06d}"
	db.add(
		OTPCode(
			email=email,
			purpose="email_verify",
			code_hash=otp_hash(email, code, "email_verify"),
			expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
		)
	)
	try:
		send_otp_email(email, code, "email verification")
	except Exception:
		db.rollback()
		email_not_configured = not email_delivery_configured()
		status_code = 503 if email_not_configured else 502
		detail = (
			"Email delivery is not configured. Set SMTP settings before registering."
			if email_not_configured
			else "Verification email could not be sent. Try again."
		)
		raise HTTPException(status_code=status_code, detail=detail) from None
	db.commit()
	db.refresh(user)
	return {"verification_required": True, "email": email, "message": "Verification code sent to your email"}


@app.post("/api/auth/login")
def login(payload: LoginPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
	user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
	if user is None or not verify_password(payload.password, user.password_hash):
		raise HTTPException(status_code=401, detail="Email or password is incorrect")
	if not user.email_verified:
		raise HTTPException(status_code=403, detail="Verify your email before signing in")
	return {"token": make_token(user), "user": public_user(user)}


def consume_otp(db: Session, email: str, purpose: str, code: str) -> OTPCode:
	record = db.scalar(
		select(OTPCode)
		.where(OTPCode.email == email, OTPCode.purpose == purpose)
		.order_by(OTPCode.created_at.desc())
	)
	if record is None:
		raise HTTPException(status_code=400, detail="No active verification code")
	now = datetime.now(timezone.utc)
	expires_at = record.expires_at
	if expires_at.tzinfo is None:
		expires_at = expires_at.replace(tzinfo=timezone.utc)
	if expires_at < now:
		db.delete(record)
		db.commit()
		raise HTTPException(status_code=400, detail="Verification code expired")
	if record.attempts >= 5:
		raise HTTPException(status_code=429, detail="Too many incorrect attempts")
	if not hmac.compare_digest(record.code_hash, otp_hash(email, code, purpose)):
		record.attempts += 1
		db.commit()
		raise HTTPException(status_code=400, detail="Incorrect verification code")
	db.delete(record)
	return record


@app.post("/api/auth/resend-otp")
def resend_otp(payload: ForgotPasswordPayload, db: Session = Depends(get_db)) -> dict[str, str]:
	email = str(payload.email).lower()
	user = db.scalar(select(User).where(User.email == email))
	if user is None:
		raise HTTPException(status_code=404, detail="Account not found")
	if user.email_verified:
		raise HTTPException(status_code=409, detail="Email is already verified")
	code = f"{secrets.randbelow(1000000):06d}"
	db.query(OTPCode).filter(
		OTPCode.email == email,
		OTPCode.purpose == "email_verify",
	).delete()
	db.add(
		OTPCode(
			email=email,
			purpose="email_verify",
			code_hash=otp_hash(email, code, "email_verify"),
			expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
		)
	)
	try:
		send_otp_email(email, code, "email verification")
	except Exception:
		db.rollback()
		status_code = 503 if not email_delivery_configured() else 502
		raise HTTPException(status_code=status_code, detail="Verification email could not be sent. Configure SMTP and try again.") from None
	db.commit()
	return {"message": "A new verification code was sent"}


@app.post("/api/auth/verify-email")
def verify_email(payload: OTPPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
	email = str(payload.email).lower()
	consume_otp(db, email, "email_verify", payload.code)
	user = db.scalar(select(User).where(User.email == email))
	if user is None:
		raise HTTPException(status_code=404, detail="Account not found")
	user.email_verified = True
	db.commit()
	return {"message": "Email verified", "token": make_token(user), "user": public_user(user)}


@app.post("/api/auth/forgot-password")
def forgot_password(payload: ForgotPasswordPayload, db: Session = Depends(get_db)) -> dict[str, str]:
	if not email_delivery_configured():
		raise HTTPException(status_code=503, detail="Email delivery is not configured. Set SMTP settings to reset passwords.")
	email = str(payload.email).lower()
	user = db.scalar(select(User).where(User.email == email))
	if user:
		code = f"{secrets.randbelow(1000000):06d}"
		db.query(OTPCode).filter(
			OTPCode.email == email,
			OTPCode.purpose == "password_reset",
		).delete()
		db.add(
			OTPCode(
				email=email,
				purpose="password_reset",
				code_hash=otp_hash(email, code, "password_reset"),
				expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
			)
		)
		try:
			send_otp_email(email, code, "password reset")
		except Exception:
			db.rollback()
			raise HTTPException(status_code=502, detail="Password reset email could not be sent. Try again.") from None
		db.commit()
	return {"message": "If the account exists, a password reset code was sent"}


@app.post("/api/auth/reset-password")
def reset_password(payload: ResetPasswordPayload, db: Session = Depends(get_db)) -> dict[str, str]:
	email = str(payload.email).lower()
	consume_otp(db, email, "password_reset", payload.code)
	user = db.scalar(select(User).where(User.email == email))
	if user is None:
		raise HTTPException(status_code=404, detail="Account not found")
	user.password_hash = hash_password(payload.password)
	db.commit()
	return {"message": "Password updated"}


@app.post("/api/auth/logout")
def logout(
	_: User = Depends(current_user),
	credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
	db: Session = Depends(get_db),
) -> dict[str, bool]:
	if not credentials:
		raise HTTPException(status_code=401, detail="Sign in to continue")
	try:
		_, payload, _ = credentials.credentials.split(".")
		claims = json.loads(_decode_base64url(payload))
		db.merge(
			RevokedSession(
				jti=claims["jti"],
				expires_at=datetime.fromtimestamp(int(claims["exp"]), timezone.utc),
			)
		)
		db.commit()
	except (ValueError, KeyError, TypeError, json.JSONDecodeError):
		raise HTTPException(status_code=401, detail="Your session is invalid") from None
	return {"success": True}


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)) -> dict[str, Any]:
	return public_user(user)


@app.get("/api/profile")
def get_profile(user: User = Depends(current_user)) -> dict[str, Any]:
	return public_user(user)


@app.put("/api/profile")
def update_profile(
	payload: ProfilePayload,
	db: Session = Depends(get_db),
	user: User = Depends(current_user),
) -> dict[str, Any]:
	user.name = payload.name.strip()
	user.preferences = json.dumps(list(dict.fromkeys(payload.preferences)))
	db.commit()
	db.refresh(user)
	return public_user(user)


async def extract_text(filename: str, content: bytes) -> str:
	if Path(filename).suffix.lower() != ".pdf":
		return ""
	try:
		from io import BytesIO

		from pypdf import PdfReader

		pages = PdfReader(BytesIO(content)).pages[:8]
		return "\n".join(page.extract_text() or "" for page in pages)[:10000]
	except Exception:
		return ""


async def analyze_bill(
	text: str,
	metadata: dict[str, Any],
	image_data_url: str | None = None,
) -> tuple[float, str]:
	if settings.groq_api_key and (text.strip() or image_data_url):
		try:
			from groq import Groq

			request_data = {"metadata": metadata, "bill_text": text[:6000]}
			user_content: Any = json.dumps(request_data)
			if image_data_url:
				user_content = [
					{"type": "text", "text": json.dumps(request_data)},
					{"type": "image_url", "image_url": {"url": image_data_url}},
				]
			result = Groq(api_key=settings.groq_api_key).chat.completions.create(
				model="meta-llama/llama-4-scout-17b-16e-instruct" if image_data_url else "llama-3.3-70b-versatile",
				messages=[
					{
						"role": "system",
						"content": (
							"Assess whether this looks like a genuine unpaid bill. "
							"Return JSON with confidence (0-1) and note (under 160 chars). "
							"Do not claim certainty."
						),
					},
					{"role": "user", "content": user_content},
				],
				response_format={"type": "json_object"},
				temperature=0,
			)
			data = json.loads(result.choices[0].message.content or "{}")
			confidence = max(0.0, min(1.0, float(data.get("confidence", 0))))
			note = str(data.get("note", "AI review completed"))[:500]
			return confidence, note
		except Exception:
			pass
	bill_terms = len(
		re.findall(
			r"\b(invoice|amount due|balance due|utility|tuition|patient|due date|bill)\b",
			text,
			re.I,
		)
	)
	confidence = min(0.78, 0.3 + bill_terms * 0.08) if text else 0.35
	note = "Automated checks complete; a human admin must approve this bill."
	if image_data_url and not settings.groq_api_key:
		note = "Image review needs a Groq API key; human admin review is required."
	return confidence, note


@app.post("/api/bills", status_code=201)
async def upload_bill(
	file: UploadFile = File(...),
	provider: str = Form(..., min_length=2, max_length=120),
	category: str = Form(...),
	amount: float = Form(..., gt=0, le=1000000),
	due_date: date | None = Form(default=None),
	description: str = Form(default="", max_length=500),
	db: Session = Depends(get_db),
	user: User = Depends(require_role("uploader")),
) -> dict[str, Any]:
	suffix = Path(file.filename or "").suffix.lower()
	if suffix not in ALLOWED_EXTENSIONS:
		raise HTTPException(status_code=415, detail="Upload a PDF, PNG, JPG, or WebP file")
	if category not in CATEGORIES:
		raise HTTPException(status_code=422, detail="Choose a supported bill category")
	max_bytes = settings.max_upload_mb * 1024 * 1024
	content = await file.read(max_bytes + 1)
	if not content or len(content) > max_bytes:
		raise HTTPException(
			status_code=413,
			detail=f"File must be smaller than {settings.max_upload_mb} MB",
		)
	signatures = {
		".pdf": content.startswith(b"%PDF-"),
		".png": content.startswith(b"\x89PNG\r\n\x1a\n"),
		".jpg": content.startswith(b"\xff\xd8\xff"),
		".jpeg": content.startswith(b"\xff\xd8\xff"),
		".webp": content.startswith(b"RIFF") and content[8:12] == b"WEBP",
	}
	if not signatures[suffix]:
		raise HTTPException(status_code=415, detail="The file contents do not match the selected file type")
	digest = hashlib.sha256(content).hexdigest()
	duplicate = db.scalar(select(Bill).where(Bill.file_hash == digest))
	if duplicate:
		raise HTTPException(
			status_code=409,
			detail=f"This file matches bill #{duplicate.id}; it was not uploaded",
		)
	near_duplicate = db.scalar(select(Bill).where(
		Bill.provider.ilike(provider.strip()), Bill.amount == amount, Bill.due_date == due_date,
		Bill.status != "rejected",
	))
	stored_name = f"{uuid.uuid4().hex}{suffix}"
	settings.upload_dir.mkdir(parents=True, exist_ok=True)
	(settings.upload_dir / stored_name).write_bytes(content)
	extracted = await extract_text(file.filename or "bill.pdf", content)
	image_data_url = None
	if suffix in {".png", ".jpg", ".jpeg", ".webp"} and settings.groq_api_key and len(content) <= 4 * 1024 * 1024:
		media_types = {
			".png": "image/png",
			".jpg": "image/jpeg",
			".jpeg": "image/jpeg",
			".webp": "image/webp",
		}
		media_type = media_types[suffix]
		image_data_url = f"data:{media_type};base64,{base64.b64encode(content).decode()}"
	metadata = {
		"provider": provider,
		"category": category,
		"amount": amount,
		"due_date": str(due_date),
	}
	confidence, note = await analyze_bill(extracted, metadata, image_data_url)
	if near_duplicate:
		note = f"Possible duplicate of bill #{near_duplicate.id}. Admin review required. {note}"[:500]
	bill = Bill(
		uploader_id=user.id, provider=provider.strip(), category=category, amount=amount, due_date=due_date,
		description=description.strip(),
		original_filename=Path(file.filename or "bill").name[:255],
		stored_filename=stored_name,
		content_type={
			".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
			".jpeg": "image/jpeg", ".webp": "image/webp",
		}[suffix],
		file_hash=digest, ai_confidence=confidence, ai_notes=note,
	)
	db.add(bill)
	try:
		db.commit()
	except IntegrityError:
		db.rollback()
		(settings.upload_dir / stored_name).unlink(missing_ok=True)
		raise HTTPException(status_code=409, detail="This bill was already uploaded") from None
	db.refresh(bill)
	return public_bill(bill, db)


@app.get("/api/bills")
def list_bills(
	search: str = "",
	category: str = "all",
	db: Session = Depends(get_db),
	user: User = Depends(current_user),
) -> list[dict[str, Any]]:
	query = select(Bill).order_by(Bill.created_at.desc())
	if user.role == "donor":
		query = query.where(Bill.status == "verified")
	elif user.role == "uploader":
		query = query.where(Bill.uploader_id == user.id)
	if category != "all":
		query = query.where(Bill.category == category)
	if search.strip():
		needle = f"%{search.strip()}%"
		query = query.where(Bill.provider.ilike(needle) | Bill.description.ilike(needle) | Bill.category.ilike(needle))
	return [public_bill(bill, db) for bill in db.scalars(query).all()]


@app.get("/api/admin/bills")
def admin_bills(
	db: Session = Depends(get_db),
	_: User = Depends(require_role("admin")),
) -> list[dict[str, Any]]:
	bills = db.scalars(select(Bill).order_by(Bill.created_at.desc())).all()
	return [public_bill(bill, db) for bill in bills]


@app.patch("/api/admin/bills/{bill_id}/approve")
def approve_bill(
	bill_id: int,
	payload: ReviewPayload,
	db: Session = Depends(get_db),
	_: User = Depends(require_role("admin")),
) -> dict[str, Any]:
	bill = db.get(Bill, bill_id)
	if bill is None or bill.status != "pending_review":
		raise HTTPException(status_code=404, detail="Pending bill not found")
	bill.status = "verified"
	bill.ai_notes = payload.note or "Approved by a GENERA administrator"
	db.add(Notification(user_id=bill.uploader_id, message=f"Your {bill.category} bill was approved and is ready for sponsorship."))
	db.commit()
	return public_bill(bill, db)


@app.patch("/api/admin/bills/{bill_id}/reject")
def reject_bill(
	bill_id: int,
	payload: ReviewPayload,
	db: Session = Depends(get_db),
	_: User = Depends(require_role("admin")),
) -> dict[str, Any]:
	bill = db.get(Bill, bill_id)
	if bill is None or bill.status != "pending_review":
		raise HTTPException(status_code=404, detail="Pending bill not found")
	bill.status = "rejected"
	bill.ai_notes = payload.note or "Please contact support for more information."
	db.add(Notification(user_id=bill.uploader_id, message=f"Your {bill.category} bill needs an update before it can be listed."))
	db.commit()
	return public_bill(bill, db)


def get_hindsight_client() -> Any:
	global _hindsight_bank_ready
	from hindsight_client import Hindsight
	from hindsight_client_api.exceptions import ApiException
	from hindsight_client_api.models.create_bank_request import CreateBankRequest

	client = Hindsight(base_url=settings.hindsight_base_url, api_key=settings.hindsight_api_key)
	if not _hindsight_bank_ready:
		try:
			asyncio.run(client.banks.get_bank_profile(bank_id=settings.hindsight_bank_id, _request_timeout=5))
		except ApiException as error:
			if error.status != 404:
				client.close()
				raise
			asyncio.run(client.banks.create_or_update_bank(
				bank_id=settings.hindsight_bank_id,
				create_bank_request=CreateBankRequest(
					name="GENERA donor preferences",
					mission="Remember donor interests and past sponsorship categories to personalize bill recommendations.",
				),
				_request_timeout=5,
			))
		_hindsight_bank_ready = True
	return client


def remember_donation(donor: User, bill: Bill) -> None:
	preferences = list(dict.fromkeys(json.loads(donor.preferences) + [bill.category]))[:5]
	donor.preferences = json.dumps(preferences)
	with SessionLocal() as db:
		db.merge(donor)
		db.commit()
	if settings.hindsight_base_url:
		hindsight = None
		try:
			hindsight = get_hindsight_client()
			hindsight.retain(
				bank_id=settings.hindsight_bank_id,
				content=f"Donor {donor.id} sponsored a {bill.category} bill and is interested in this category.",
			)
		except Exception:
			pass
		finally:
			if hindsight:
				hindsight.close()


def razorpay_client() -> Any:
	if not settings.razorpay_test_mode:
		raise HTTPException(status_code=503, detail="Razorpay real payments are disabled")
	if not settings.razorpay_key_id or not settings.razorpay_key_secret:
		raise HTTPException(status_code=503, detail="Razorpay test credentials are not configured")
	try:
		import razorpay
	except ImportError:
		raise HTTPException(status_code=503, detail="Razorpay SDK is not installed") from None
	return razorpay.Client(auth=(settings.razorpay_key_id, settings.razorpay_key_secret))


@app.post("/api/payments/create-order")
def create_razorpay_order(
	payload: CreatePaymentPayload,
	db: Session = Depends(get_db),
	donor: User = Depends(require_role("donor")),
) -> dict[str, Any]:
	bill = db.get(Bill, payload.bill_id)
	if db.scalar(select(RazorpayPayment).where(RazorpayPayment.bill_id == payload.bill_id, RazorpayPayment.status.in_(["created", "captured"]))):
		raise HTTPException(status_code=409, detail="A payment for this bill is already in progress or completed")
	if bill is None or bill.status != "verified":
		raise HTTPException(status_code=404, detail="Verified bill not found")
	client = razorpay_client()
	receipt = f"genera-{bill.id}-{secrets.token_hex(8)}"
	try:
		order = client.order.create({
			"amount": int(round(float(bill.amount) * 100)),
			"currency": "INR",
			"receipt": receipt,
			"payment_capture": 1,
			"notes": {"bill_id": str(bill.id), "donor_id": str(donor.id), "test_mode": "true"},
		})
	except Exception as error:
		raise HTTPException(status_code=502, detail="Payment gateway could not create an order") from error
	payment = RazorpayPayment(
		bill_id=bill.id,
		donor_id=donor.id,
		razorpay_order_id=str(order["id"]),
		amount_paise=int(order["amount"]),
		currency=str(order["currency"]),
		status="created",
		receipt=receipt,
	)
	db.add(payment)
	db.commit()
	db.refresh(payment)
	return {
		"key": settings.razorpay_key_id,
		"order_id": payment.razorpay_order_id,
		"amount": payment.amount_paise,
		"currency": payment.currency,
		"name": "GENERA",
		"description": f"Sponsorship for {bill.provider}",
		"receipt": payment.receipt,
	}


@app.post("/api/payments/verify")
def verify_razorpay_payment(
	payload: VerifyPaymentPayload,
	db: Session = Depends(get_db),
	donor: User = Depends(require_role("donor")),
) -> dict[str, Any]:
	payment = db.scalar(select(RazorpayPayment).where(
		RazorpayPayment.razorpay_order_id == payload.razorpay_order_id,
		RazorpayPayment.donor_id == donor.id,
	))
	if payment is None:
		raise HTTPException(status_code=404, detail="Payment order not found")
	if payment.status == "captured":
		return {
			"id": payment.id,
			"bill_id": payment.bill_id,
			"amount": payment.amount_paise / 100,
			"status": "captured",
			"razorpay_order_id": payment.razorpay_order_id,
			"razorpay_payment_id": payment.razorpay_payment_id,
			"receipt": payment.receipt,
		}
	message = f"{payload.razorpay_order_id}|{payload.razorpay_payment_id}"
	key_secret = settings.razorpay_key_secret or ""
	expected = hmac.new(
		key_secret.encode(),
		message.encode(),
		hashlib.sha256,
	).hexdigest()
	if not hmac.compare_digest(expected, payload.razorpay_signature):
		payment.status = "failed"
		payment.error_description = "Signature verification failed"
		db.commit()
		raise HTTPException(status_code=400, detail="Payment signature verification failed")
	payment.razorpay_payment_id = payload.razorpay_payment_id
	payment.razorpay_signature = payload.razorpay_signature
	payment.status = "captured"
	payment.updated_at = datetime.now(timezone.utc)
	bill = db.get(Bill, payment.bill_id)
	if bill:
		bill.status = "paid"
	db.add(Notification(user_id=db.get(Bill, payment.bill_id).uploader_id,
		message=f"Your bill received a GENERA sponsorship of Rs.{payment.amount_paise / 100:,.2f}."))
	try:
		db.commit()
	except IntegrityError:
		db.rollback()
		raise HTTPException(status_code=409, detail="This payment has already been recorded") from None
	db.refresh(payment)
	remember_donation(donor, bill)
	return {
		"id": payment.id,
		"bill_id": payment.bill_id,
		"amount": payment.amount_paise / 100,
		"status": "captured",
		"razorpay_order_id": payment.razorpay_order_id,
		"razorpay_payment_id": payment.razorpay_payment_id,
		"receipt": payment.receipt,
	}


@app.post("/api/payments/webhook")
async def razorpay_webhook(
	request: Request,
	db: Session = Depends(get_db),
) -> dict[str, bool]:
	body = await request.body()
	signature = request.headers.get("X-Razorpay-Signature", "")
	if not settings.razorpay_webhook_secret:
		raise HTTPException(status_code=503, detail="Razorpay webhook secret is not configured")
	expected = hmac.new(settings.razorpay_webhook_secret.encode(), body, hashlib.sha256).hexdigest()
	if not hmac.compare_digest(expected, signature):
		raise HTTPException(status_code=400, detail="Invalid webhook signature")
	try:
		event = json.loads(body)
	except json.JSONDecodeError:
		raise HTTPException(status_code=400, detail="Invalid webhook payload")
	event_name = str(event.get("event", ""))
	payment_data = event.get("payload", {}).get("payment", {})
	entity = payment_data.get("entity", {})
	order_id = str(entity.get("order_id", "") or "")
	payment_id = str(entity.get("id", "") or "")
	if event_name == "payment.captured":
		status = "captured"
	elif event_name in {"payment.failed", "payment.cancelled"}:
		status = "failed"
	else:
		status = "pending"
	if order_id:
		payment = db.scalar(select(RazorpayPayment).where(RazorpayPayment.razorpay_order_id == order_id))
		if payment:
			payment.status = status
			payment.razorpay_payment_id = payment_id or payment.razorpay_payment_id
			payment.updated_at = datetime.now(timezone.utc)
			if status == "failed":
				payment.error_description = str(entity.get("error_description", "Payment failed") or "Payment failed")
			db.commit()
	return {"received": True}


@app.get("/api/payments/history")
def razorpay_payment_history(
	db: Session = Depends(get_db),
	user: User = Depends(current_user),
) -> list[dict[str, Any]]:
	query = select(RazorpayPayment).where(RazorpayPayment.donor_id == user.id) if user.role == "donor" else select(RazorpayPayment)
	results = db.scalars(query.order_by(RazorpayPayment.created_at.desc())).all()
	return [
		{
			"id": item.id,
			"bill_id": item.bill_id,
			"amount": item.amount_paise / 100,
			"currency": item.currency,
			"status": item.status,
			"razorpay_order_id": item.razorpay_order_id,
			"razorpay_payment_id": item.razorpay_payment_id,
			"receipt": item.receipt,
			"error_description": item.error_description,
			"created_at": item.created_at.isoformat(),
		}
		for item in results
	]


@app.get("/api/recommendations")
def recommendations(
	db: Session = Depends(get_db),
	donor: User = Depends(require_role("donor")),
) -> list[dict[str, Any]]:
	bills = db.scalars(select(Bill).where(Bill.status == "verified").order_by(Bill.created_at.desc())).all()
	preferences = json.loads(donor.preferences)
	if settings.hindsight_base_url:
		hindsight = None
		try:
			hindsight = get_hindsight_client()
			memories = hindsight.recall(
				bank_id=settings.hindsight_bank_id,
				query=f"Recommend bill categories for donor {donor.id} based on their past sponsorships.",
			)
			memory_text = " ".join(item.text.lower() for item in memories.results or [])
			preferences.extend(category for category in CATEGORIES if category in memory_text and category not in preferences)
		except Exception:
			pass
		finally:
			if hindsight:
				hindsight.close()
	bills.sort(key=lambda bill: (bill.category in preferences, bill.created_at), reverse=True)
	return [public_bill(bill, db) for bill in bills[:8]]


@app.get("/api/payments")
def payment_history(
	db: Session = Depends(get_db),
	user: User = Depends(current_user),
) -> list[dict[str, Any]]:
	if user.role == "donor":
		query = select(Payment).where(Payment.donor_id == user.id)
	else:
		query = select(Payment).join(Bill).where(Bill.uploader_id == user.id)

	payments = db.scalars(query.order_by(Payment.created_at.desc())).all()
	return [
		{
			"id": payment.id,
			"bill_id": payment.bill_id,
			"amount": payment.amount,
			"status": payment.status,
			"transaction_ref": payment.transaction_ref,
			"created_at": payment.created_at.isoformat(),
		}
		for payment in payments
	]


@app.get("/api/notifications")
def notifications(
	db: Session = Depends(get_db),
	user: User = Depends(current_user),
) -> list[dict[str, Any]]:
	items = db.scalars(
		select(Notification)
		.where(Notification.user_id == user.id)
		.order_by(Notification.created_at.desc())
	).all()
	return [
		{
			"id": item.id,
			"message": item.message,
			"is_read": item.is_read,
			"created_at": item.created_at.isoformat(),
		}
		for item in items
	]


@app.patch("/api/notifications/{notification_id}/read")
def read_notification(
	notification_id: int,
	db: Session = Depends(get_db),
	user: User = Depends(current_user),
) -> dict[str, bool]:
	item = db.get(Notification, notification_id)
	if item is None or item.user_id != user.id:
		raise HTTPException(status_code=404, detail="Notification not found")
	item.is_read = True
	db.commit()
	return {"success": True}


@app.get("/api/bills/{bill_id}/file")
def bill_file(
	bill_id: int,
	db: Session = Depends(get_db),
	user: User = Depends(current_user),
) -> FileResponse:
	bill = db.get(Bill, bill_id)
	if bill is None or (user.role != "admin" and bill.uploader_id != user.id):
		raise HTTPException(status_code=404, detail="Bill document not found")
	path = settings.upload_dir / bill.stored_filename
	if not path.is_file():
		raise HTTPException(status_code=404, detail="Bill document is unavailable")
	return FileResponse(path, media_type=bill.content_type, filename=bill.original_filename)


@app.get("/", include_in_schema=False)
@app.get("/{frontend_path:path}", include_in_schema=False)
def frontend(frontend_path: str = "") -> FileResponse:
	_ = frontend_path
	if not (DIST_DIR / "index.html").is_file():
		raise HTTPException(status_code=503, detail="Frontend build not found. Run npm.cmd run build.")
	return FileResponse(DIST_DIR / "index.html", media_type="text/html")
