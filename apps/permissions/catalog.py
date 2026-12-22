"""Built-in capabilities and the default permission policy for each role."""

PLATFORM_MODULES = {
    "organization": ("view", "update"),
    "members": ("view", "invite", "manage"),
    "roles": ("view", "assign", "manage"),
    "subscription": ("view", "manage"),
    "audit": ("view",),
}

BUSINESS_MODULES = {
    "dashboard": ("view",),
    "finance": ("view", "create", "update", "delete"),
    "invoicing": ("view", "create", "update", "delete"),
    "customers": ("view", "create", "update", "delete"),
    "suppliers": ("view", "create", "update", "delete"),
    "inventory": ("view", "create", "update", "delete"),
    "analytics": ("view",),
}

IMPACT_MODULES = {
    "dashboard": ("view",),
    "projects": ("view", "create", "update", "delete"),
    "activities": ("view", "create", "update", "delete"),
    "monitoring": ("view", "create", "update", "delete"),
    "beneficiaries": ("view", "create", "update", "delete"),
    "reporting": ("view", "create"),
    "grants": ("view", "create", "update", "delete"),
    "gis": ("view", "create", "update", "delete"),
}


def permission_definitions():
    for product, modules in (
        ("platform", PLATFORM_MODULES),
        ("business", BUSINESS_MODULES),
        ("impact", IMPACT_MODULES),
    ):
        for module, actions in modules.items():
            for action in actions:
                code = f"{product}.{module}.{action}"
                yield {
                    "code": code,
                    "product": product,
                    "module": module,
                    "action": action,
                    "description": f"{action.title()} {module.replace('_', ' ')} access in {product}.",
                }


def role_permission_codes():
    definitions = tuple(permission_definitions())
    all_codes = {permission["code"] for permission in definitions}
    view_codes = {
        permission["code"]
        for permission in definitions
        if permission["action"] == "view"
        and permission["code"] not in {"impact.beneficiaries.view", "platform.audit.view"}
    }
    manager_codes = {
        permission["code"]
        for permission in definitions
        if permission["product"] in {"business", "impact"}
        and permission["action"] in {"view", "create", "update"}
        and permission["module"] != "beneficiaries"
    }
    staff_codes = {
        permission["code"]
        for permission in definitions
        if (
            (
                permission["action"] == "view"
                and permission["code"] not in {"impact.beneficiaries.view", "platform.audit.view"}
            )
            or permission["code"] in {
            "business.invoicing.create",
            "business.invoicing.update",
            "business.customers.create",
            "business.customers.update",
            "impact.projects.create",
            "impact.projects.update",
            "impact.activities.create",
            "impact.activities.update",
            "impact.monitoring.create",
            "impact.monitoring.update",
        }
        )
    }
    return {
        "owner": all_codes,
        "administrator": all_codes - {"platform.organization.delete"},
        "manager": manager_codes,
        "staff": staff_codes,
        "viewer": view_codes,
    }


DEFAULT_ROLE_DESCRIPTIONS = {
    "owner": "Full access to the organization and all enabled products.",
    "administrator": "Manages organization settings, team access, and operations.",
    "manager": "Creates and updates operational records across assigned product modules.",
    "staff": "Works with day-to-day records and views operational dashboards.",
    "viewer": "Read-only access to available organization modules.",
}
