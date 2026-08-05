"""
=========================================================
Learning Report Automation

Module:
    logger.py

Purpose:
    Provides standardized console logging for the
    Learning Report Automation project.

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

from datetime import datetime


class Logger:
    """
    Lightweight console logger.
    """

    @staticmethod
    def _timestamp() -> str:
        """Returns the current time."""

        return datetime.now().strftime("%H:%M:%S")

    @classmethod
    def info(cls, message: str) -> None:
        print(f"[{cls._timestamp()}] INFO     {message}")

    @classmethod
    def success(cls, message: str) -> None:
        print(f"[{cls._timestamp()}] SUCCESS  {message}")

    @classmethod
    def warning(cls, message: str) -> None:
        print(f"[{cls._timestamp()}] WARNING  {message}")

    @classmethod
    def error(cls, message: str) -> None:
        print(f"[{cls._timestamp()}] ERROR    {message}")