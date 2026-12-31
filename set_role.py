"""Change an account's role from the command line: python set_role.py USERNAME reviewer"""
import sys
from database import ROLES, initialize_database, get_connection, log_audit

if len(sys.argv) != 3 or sys.argv[2] not in ROLES:
    raise SystemExit(f"Usage: python set_role.py USERNAME {'|'.join(sorted(ROLES))}")
initialize_database()
with get_connection() as conn:
    changed = conn.execute("UPDATE users SET role=? WHERE username=?", (sys.argv[2], sys.argv[1])).rowcount
if not changed:
    raise SystemExit("No account has that username.")
log_audit("role_changed", "user", sys.argv[1], sys.argv[2])
print("Role updated.")