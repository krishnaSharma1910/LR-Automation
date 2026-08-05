"""
=========================================================
Learning Report Automation

Module:
    validator.py

Purpose:
    Performs basic validation of files before they
    are processed by the application.

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path

from config.settings import SUPPORTED_CSV
from config.settings import SUPPORTED_EXCEL


class Validator:
    """
    Performs validation checks on project files.
    """

    @staticmethod
    def file_exists(file_path: Path) -> bool:
        """
        Checks whether a file exists.
        """

        return file_path.exists()

    @staticmethod
    def validate_extension(file_path: Path,
                           allowed_extensions: list[str]) -> bool:
        """
        Validates the file extension.
        """

        return file_path.suffix.lower() in allowed_extensions

    @staticmethod
    def validate_csv(file_path: Path) -> bool:
        """
        Validates CSV files.
        """

        return (
            Validator.file_exists(file_path)
            and
            Validator.validate_extension(
                file_path,
                SUPPORTED_CSV
            )
        )

    @staticmethod
    def validate_excel(file_path: Path) -> bool:
        """
        Validates Excel files.
        """

        return (
            Validator.file_exists(file_path)
            and
            Validator.validate_extension(
                file_path,
                SUPPORTED_EXCEL
            )
        )