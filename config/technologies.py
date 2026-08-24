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


# PLS and Role Model are two distinct sessions that share one
# report column - only one of them is ever scheduled in a given
# month, so whichever one actually ran that cycle fills the
# same slot (this is not a one-time rename that the template
# just hasn't caught up to). When a run's own detected
# technology name isn't present as a column in the template,
# these aliases are tried as a fallback, so report generation
# works regardless of which of the two names this month's
# session used.
TECHNOLOGY_COLUMN_ALIASES = {

    "PLS": ["Role Model"],

    "Role Model": ["PLS"]

}