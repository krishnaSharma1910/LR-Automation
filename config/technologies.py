"""
=========================================================
Learning Report Automation

Module:
    technologies.py

Purpose:
    Defines supported technologies and keywords used
    for automatic technology detection.

Version:
    v1.4.0

Author:
    Krishna Sharma
=========================================================
"""

TECHNOLOGY_KEYWORDS = {

    "RPA": [
        "rpa",
        "robotic process automation"
    ],

    "Cloud Computing": [
        "cloud computing",
        "cloud"
    ],

    "PLS": [
        "professional life skill",
        "professional life skills",
        "pls"
    ],

    "AI": [
        "artificial intelligence",
        "ai"
    ],

    "BDA": [
        "bda",
        "big data analytics"
    ],

    "Block Chain": [
        "block chain",
        "blockchain"
    ],

    "Cyber Security": [
        "cyber security",
        "cybersecurity"
    ],

    "IOT": [
        "iot",
        "internet of things"
    ],

    "Speed Mentoring": [
        "speed mentoring"
    ],

    "Role Model": [
        "role model"
    ],

    "LMS": [
        "lms"
    ]

}


# PLS and Role Model used to share one report column, on the
# assumption that only one of them was ever scheduled in a given
# month - September 2026 proved that false (see
# ARCHITECTURE_CONTRACT.md's 2026-10 entry), so each now has its
# own real column on every company sheet and its own Technology
# row (lr/db/roster_sync.py). Left empty, not deleted: a genuine
# future rename (a template column renamed before every sheet is
# updated, say) is exactly what find_technology_column()'s alias
# fallback still exists for - this dict is its configuration,
# just with nothing currently needing it.
TECHNOLOGY_COLUMN_ALIASES = {}