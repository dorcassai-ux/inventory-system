"""
Location hierarchy and usage (avoids confusion between warehouse, receiving, and POS):

  WAREHOUSE (top-level, e.g. "Main")
    = A container/group only. Stock is NOT held at the Warehouse record itself.
    = Used to group Locations (e.g. "Main" warehouse has "Storage" and "Sales" locations).

  LOCATION (under a Warehouse)
    = The actual place where stock is held. Each has location_type and is_selling.

  Location types and use:
  - RECEIVING / STORAGE (stock receiving, GRN, direct receive):
      Types: dry_storage, cold_storage, frozen, warehouse
      → Stock is RECEIVED into these (Inventory → Receive Stock, GRN).
  - SELLING / POS (sales, checkout):
      Types: shop_floor, shelf, refrigerator (with is_selling=True)
      → Stock is DEDUCTED from these at POS checkout.
  - Break-bulk: move stock FROM storage locations TO selling locations (restock shop floor).

  So: Receiving adds stock TO storage-type locations. POS deducts FROM selling locations.
  Single vs Multi (system setting location_mode):
  - Single: one default for each; POS hides location selector; receiving uses default storage location.
  - Multi: POS shows selling location selector; receiving requires choosing a storage location.
"""
from django.db import transaction

# Location types that count as "storage" (receiving, warehouse stock)
STORAGE_LOCATION_TYPES = frozenset([
    'warehouse', 'dry_storage', 'cold_storage', 'frozen',
])

# Location types that count as "shelf" (sales, POS, shop floor)
SHELF_LOCATION_TYPES = frozenset([
    'shop_floor', 'shelf', 'refrigerator',
])


def get_location_mode():
    """
    Return 'single' or 'multi' from system setting.
    Single: one default location, hide location field in POS.
    Multi: require storage location in cart, show location selector.
    Default is 'single' when not set.
    """
    try:
        from core.models import SystemSetting
        s = SystemSetting.objects.filter(key='location_mode').first()
        if s and s.value and s.value.strip().lower() in ('multi', 'multiple'):
            return 'multi'
    except Exception:
        pass
    return 'single'


def is_single_location_mode():
    return get_location_mode() == 'single'


def get_default_storage_location():
    """
    Default location for POS/checkout (where stock is DEDUCTED when selling).
    Returns a location with is_selling=True. Use this for cart default and POS only.
    Do NOT use for stock receiving; use get_default_receiving_location() for that.
    """
    ensure_default_locations()
    selling = get_shelf_locations(selling_only=True)
    if selling:
        return selling[0]
    shelf = get_shelf_locations(selling_only=False)
    if shelf:
        return shelf[0]
    from .models import Location
    loc = Location.objects.filter(is_active=True, is_selling=True).order_by('name').first()
    if loc:
        return loc
    return Location.objects.filter(is_active=True).order_by('name').first()


def get_default_receiving_location():
    """
    Default location for stock RECEIVING (GRN, direct receive).
    Returns a storage-type location (dry_storage, cold_storage, etc.) so received stock
    goes into the right place. POS uses get_default_storage_location() (selling location).
    """
    ensure_default_locations()
    storage_list = get_storage_locations()
    if storage_list:
        return storage_list[0]
    from .models import Location
    return Location.objects.filter(is_active=True).order_by('name').first()


def get_default_warehouse():
    """
    Return the default Warehouse for this business.
    For small biz (1–2 locations) we use a single "Main" warehouse.
    Creates one if none exist.
    """
    from .models import Warehouse
    wh = Warehouse.objects.filter(is_active=True).first()
    if wh:
        return wh
    with transaction.atomic():
        wh, _ = Warehouse.objects.get_or_create(
            code="WH-MAIN",
            defaults={
                "name": "Main",
                "description": "Default warehouse for receiving and storage",
                "is_active": True,
            },
        )
    return wh


def get_storage_locations(warehouse=None):
    """
    Locations used for receiving / warehouse stock.
    Generic: if no storage-type locations exist, returns all active locations
    so a single-location business still works.
    """
    from .models import Location
    qs = Location.objects.filter(is_active=True)
    if warehouse:
        qs = qs.filter(warehouse=warehouse)
    storage = qs.filter(location_type__in=STORAGE_LOCATION_TYPES).order_by('name')
    if storage.exists():
        return list(storage)
    # Fallback: all active locations (1-location biz)
    return list(qs.order_by('name'))


def get_shelf_locations(warehouse=None, selling_only=False):
    """
    Locations used for sales / POS / shop floor.
    If selling_only=True, only locations with is_selling=True (POS deducts from these).
    If none match, returns all active shelf locations so single-location biz works.
    """
    from .models import Location
    qs = Location.objects.filter(is_active=True)
    if warehouse:
        qs = qs.filter(warehouse=warehouse)
    if selling_only:
        qs = qs.filter(is_selling=True)
    shelf = qs.filter(location_type__in=SHELF_LOCATION_TYPES).order_by('name')
    if shelf.exists():
        return list(shelf)
    if selling_only:
        return list(qs.filter(is_selling=True).order_by('name'))
    return list(qs.order_by('name'))


def ensure_default_locations():
    """
    Ensure at least one Storage and one Shelf location exist (for new/small biz).
    Call from views or startup if you want to auto-create when none exist.
    Uses empty location_code so Location.save() generates a unique code.
    """
    from .models import Location
    storage = Location.objects.filter(is_active=True, location_type__in=STORAGE_LOCATION_TYPES).first()
    shelf = Location.objects.filter(is_active=True, location_type__in=SHELF_LOCATION_TYPES).first()
    if storage and shelf:
        return storage, shelf
    wh = get_default_warehouse()
    with transaction.atomic():
        if not storage:
            storage = Location(
                warehouse=wh,
                name="Storage",
                location_type="dry_storage",
                location_code="",
                is_active=True,
                is_selling=False,
            )
            storage.save()  # model generates unique location_code
        if not shelf:
            shelf = Location(
                warehouse=wh,
                name="Sales",
                location_type="shop_floor",
                location_code="",
                is_active=True,
                is_selling=True,
            )
            shelf.save()
    return storage, shelf
