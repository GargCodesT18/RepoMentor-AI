from pricing import delivery_surcharge


def quote_total(subtotal, postal_zone):
    """Return the final amount charged at checkout."""
    return subtotal + delivery_surcharge(postal_zone)
