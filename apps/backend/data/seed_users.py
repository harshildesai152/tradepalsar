"""Seed test/demo users directly into the DB (bypasses email-OTP).

Usage:
    python data/seed_users.py

Each user gets a fresh random password, printed once on this run. (They used
to get password == email, a guessable guest login; the API now refuses that
password at sign-in.) Inserts, or resets the password if the email already
exists. Targets whatever DATABASE_URL is set in the environment (.env).
"""
from __future__ import annotations

import asyncio
import secrets
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.security import hash_password
from app.db import models
from app.db.session import dispose_engine, get_sessionmaker, init_models

# (name, email) -- each gets a random password on every run.
USERS = [
    ("Jenil", "jenil@gmail.com"),
    ("Takshat", "takshat@gmail.com"),
    ("Harshil", "harshil@gmail.com"),
    ("Test", "test@gmail.com"),
]


async def seed() -> None:
    await init_models()
    now = datetime.now(timezone.utc)

    sm = get_sessionmaker()
    async with sm() as s:
        for name, email in USERS:
            email = email.lower()
            password = secrets.token_urlsafe(12)
            pw_hash = hash_password(password)
            existing = (await s.execute(
                select(models.User).where(models.User.email == email)
            )).scalar_one_or_none()
            if existing:
                existing.name = name
                existing.password_hash = pw_hash
                existing.is_active = True
                existing.token_version = (existing.token_version or 0) + 1
                print(f"  updated  {email}  (password = {password})")
            else:
                s.add(models.User(
                    email=email, name=name, password_hash=pw_hash,
                    is_active=True, created_at=now,
                ))
                print(f"  created  {email}  (password = {password})")
        await s.commit()

    await dispose_engine()
    print(f"Seeded {len(USERS)} users.")


if __name__ == "__main__":
    asyncio.run(seed())
