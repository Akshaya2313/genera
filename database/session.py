from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.config import settings
from database.models import Base


connect_args = (
	{"check_same_thread": False}
	if settings.database_url.startswith("sqlite")
	else {}
)
engine = create_engine(
	settings.database_url,
	connect_args=connect_args,
	pool_pre_ping=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

Base.metadata.create_all(engine)

if settings.database_url.startswith("sqlite"):
	with engine.begin() as connection:
		columns = {
			row[1]
			for row in connection.exec_driver_sql("PRAGMA table_info(users)").fetchall()
		}
		if "email_verified" not in columns:
			connection.exec_driver_sql(
				"ALTER TABLE users ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT 0"
			)
