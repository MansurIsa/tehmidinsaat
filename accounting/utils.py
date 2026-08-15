from decimal import Decimal


def get_effective_price(customer, price, discount_price):
    """
    Müştərinin status-una görə hansı qiymətin (satış / endirim) istifadə
    olunacağını qaytarır.
    """
    price = Decimal(str(price)) if price is not None else Decimal('0')

    if customer and getattr(customer, "status", None) == "E":
        if discount_price is not None and Decimal(str(discount_price)) > 0:
            return Decimal(str(discount_price))

    return price