"""Small API for writing append-only audit events from domain workflows."""
from datetime import date, datetime
from decimal import Decimal
import re
from uuid import UUID

from django.core.exceptions import ValidationError
from django.core.validators import validate_ipv46_address

from .models import AuditEvent


def record_audit_event(
    *, organization, actor, action, resource_type, resource_id="", summary,
    metadata=None, request=None,
):
    """Write a compact event without copying business record contents.

    Metadata is limited to scalar operational facts. Keep names, email addresses,
    notes, credentials, and payment references out of it.
    """
    safe_metadata = {}
    for key, value in (metadata or {}).items():
        key = str(key).strip()[:48]
        if not key or any(word in key.lower() for word in ("password", "secret", "token", "email", "phone", "address")):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            safe_metadata[key] = value[:160] if isinstance(value, str) else value
        elif isinstance(value, (Decimal, UUID, date, datetime)):
            safe_metadata[key] = value.isoformat() if hasattr(value, "isoformat") else str(value)
        elif key == "changed_fields" and isinstance(value, (list, tuple)):
            safe_metadata[key] = [
                field for field in value[:20]
                if isinstance(field, str) and re.fullmatch(r"[a-zA-Z0-9_]{1,48}", field)
            ]
        if len(safe_metadata) >= 20:
            break
    remote_address = None
    user_agent = ""
    if request is not None:
        candidate = request.META.get("REMOTE_ADDR")
        if candidate:
            try:
                validate_ipv46_address(candidate)
                remote_address = candidate
            except ValidationError:
                remote_address = None
        user_agent = request.META.get("HTTP_USER_AGENT", "")
    return AuditEvent.objects.create(
        organization=organization,
        actor=actor,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id or ""),
        summary=summary,
        metadata=safe_metadata,
        remote_address=remote_address,
        user_agent=user_agent,
    )
