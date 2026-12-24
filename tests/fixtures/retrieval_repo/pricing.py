def delivery_surcharge(postal_zone):
    """Calculate the additional shipping fee for each postal zone."""
    return {"remote": 12, "urban": 3}.get(postal_zone, 5)
