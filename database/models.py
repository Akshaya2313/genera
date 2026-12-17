from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
	pass


class User(Base):
	__tablename__ = "users"

	id: Mapped[int] = mapped_column(Integer, primary_key=True)
	name: Mapped[str] = mapped_column(String(100))
	email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
	password_hash: Mapped[str] = mapped_column(String(256))
	role: Mapped[str] = mapped_column(String(20), index=True)
	email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
	preferences: Mapped[str] = mapped_column(Text, default="[]")
	created_at: Mapped[datetime] = mapped_column(
		DateTime(timezone=True),
		default=lambda: datetime.now(timezone.utc),
	)


class Bill(Base):
	__tablename__ = "bills"

	id: Mapped[int] = mapped_column(Integer, primary_key=True)
	uploader_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
	provider: Mapped[str] = mapped_column(String(120))
	category: Mapped[str] = mapped_column(String(40), index=True)
	amount: Mapped[float] = mapped_column(Float)
	currency: Mapped[str] = mapped_column(String(3), default="USD")
	due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
	description: Mapped[str] = mapped_column(String(500), default="")
	original_filename: Mapped[str] = mapped_column(String(255))
	stored_filename: Mapped[str] = mapped_column(String(80), unique=True)
	content_type: Mapped[str] = mapped_column(String(100))
	file_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
	status: Mapped[str] = mapped_column(String(24), default="pending_review", index=True)
	ai_confidence: Mapped[float] = mapped_column(Float, default=0.0)
	ai_notes: Mapped[str] = mapped_column(String(500), default="Awaiting review")
	created_at: Mapped[datetime] = mapped_column(
		DateTime(timezone=True),
		default=lambda: datetime.now(timezone.utc),
	)


class Payment(Base):
	__tablename__ = "payments"

	id: Mapped[int] = mapped_column(Integer, primary_key=True)
	bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id"), index=True, unique=True)
	donor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
	amount: Mapped[float] = mapped_column(Float)
	status: Mapped[str] = mapped_column(String(24), default="sandbox_paid")
	transaction_ref: Mapped[str] = mapped_column(String(60), unique=True)
	created_at: Mapped[datetime] = mapped_column(
		DateTime(timezone=True),
		default=lambda: datetime.now(timezone.utc),
	)


class Notification(Base):
	__tablename__ = "notifications"

	id: Mapped[int] = mapped_column(Integer, primary_key=True)
	user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
	message: Mapped[str] = mapped_column(String(300))
	is_read: Mapped[bool] = mapped_column(Boolean, default=False)
	created_at: Mapped[datetime] = mapped_column(
		DateTime(timezone=True),
		default=lambda: datetime.now(timezone.utc),
	)


class OTPCode(Base):
	__tablename__ = "otp_codes"

	id: Mapped[int] = mapped_column(Integer, primary_key=True)
	email: Mapped[str] = mapped_column(String(254), index=True)
	purpose: Mapped[str] = mapped_column(String(30), index=True)
	code_hash: Mapped[str] = mapped_column(String(64))
	expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
	attempts: Mapped[int] = mapped_column(Integer, default=0)
	created_at: Mapped[datetime] = mapped_column(
		DateTime(timezone=True),
		default=lambda: datetime.now(timezone.utc),
	)


class RevokedSession(Base):
	__tablename__ = "revoked_sessions"

	jti: Mapped[str] = mapped_column(String(64), primary_key=True)
	expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RazorpayPayment(Base):
	__tablename__ = "razorpay_payments"

	id: Mapped[int] = mapped_column(Integer, primary_key=True)
	bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id"), index=True)
	donor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
	razorpay_order_id: Mapped[str] = mapped_column(String(80), unique=True, index=True)
	razorpay_payment_id: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
	razorpay_signature: Mapped[str | None] = mapped_column(String(255), nullable=True)
	amount_paise: Mapped[int] = mapped_column(Integer)
	currency: Mapped[str] = mapped_column(String(10), default="INR")
	status: Mapped[str] = mapped_column(String(24), default="created", index=True)
	receipt: Mapped[str] = mapped_column(String(80), unique=True)
	error_description: Mapped[str | None] = mapped_column(String(500), nullable=True)
	created_at: Mapped[datetime] = mapped_column(
		DateTime(timezone=True),
		default=lambda: datetime.now(timezone.utc),
	)
	updated_at: Mapped[datetime] = mapped_column(
		DateTime(timezone=True),
		default=lambda: datetime.now(timezone.utc),
	)
