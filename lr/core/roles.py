"""
=========================================================
Learning Report Automation

Module:
    roles.py

Purpose:
    The single source of truth for which roles exist and what
    each one is granted. Three things must never disagree about
    this, and all three read it from here:

    - lr/api/auth.py's roles_for()   what a role may do
    - lr/db/user_admin.py's ROLES    what an account may be given
    - the users.role CHECK           what the database will store

    tests/test_roles.py fails if any of them drift apart.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

SUPER_ADMIN = "super_admin"
ADMIN = "admin"
SERVICE = "service"
SEND_ENGINE = "send_engine"

# A role's grants are the role names a route can check for. The
# human tiers form a ladder (super_admin holds admin's grant too).
# The machine roles are deliberately separate branches, not lower
# rungs: each holds only its own grant and no other role holds it,
# so a route admits a machine account only by naming its role.
#
# send_engine is the Campaign Send Engine's account. It is its own
# role rather than "service" so the one caller that can read
# recipient lists is never the same credential as the intake relay.
ROLE_GRANTS: dict[str, frozenset[str]] = {
    SUPER_ADMIN: frozenset({SUPER_ADMIN, ADMIN}),
    ADMIN: frozenset({ADMIN}),
    SERVICE: frozenset({SERVICE}),
    SEND_ENGINE: frozenset({SEND_ENGINE}),
}

ROLES: frozenset[str] = frozenset(ROLE_GRANTS)
