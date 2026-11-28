import os
import sys

import django


def main() -> int:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "inventory_management.settings")
    django.setup()

    enabled = str(os.environ.get("BOOTSTRAP_ADMIN_ENABLED", "Y")).strip().lower()
    if enabled not in ("1", "true", "yes", "on", "y"):
        print("Bootstrap admin disabled.")
        return 0

    username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "admin").strip()
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "Admin@12345")
    email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "admin@localhost").strip()

    if not username or not password:
        print("ERROR: BOOTSTRAP_ADMIN_USERNAME/PASSWORD must be set.", file=sys.stderr)
        return 1

    from django.contrib.auth import get_user_model

    User = get_user_model()
    user, created = User.objects.get_or_create(username=username, defaults={"email": email})
    if email:
        user.email = email
    user.is_staff = True
    user.is_superuser = True
    user.is_active = True
    user.set_password(password)
    user.save()

    # Require first-login password change for bootstrap credentials.
    profile = getattr(user, "userprofile", None)
    if profile:
        profile.role = "admin"
        profile.force_password_change = True
        profile.save(update_fields=["role", "force_password_change"])

    print(f"Bootstrap admin {'created' if created else 'updated'}: {username}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
