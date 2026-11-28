"""
Unique ID generators for inventory. No model imports to avoid circular deps.
Use these whenever creating records that require unique identifiers (e.g. movement_id).
"""
import uuid
from django.utils import timezone


def generate_movement_id():
    """Unique movement ID. Safe to call from model save(); no DB/model imports."""
    return f"MOV-{timezone.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8].upper()}"
