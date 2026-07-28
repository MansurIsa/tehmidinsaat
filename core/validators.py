from decimal import Decimal
from rest_framework import serializers

def validate_quantity_for_unit(product, quantity):
    """
    product: Product instance
    quantity: str/int/float/Decimal
    Qaytarır: Decimal(quantity) — əgər uyğunsuzluq yoxdursa
    Xəta atır: unit='piece' olub, quantity kəsr olduqda
    """
    quantity = Decimal(str(quantity))
    if product.unit == "piece" and quantity != quantity.to_integral_value():
        raise serializers.ValidationError(
            f"'{product.name}' məhsulu ədədlə satılır, kəsr ədəd (məs. 1.5) daxil edilə bilməz."
        )
    return quantity

def calculate_weight_in_kg(product, quantity):
    """
    Məhsulun çəkisini kq ilə hesablayır
    - Əgər unit 'piece' və unit_weight varsa: quantity * unit_weight
    - Əgər unit 'kg' dirsə: quantity (artıq kq ilədir)
    - Əks halda: None
    """
    if product.unit == "piece" and product.unit_weight:
        return Decimal(str(quantity)) * product.unit_weight
    elif product.unit == "kg":
        return Decimal(str(quantity))
    return None

def calculate_length_in_metre(product, quantity):
    """
    Məhsulun uzunluğunu metr ilə hesablayır
    - Əgər unit 'piece' və unit_length varsa: quantity * unit_length
    - Əgər unit 'metre' dirsə: quantity (artıq metr ilədir)
    - Əks halda: None
    """
    if product.unit == "piece" and product.unit_length:
        return Decimal(str(quantity)) * product.unit_length
    elif product.unit == "metre":
        return Decimal(str(quantity))
    return None