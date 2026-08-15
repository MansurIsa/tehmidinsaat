from decimal import Decimal
from django.db import models
from core.models import Product, CustomUser

class PurchaseList(models.Model):
    currency = models.CharField(max_length=1, blank=True, null=True)
    class Meta:
        ordering = ("-id",)
        verbose_name = "Alış siyahısı"
        verbose_name_plural = "Alış siyahıları"

    def __str__(self):
        return str(self.id)

class Purchase(models.Model):
    STATUS = (
        ('G', 'Gözləyir'),
        ('A', 'Anbarda')
    )
    
    supplier = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="supplier_purchases")
    product = models.ForeignKey(Product, verbose_name="Məhsul", on_delete=models.CASCADE, related_name="purchases")
    purchaselist = models.ForeignKey(PurchaseList, on_delete=models.CASCADE, related_name="purchaselist_purchases", blank=True, null=True)
    amount = models.DecimalField("Miqdar", max_digits=10, decimal_places=2, default=Decimal("0.00"))
    price = models.DecimalField("Alış qiyməti", max_digits=13, decimal_places=3, default=Decimal("0.00"))
    date = models.DateField("Alış tarixi", blank=True, null=True)
    status = models.CharField("Status", choices=STATUS, max_length=1, default='G')

    # Hər alışın öz "anlıq" (snapshot) qiymətləri
    cost_price = models.DecimalField(
        "Maya dəyəri", max_digits=13, decimal_places=3, default=Decimal("0.00")
    )
    sale_price = models.DecimalField(
        "Satış qiyməti", max_digits=13, decimal_places=3, default=Decimal("0.00")
    )
    discount_price = models.DecimalField(
        "Endirimli qiymət", max_digits=13, decimal_places=3, blank=True, null=True
    )

    unit = models.CharField(
        "Ölçü vahidi", max_length=10, choices=Product.UNITS, default="piece"
    )
    unit_price = models.DecimalField(
        "Vahid qiyməti",
        max_digits=13,
        decimal_places=3,
        blank=True,
        null=True,
        help_text="1 kq və ya 1 metrin qiyməti (əgər varsa)"
    )

    class Meta:
        ordering = ("-id",)
        verbose_name = "Məhsul alışı"
        verbose_name_plural = "Məhsul alışı"

    def __str__(self):
        return self.product.name

    @property
    def total_weight_kg(self):
        """Alınan məhsulun ümumi çəkisi (kq)"""
        if self.product.unit == "piece" and self.product.unit_weight:
            return self.amount * self.product.unit_weight
        elif self.product.unit == "kg":
            return self.amount
        return None

    @property
    def total_length_metre(self):
        """Alınan məhsulun ümumi uzunluğu (metr)"""
        if self.product.unit == "piece" and self.product.unit_length:
            return self.amount * self.product.unit_length
        elif self.product.unit == "metre":
            return self.amount
        return None
class Stock(models.Model):
    product = models.OneToOneField(Product, verbose_name="Məhsul", on_delete=models.CASCADE, related_name="stock")
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    batches = models.JSONField(default=list, blank=True)
    # batches format: [{"amount": 20, "purchase_price": 1.3, "date": "2026-01-01", "purchase_id": 5}, ...]

    class Meta:
        ordering = ("-id",)
        verbose_name = "Stok"
        verbose_name_plural = "Anbar"

    def __str__(self):
        return self.product.name

    def add_batch(self, amount, purchase_price, date, purchase_id=None):
        """Yeni partiya əlavə et"""
        if not isinstance(self.batches, list):
            self.batches = []

        amount_float = float(amount) if isinstance(amount, Decimal) else float(amount)
        price_float = float(purchase_price) if isinstance(purchase_price, Decimal) else float(purchase_price)

        self.batches.append({
            "amount": amount_float,
            "purchase_price": price_float,
            "date": date.isoformat() if date and hasattr(date, 'isoformat') else str(date),
            "purchase_id": purchase_id,
        })
        self.amount = Decimal(str(sum(b["amount"] for b in self.batches)))
        self.save()

    def remove_batch_by_purchase_id(self, purchase_id):
        """
        Alış redaktə/silinərkən ona aid partiyanı tapıb sil.
        Qaytarır: silinən partiyaların siyahısı (əgər tapılmasa boş siyahı)
        """
        if not self.batches:
            self.batches = []
            return []

        remaining = [b for b in self.batches if b.get("purchase_id") != purchase_id]
        removed = [b for b in self.batches if b.get("purchase_id") == purchase_id]

        self.batches = remaining
        self.amount = Decimal(str(sum(b["amount"] for b in self.batches)))
        self.save()
        return removed

    def remove_from_batches(self, amount):
        """FIFO ilə anbardan çıxarış"""
        if not self.batches:
            self.batches = []
            return []

        amount_float = float(amount) if isinstance(amount, Decimal) else float(amount)
        remaining = amount_float
        removed_batches = []
        new_batches = []

        for batch in self.batches:
            if remaining <= 0:
                new_batches.append(batch)
                continue

            batch_amount = float(batch["amount"])
            if batch_amount <= remaining:
                remaining -= batch_amount
                removed_batches.append({
                    "amount": batch_amount,
                    "purchase_price": batch["purchase_price"],
                    "date": batch.get("date"),
                    "purchase_id": batch.get("purchase_id"),
                })
            else:
                # Partiyanı bölürük
                removed_batches.append({
                    "amount": remaining,
                    "purchase_price": batch["purchase_price"],
                    "date": batch.get("date"),
                    "purchase_id": batch.get("purchase_id"),
                })
                batch["amount"] = batch_amount - remaining
                remaining = 0
                new_batches.append(batch)

        self.batches = new_batches
        self.amount = Decimal(str(sum(b["amount"] for b in self.batches)))
        self.save()

        return removed_batches

    def get_fifo_price(self, amount):
        """FIFO ilə verilən miqdarın orta qiymətini hesabla"""
        if not self.batches:
            return 0

        amount_float = float(amount) if isinstance(amount, Decimal) else float(amount)
        remaining = amount_float
        total_cost = 0
        total_amount = 0

        for batch in self.batches:
            if remaining <= 0:
                break
            batch_amount = float(batch["amount"])
            taken = min(batch_amount, remaining)
            total_cost += taken * float(batch["purchase_price"])
            total_amount += taken
            remaining -= taken

        if total_amount > 0:
            return total_cost / total_amount
        return 0

    def get_total_cost(self):
        """Anbardakı bütün məhsulların ümumi maya dəyəri (vahidə görə düzgün)"""
        if not self.batches:
            return 0

        product = self.product
        if product.unit == 'piece':
            if product.unit_weight:
                multiplier = float(product.unit_weight)
            elif product.unit_length:
                multiplier = float(product.unit_length)
            else:
                multiplier = 1
        else:
            multiplier = 1

        total = 0
        for batch in self.batches:
            total += float(batch["amount"]) * float(batch["purchase_price"]) * multiplier
        return total
class SaleList(models.Model):
    class Meta:
        ordering = ("-id",)
        verbose_name = "Satış siyahısı"
        verbose_name_plural = "Satış siyahıları"

    def __str__(self):
        return str(self.id)
    
    @property
    def total_amount(self):
        sales = self.salelist_sales.all()
        return sum([sale.amount * sale.price for sale in sales])

class Sale(models.Model):
    STATUS = (
        ('G', 'Gözləyir'),
        ('S', 'Satılıb')
    )
    seller = models.ForeignKey(CustomUser, verbose_name="Satıcı", on_delete=models.CASCADE, related_name="seller_sales", blank=True, null=True)
    customer = models.ForeignKey(CustomUser, verbose_name="Müştəri", on_delete=models.CASCADE, related_name="customer_sales")
    salelist = models.ForeignKey(SaleList, verbose_name="Siyahı", on_delete=models.CASCADE, related_name="salelist_sales", blank=True, null=True)
    product = models.ForeignKey(Product, verbose_name="Məhsul", on_delete=models.CASCADE, related_name="product_sales")
    amount = models.DecimalField("Miqdar", max_digits=13, decimal_places=3, default=Decimal("0.00"))
    datetime = models.DateTimeField("Tarix və vaxt", blank=True, null=True)
    price = models.DecimalField("Satış qiyməti", max_digits=13, decimal_places=3, blank=True, null=True)
    discount_price = models.DecimalField(
        "Endirimli qiymət", max_digits=13, decimal_places=3, blank=True, null=True
    )
    status = models.CharField("Status", choices=STATUS, max_length=1, default='G')

    # YENİ: satış anında FIFO ilə hesablanmış çəkili orta maya dəyəri
    cost_price = models.DecimalField(
        "Maya dəyəri (FIFO)", max_digits=13, decimal_places=3,
        default=Decimal("0.00"),
        help_text="Satış anında FIFO ilə hesablanmış çəkili orta maya dəyəri"
    )

    consumed_batches = models.JSONField(
        "İstifadə olunan partiyalar (FIFO)", default=list, blank=True,
        help_text='Format: [{"purchase_id":.., "amount":.., "purchase_price":.., "date":..}, ...]'
    )

    unit = models.CharField("Ölçü vahidi", max_length=10, choices=Product.UNITS, default="piece")
    unit_price = models.DecimalField(
        "Vahid qiyməti",
        max_digits=13,
        decimal_places=3,
        blank=True,
        null=True,
        help_text="1 kq və ya 1 metrin qiyməti (əgər varsa)"
    )

    class Meta:
        ordering = ("-id",)
        verbose_name = "Məhsul satışı"
        verbose_name_plural = "Məhsul satışı"

    def __str__(self):
        return self.product.name + " | " + self.customer.username

    @property
    def total_weight_kg(self):
        """Satılan məhsulun ümumi çəkisi (kq)"""
        if self.product.unit == "piece" and self.product.unit_weight:
            return self.amount * self.product.unit_weight
        elif self.product.unit == "kg":
            return self.amount
        return None

    @property
    def total_length_metre(self):
        """Satılan məhsulun ümumi uzunluğu (metr)"""
        if self.product.unit == "piece" and self.product.unit_length:
            return self.amount * self.product.unit_length
        elif self.product.unit == "metre":
            return self.amount
        return None    
class Payment(models.Model):
    customer = models.ForeignKey(CustomUser, verbose_name="Müştəri", on_delete=models.CASCADE, related_name="payments")
    datetime = models.DateTimeField("Tarix və vaxt")
    amount = models.DecimalField("Ödənilən məbləğ", max_digits=10, decimal_places=2, default=Decimal("0.00"))

    class Meta:
        ordering = ("-id",)
        verbose_name = "Ödəniş"
        verbose_name_plural = "Ödənişlər"

    def __str__(self):
        return self.customer.username
    
class ProductAction(models.Model):
    product = models.ForeignKey(Product, verbose_name="Məhsul", on_delete=models.CASCADE, related_name="product_actions")
    customer = models.ForeignKey(CustomUser, verbose_name="Müştəri", on_delete=models.CASCADE, related_name="customer_product_actions", blank=True, null=True)
    date = models.DateField("Tarix")
    incoming_product_number = models.DecimalField("Gələn məhsul sayı", max_digits=10, decimal_places=2, blank=True, null=True)
    sold_product_number = models.DecimalField("Satılan məhsul sayı", max_digits=10, decimal_places=2, blank=True, null=True)
    remaining_product_number = models.DecimalField("Qalan məhsul sayı", max_digits=10, decimal_places=2, blank=True, null=True)
    return_product_number = models.DecimalField("Qaytarılan məhsul sayı", max_digits=10, decimal_places=2, blank=True, null=True)

    action = models.CharField("Hərəkət", max_length=250, default="-")

    class Meta:
        ordering = ("-id",)
        verbose_name = "Məhsul hərəkəti"
        verbose_name_plural = "Məhsul hərəkəti"

    def __str__(self):
        return self.product.name
    
class CustomerActionList(models.Model):
    class Meta:
        ordering = ("-id",)
        verbose_name = "Müştəri hərəkət siyahısı"
        verbose_name_plural = "Müştəri hərəkət siyahıları"

    def __str__(self):
        customer = self.c_customer_actions.first().customer.username if self.c_customer_actions.exists() else " "
        return str(self.id) + customer
    
class CustomerAction(models.Model):
    customeractionlist = models.ForeignKey(CustomerActionList, verbose_name="Siyahı", on_delete=models.CASCADE, related_name="c_customer_actions", blank=True, null=True)
    customer = models.ForeignKey(CustomUser, verbose_name="Müştəri", on_delete=models.CASCADE, related_name="customer_actions")
    product = models.ForeignKey(Product, verbose_name="Məhsul", on_delete=models.CASCADE, related_name="product_customer_actions", blank=True, null=True)
    date = models.DateField("Tarix")
    product_price = models.DecimalField("Məhsul qiyməti", max_digits=10, decimal_places=2, blank=True, null=True)
    payment_amount = models.DecimalField("Ödənilən məbləğ", max_digits=10, decimal_places=2, blank=True, null=True)
    total_amount = models.DecimalField("Ümumi gəlir", max_digits=10, decimal_places=2, blank=True, null=True)
    remaining_amount = models.DecimalField("Qalan məbləğ", max_digits=10, decimal_places=2, blank=True, null=True)
    return_amount = models.DecimalField("Qaytarılan məbləğ", max_digits=10, decimal_places=2, blank=True, null=True)

    action = models.CharField("Hərəkət", max_length=250, default="-")

    class Meta:
        ordering = ("-id",)
        verbose_name = "Müştəri hərəkəti"
        verbose_name_plural = "Müştəri hərəkəti"

    def __str__(self):
        return self.customer.username
    
class ReturnBack(models.Model):
    STATUS = (
        ('Y', 'Yararsız'),
        ('I', 'Işlək')
    )
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="returnbacks")
    date = models.DateField()
    reason = models.TextField(blank=True, null=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(choices=STATUS, max_length=1, default="I")

    class Meta:
        verbose_name = "Geri qaytarma"
        verbose_name_plural = "Geri qaytarılan məhsullar"

    def __str__(self):
        return self.sale.product.name
    
class Expense(models.Model):
    name = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    date = models.DateField()

    class Meta:
        verbose_name = "Xərc"
        verbose_name_plural = "Xərclər"

    def __str__(self):
        return self.name
    
class SupplierPayment(models.Model):
    CURRENCIES = (
        ('M', 'Manat'),
        ('D', 'Dollar'),
        ('R', 'Rubl')
    )
    supplier = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="supplier_payments")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=1, choices=CURRENCIES, default="M")
    datetime = models.DateTimeField()

    class Meta:
        verbose_name = "Tədarükçü ödənişi"
        verbose_name_plural = "Tədarükçü ödənişləri"

    def __str__(self):
        return self.supplier.username