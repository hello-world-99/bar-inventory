"""Single source of truth for the role/permission matrix (docs/architecture.md section 6)."""

import enum

from app.models.user import Role


class Perm(str, enum.Enum):
    view = "view"  # dashboard, stock, catalog, journal
    manage_catalog = "manage_catalog"  # products, categories
    manage_sites = "manage_sites"  # sites and their places (locations): admin only (owner, reply 147)
    post_receipt = "post_receipt"
    post_write_off = "post_write_off"  # POS sales write-off (daily report)
    manual_write_off = "manual_write_off"  # Write-offs page: spoilage, breakage, staff meal... (owner: admin and manager)
    post_transfer = "post_transfer"
    backdate = "backdate"  # post a document dated before the last completed inventory
    reverse_document = "reverse_document"
    inventory_count = "inventory_count"  # start an inventory, enter counted quantities (blind)
    inventory_review = "inventory_review"  # see expected/discrepancies, complete, cancel
    manage_users = "manage_users"
    manage_settings = "manage_settings"
    shopping_fill = "shopping_fill"  # daily shopping checklist: mark, tick "bought", history (owner: every role)
    manage_shopping = "manage_shopping"  # its stores and items: admin and manager (reply 355)
    hours_own = "hours_own"  # "My hours": enter one's own shifts, today only (owner, replies 501, 507): staff, manager
    hours_team = "hours_team"  # "Team": everyone's hours by day and week, and their shifts on any day: admin, manager


ROLE_PERMISSIONS: dict[Role, frozenset[Perm]] = {
    Role.admin: frozenset(Perm) - {Perm.hours_own},  # the admin keeps no hours and is not in the table (owner, 507)
    # owner, reply 110: "almost an admin" - not users, not settings
    Role.manager: frozenset(Perm) - {Perm.manage_users, Perm.manage_settings, Perm.manage_sites},
    Role.staff: frozenset(
        {
            Perm.view,
            Perm.post_receipt,
            Perm.post_write_off,
            Perm.post_transfer,
            Perm.inventory_count,
            Perm.inventory_review,  # owner, reply 112: staff see discrepancies, complete and cancel counts
            Perm.reverse_document,  # owner, reply 112: reversals and corrections of written-off POS days
            Perm.shopping_fill,  # owner, reply 355: "all roles fill it in"
            Perm.hours_own,  # owner, reply 501: staff enter their working time
        }
    ),
}


def has_perm(role: Role, perm: Perm) -> bool:
    return perm in ROLE_PERMISSIONS.get(role, frozenset())
