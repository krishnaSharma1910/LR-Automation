"""
=========================================================
Learning Report Automation

Module:
    base.py

Purpose:
    Declarative base shared by every ORM model, so Alembic
    can discover the full schema from one place
    (Base.metadata) regardless of which model modules have
    been imported yet.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
