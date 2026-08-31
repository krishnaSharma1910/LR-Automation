"""
=========================================================
Learning Report Automation

Module:
    participant_schema.py

Purpose:
    Defines canonical participant schema and mappings.

Version:
    v1.5.1
=========================================================
"""

# Internal column names used throughout the application

CANONICAL_COLUMNS = {
    "company": "company",
    "name": "participant_name",
    "email": "email",
    "phase": "program_phase"
}

# Maps source Excel columns to canonical columns

SOURCE_COLUMN_MAPPING = {
    "Company": "company",
    "Participants Name": "participant_name",
    "Participant Name": "participant_name",
    "Name": "participant_name",
    "Email Address": "email",
    "Email": "email",
    "Program Phase": "program_phase",
    "Phase": "program_phase"
}