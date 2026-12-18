"""Strict Role-Based Access Control (RBAC) for Admin, Nurse, Pharmacy, and Transport Desks."""

from __future__ import annotations

from typing import Any

DESK_DEFINITIONS = [
    {
        "role": "admin",
        "title": "Admin Desk",
        "subtitle": "Full Hospital Access: Patients, Medicines, Staff, Ambulances & PLAS",
        "default_username": "admin.ops",
        "badge": "Full Access",
    },
    {
        "role": "nurse",
        "title": "Nurse Desk",
        "subtitle": "Patient Details & Clinical Care Follow-Ups Only",
        "default_username": "nurse.ward",
        "badge": "Patients Only",
    },
    {
        "role": "pharmacy",
        "title": "Pharmacy Desk",
        "subtitle": "Medicine Inventory, Stock Movements & Barcode Dispense Only",
        "default_username": "pharmacy.disp",
        "badge": "Medicines Only",
    },
    {
        "role": "transport",
        "title": "Transport Desk",
        "subtitle": "Ambulance Fleet & Medicine Transport Dispatches Only",
        "default_username": "transport.fleet",
        "badge": "Ambulance & Transport",
    },
]

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {
        "overview:view",
        "business:view",
        "business:edit",
        "users:view",
        "users:manage",
        "plas:admin",
        "data:reset",
        "inventory:view",
        "inventory:create",
        "inventory:update",
        "inventory:delete",
        "inventory:transact",
        "customers:view",
        "customers:create",
        "customers:update",
        "customers:delete",
        "customers:interact",
        "customers:sensitive",
        "employees:view",
        "employees:create",
        "employees:checkin",
        "employees:correct_attendance",
        "employees:audit_view",
        "orders:view",
        "orders:create",
        "orders:update",
        "orders:sensitive",
        "ambulances:view",
        "ambulances:create",
        "ambulances:update",
        "alerts:manage",
        "activity:view",
        "analytics:view",
        "reports:view",
        "reports:export",
        "reports:export_sensitive",
        "simulate:event",
    },
    # Nurse: strictly patient details & follow-ups only
    "nurse": {
        "customers:view",
        "customers:create",
        "customers:update",
        "customers:interact",
        "customers:sensitive",
        "alerts:manage",
    },
    # Pharmacy: strictly medicine details & dispensary stock only
    "pharmacy": {
        "inventory:view",
        "inventory:create",
        "inventory:update",
        "inventory:transact",
        "alerts:manage",
    },
    # Transport: strictly ambulance details & medicine transport dispatches only
    "transport": {
        "ambulances:view",
        "ambulances:create",
        "ambulances:update",
        "orders:view",
        "orders:create",
        "orders:update",
        "orders:sensitive",
        "alerts:manage",
    },
}


class PermissionDeniedError(Exception):
    """Raised when the active desk role lacks the required permission."""

    def __init__(self, permission: str, role: str) -> None:
        self.permission = permission
        self.role = role
        super().__init__(
            f"Access denied: {role.title()} Desk does not have permission '{permission}'."
        )


def has_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, set())


def require_permission(user: dict[str, Any], permission: str) -> None:
    role = str(user.get("role", ""))
    if not has_permission(role, permission):
        raise PermissionDeniedError(permission, role)


def allowed_alert_record_types(role: str) -> set[str]:
    if role == "admin":
        return {"product", "customer", "employee", "order", "ambulance"}
    if role == "nurse":
        return {"customer"}
    if role == "pharmacy":
        return {"product"}
    if role == "transport":
        return {"order", "ambulance"}
    return set()


def mask_email(value: str) -> str:
    if not value or "@" not in value:
        return "[Restricted]"
    local, domain = value.split("@", 1)
    prefix = local[:2] if len(local) >= 2 else "*"
    return f"{prefix}***@{domain} (Clinical/Admin)"


def mask_phone(value: str) -> str:
    if not value:
        return "[Restricted]"
    tail = value[-4:] if len(value) >= 4 else "****"
    return f"***-***-{tail} (Clinical/Admin)"


def redact_customers(customers: list[dict[str, Any]], role: str) -> list[dict[str, Any]]:
    if has_permission(role, "customers:sensitive"):
        return customers
    redacted = []
    for c in customers:
        item = dict(c)
        item["email"] = mask_email(str(item.get("email", "")))
        item["phone"] = mask_phone(str(item.get("phone", "")))
        item["estimated_value"] = None
        item["sensitive_masked"] = True
        redacted.append(item)
    return redacted


def redact_orders(orders: list[dict[str, Any]], role: str) -> list[dict[str, Any]]:
    if has_permission(role, "orders:sensitive"):
        return orders
    redacted = []
    for o in orders:
        item = dict(o)
        item["order_value"] = None
        item["sensitive_masked"] = True
        redacted.append(item)
    return redacted
