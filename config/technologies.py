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


# Historical renames: a technology's underlying worksheet
# column name has changed over time (Role Model was rebranded
# as Professional Life Skills / PLS). When a technology's own
# column isn't present in the template - e.g. an older
# template still has "Role Model" instead of "PLS" - these
# aliases are tried as a fallback, so report generation works
# regardless of which era's template is loaded, without
# needing to manually rename columns between periods.
TECHNOLOGY_COLUMN_ALIASES = {

    "PLS": ["Role Model"],

    "Role Model": ["PLS"]

}