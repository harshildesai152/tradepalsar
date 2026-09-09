"""Seed test/demo users directly into the DB (bypasses email-OTP).

Usage:
    python data/seed_users.py

Each user's password is set to their own email address (test accounts).
Inserts (or updates if the email already exists). Idempotent. Targets whatever
DATABASE_URL is set in the environment (.env) -- point it at Neon for prod.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.security import hash_password
from app.db import models
from app.db.session import dispose_engine, get_sessionmaker, init_models

# (name, email) -- password is the email itself for these test accounts.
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
            pw_hash = hash_password(email)   # password == email
            existing = (await s.execute(
                select(models.User).where(models.User.email == email)
            )).scalar_one_or_none()
            if existing:
                existing.name = name
                existing.password_hash = pw_hash
                existing.is_active = True
                print(f"  updated  {email}  (password = {email})")
            else:
                s.add(models.User(
                    email=email, name=name, password_hash=pw_hash,
                    is_active=True, created_at=now,
                ))
                print(f"  created  {email}  (password = {email})")
        await s.commit()

    await dispose_engine()
    print(f"Seeded {len(USERS)} users.")


if __name__ == "__main__":
    asyncio.run(seed())
