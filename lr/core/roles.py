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

# A role's grants are the role names a route can check for. The
# human tiers form a ladder (super_admin holds admin's grant too).
# service is deliberately a separate branch, not a lower rung: it
# holds only its own grant and no human role holds it, so a route
# admits a service account only by naming "service" explicitly.
ROLE_GRANTS: dict[str, frozenset[str]] = {
    SUPER_ADMIN: frozenset({SUPER_ADMIN, ADMIN}),
    ADMIN: frozenset({ADMIN}),
    SERVICE: frozenset({SERVICE}),
}

ROLES: frozenset[str] = frozenset(ROLE_GRANTS)
