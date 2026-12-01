from decimal import Decimal

from rest_framework import serializers
from accounting.models import PurchaseList, Purchase, Stock, SaleList, Sale, Payment, ProductAction, CustomerAction, ReturnBack, Expense, SupplierPayment, CustomerActionList
from accounting.utils import get_effective_price
from core.api.serializers import ProductSerializer, CustomUserSerializer
from core.models import Product

from django.db.models import Max

class PurchaseListSerializer(serializers.ModelSerializer):
    supplier = serializers.SerializerMethodField()
    amount = serializers.SerializerMethodField()
    purchase_price = serializers.SerializerMethodField()
    cost_price = serializers.SerializerMethodField()
    price = serializers.SerializerMethodField()
    discount_price = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    date = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseList
        fields = "__all__"

    def _get_unit_multiplier(self, product, amount):
        """
        Məhsulun vahidinə görə çarpanı hesablayır
        """
        if product.unit == 'piece':
            if product.unit_weight:
                return amount * product.unit_weight
            elif product.unit_length:
                return amount * product.unit_length
        return amount

    def _get_total_value(self, obj, attr_name):
        """
        YENİ: hər alışın (Purchase) ÖZ snapshot sahəsindən (cost_price/sale_price/discount_price/price)
        hesablayır, Product-un canlı qiymətindən DEYİL.
        attr_name: 'price' (alış), 'cost_price' (maya), 'sale_price' (satış), 'discount_price' (endirim)
        """
        purchases = obj.purchaselist_purchases.all()
        total = 0

        for purchase in purchases:
            product = purchase.product
            if product:
                # DƏYİŞDİ: product-dan deyil, purchase-un öz sahəsindən oxuyuruq
                value = getattr(purchase, attr_name, 0) or 0
                amount = purchase.amount or 0

                multiplier = self._get_unit_multiplier(product, amount)

                total += value * multiplier

        return total

    def get_supplier(self, obj):
        if obj.purchaselist_purchases.exists():
            supplier = obj.purchaselist_purchases.first().supplier
            return supplier.username
        return None

    def get_amount(self, obj):
        return sum([purchase.amount for purchase in obj.purchaselist_purchases.all()])

    def get_purchase_price(self, obj):
        """Alış qiyməti - amount * vahid çarpanı ilə"""
        return self._get_total_value(obj, "price")

    def get_cost_price(self, obj):
        """Maya dəyəri - hər alışın öz maya dəyərindən"""
        return self._get_total_value(obj, "cost_price")

    def get_price(self, obj):
        """Satış qiyməti - hər alışın öz satış qiymətindən"""
        return self._get_total_value(obj, "sale_price")

    def get_discount_price(self, obj):
        """Endirimli qiymət - hər alışın öz endirimli qiymətindən"""
        return self._get_total_value(obj, "discount_price")

    def get_status(self, obj):
        if obj.purchaselist_purchases.exists():
            return obj.purchaselist_purchases.first().status
        return None

    def get_date(self, obj):
        if obj.purchaselist_purchases.exists():
            return obj.purchaselist_purchases.first().date
        return None

    def get_currency(self, obj):
        return obj.currency

class PurchaseCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Purchase
        fields = (
            "supplier", "product", "price", "amount", "status", "date",
            "cost_price", "sale_price", "discount_price",
            "unit", "unit_price",
        )
class PurchaseSerializer(serializers.ModelSerializer):
    product = ProductSerializer()
    class Meta:
        model = Purchase
        fields = "__all__"

class PurchaseListRetrieveSerializer(serializers.ModelSerializer):
    purchaselist_purchases = PurchaseSerializer(many=True)
    class Meta:
        model = PurchaseList
        fields = "__all__"
    def to_representation(self, instance):
        data = super().to_representation(instance)
        
        # Hər bir purchase üçün əlavə məlumatlar
        purchases_data = []
        for purchase in instance.purchaselist_purchases.all():
            product = purchase.product
            amount = purchase.amount or 0
            
            # Çarpanı hesabla
            if product.unit == 'piece' and product.unit_weight:
                multiplier = amount * product.unit_weight
                unit_label = f"{product.unit_weight} kq/ədəd"
            elif product.unit == 'piece' and product.unit_length:
                multiplier = amount * product.unit_length
                unit_label = f"{product.unit_length} m/ədəd"
            else:
                multiplier = amount
                unit_label = product.unit if product.unit else 'ədəd'
            
            purchases_data.append({
                'id': purchase.id,
                'product': {
                    'id': product.id,
                    'name': product.name,
                    'unit': product.unit,
                    'unit_weight': product.unit_weight,
                    'unit_length': product.unit_length,
                },
                'amount': amount,
                'multiplier': multiplier,  # Ümumi miqdar (kq, m, və ya ədəd)
                'unit_label': unit_label,
                'price_per_unit': purchase.price,  # 1 vahidin qiyməti
                'total_price': purchase.price * multiplier,  # Ümumi qiymət
                'date': purchase.date,
                'status': purchase.status,
            })
        
        data['purchases_detail'] = purchases_data
        return data

class PurchaseListUpdateSerializer(serializers.Serializer):
    supplier_id = serializers.IntegerField(required=False)
    currency = serializers.CharField(allow_blank=True)
    status = serializers.CharField(allow_blank=True)
    date = serializers.DateField(allow_null=True)

class PurchaseListDestroySerializer(serializers.ModelSerializer):
    class Meta:
        model = PurchaseList
        fields = "__all__"

class AddToStockSerializer(serializers.Serializer):
    item_ids = serializers.ListField(
        child = serializers.IntegerField(), allow_empty=False
    )

class StockSerializer(serializers.ModelSerializer):
    product = ProductSerializer()
    total_cost_value = serializers.SerializerMethodField()
    weighted_avg_cost_price = serializers.SerializerMethodField()
    total_measure = serializers.SerializerMethodField()

    class Meta:
        model = Stock
        fields = "__all__"

    def _get_multiplier(self, product):
        """
        Məhsulun vahidinə görə çarpanı qaytarır
        """
        if not product:
            return Decimal('1')

        if product.unit == 'piece':
            if product.unit_weight:
                return Decimal(str(product.unit_weight))
            if product.unit_length:
                return Decimal(str(product.unit_length))
            return Decimal('1')
        return Decimal('1')

    def get_total_cost_value(self, obj):
        """
        DÜZƏLİŞ: product.cost_price (son alışın snapshot dəyəri) ilə
        deyil, HƏR PARTİYANIN öz qiymətindən hesablanan ümumi maya dəyəri.
        """
        if not obj.batches:
            return 0.0

        multiplier = self._get_multiplier(obj.product)
        total = Decimal('0')
        for batch in obj.batches:
            b_amount = Decimal(str(batch["amount"]))
            b_price = Decimal(str(batch["purchase_price"]))
            total += b_amount * b_price * multiplier

        return float(total.quantize(Decimal("0.01")))

    def get_weighted_avg_cost_price(self, obj):
        """
        İnformativ məqsədlə: partiyaların miqdara görə çəkili orta qiyməti
        (yalnız göstərmək üçün — hesablamalarda batches istifadə olunmalıdır)
        """
        if not obj.batches:
            return float(obj.product.cost_price) if obj.product.cost_price else 0.0

        total_amount = Decimal('0')
        total_value = Decimal('0')
        for batch in obj.batches:
            b_amount = Decimal(str(batch["amount"]))
            b_price = Decimal(str(batch["purchase_price"]))
            total_amount += b_amount
            total_value += b_amount * b_price

        if total_amount > 0:
            return float((total_value / total_amount).quantize(Decimal("0.01")))
        return 0.0

    def get_total_measure(self, obj):
        """Anbardakı ümumi çəki/uzunluq (kq və ya m)"""
        multiplier = self._get_multiplier(obj.product)
        amount = Decimal(str(obj.amount)) if obj.amount else Decimal('0')
        return float((amount * multiplier).quantize(Decimal("0.01"))) 

class StockUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Stock
        fields = "__all__" 

class SaleListSerializer(serializers.ModelSerializer):
    customer_id = serializers.SerializerMethodField()
    customer = serializers.SerializerMethodField()
    seller = serializers.SerializerMethodField()
    total_amount = serializers.SerializerMethodField()
    sale_datetime = serializers.SerializerMethodField()
    sale_status = serializers.SerializerMethodField()
    
    # Yeni sahələr
    total_measure = serializers.SerializerMethodField()
    measure_unit = serializers.SerializerMethodField()

    class Meta:
        model = SaleList
        fields = ["id", "customer_id", "customer", "seller", "total_amount", "total_measure", "measure_unit", "sale_datetime", "sale_status"]

    # ================== KÖMƏKÇİ FUNKSİYALAR ==================
    
    def _get_multiplier(self, product):
        """
        Məhsulun vahidinə görə çarpanı qaytarır
        - unit='piece' və unit_weight varsa: unit_weight
        - unit='piece' və unit_length varsa: unit_length
        - unit='piece' və heç biri yoxdursa: 1
        - unit='kg' və ya 'metre': 1
        """
        if not product:
            return 1
        
        if product.unit == 'piece':
            if product.unit_weight:
                return float(product.unit_weight)
            if product.unit_length:
                return float(product.unit_length)
            return 1
        return 1

    def _get_sale_total_value(self, sale):
        """
        Bir satışın ümumi dəyərini hesablayır: multiplier * amount * effective_price
        """
        if not sale or not sale.product:
            return 0
        
        multiplier = self._get_multiplier(sale.product)
        amount = float(sale.amount) if sale.amount else 0
        effective_price = get_effective_price(sale.customer, sale.price, sale.discount_price)
        
        return multiplier * amount * float(effective_price)

    def _get_sale_total_measure(self, sale):
        """
        Bir satışın ümumi çəkisini/uzunluğunu hesablayır
        """
        if not sale or not sale.product:
            return 0
        
        multiplier = self._get_multiplier(sale.product)
        amount = float(sale.amount) if sale.amount else 0
        
        return multiplier * amount

    def _get_measure_unit(self, product):
        """
        Ölçü vahidini qaytarır
        """
        if not product:
            return '-'
        
        if product.unit == 'kg':
            return 'kq'
        if product.unit == 'metre':
            return 'm'
        if product.unit == 'piece':
            if product.unit_weight:
                return 'kq'
            if product.unit_length:
                return 'm'
            return 'əd.'
        return '-'

    # ================== GETTER METODLARI ==================

    def get_customer_id(self, obj):
        if obj.salelist_sales.exists():
            return obj.salelist_sales.first().customer.id
        return None

    def get_customer(self, obj):
        if obj.salelist_sales.exists():
            return obj.salelist_sales.first().customer.username
        return None
    
    def get_seller(self, obj):
        if obj.salelist_sales.exists():
            return obj.salelist_sales.first().seller.username
        return None
    
    def get_total_amount(self, obj):
        """
        Ümumi məbləğ - bütün satışların cəmi (vahid * miqdar * qiymət)
        """
        total = 0
        for sale in obj.salelist_sales.filter(status="S"):
            total += self._get_sale_total_value(sale)
        return round(total, 2)
    
    def get_total_measure(self, obj):
        """
        Ümumi çəki/uzunluq - bütün satışların cəmi
        """
        total = 0
        for sale in obj.salelist_sales.filter(status="S"):
            total += self._get_sale_total_measure(sale)
        return round(total, 2)
    
    def get_measure_unit(self, obj):
        """
        Ölçü vahidini qaytarır (əgər bütün məhsullar eyni vahiddədirsə)
        """
        sales = obj.salelist_sales.filter(status="S")
        if not sales.exists():
            return '-'
        
        # Bütün məhsulların vahidlərini yığ
        units = []
        for sale in sales:
            if sale.product:
                units.append(self._get_measure_unit(sale.product))
        
        # Əgər bütün vahidlər eynidirsə, həmin vahidi qaytar
        if units and all(u == units[0] for u in units):
            return units[0]
        
        # Fərqli vahidlər varsa, 'ümumi' qaytar
        return 'ümumi'
    
    def get_sale_datetime(self, obj):
        if obj.salelist_sales.exists():
            return obj.salelist_sales.first().datetime
        return None
    
    def get_sale_status(self, obj):
        if obj.salelist_sales.exists():
            return obj.salelist_sales.first().status
        return None
    
# class ShortSaleSerializer(serializers.ModelSerializer):
#     sale = serializers.SerializerMethodField()
#     class Meta:
#         model = Sale
#         fields = ("id", "sale")

#     def get_sale(self, obj):
#         customer = obj.customer.first_name + " " + obj.customer.last_name if obj.customer.first_name and obj.customer.last_name else obj.customer.username
#         return customer + " - " + obj.product.name + " - " + obj.product.store.name

class ShortSaleSerializer(serializers.ModelSerializer):
    sale = serializers.CharField(source="sale_text")
    total_value = serializers.DecimalField(max_digits=15, decimal_places=2, read_only=True)
    total_measure = serializers.DecimalField(max_digits=15, decimal_places=2, read_only=True)
    unit_display = serializers.CharField(read_only=True)

    class Meta:
        model = Sale
        fields = ("id", "sale", "total_value", "total_measure", "unit_display")

class SaleSerializer(serializers.ModelSerializer):
    seller = CustomUserSerializer()
    customer = CustomUserSerializer()
    product = ProductSerializer()

    total_value = serializers.SerializerMethodField()
    total_measure = serializers.SerializerMethodField()
    unit_display = serializers.SerializerMethodField()
    profit = serializers.SerializerMethodField()  # YENİ

    class Meta:
        model = Sale
        fields = "__all__"

    def _get_multiplier(self, obj):
        if not obj or not obj.product:
            return 1

        if obj.product.unit == 'piece':
            if obj.product.unit_weight:
                return float(obj.product.unit_weight)
            if obj.product.unit_length:
                return float(obj.product.unit_length)
            return 1
        return 1

    def get_total_value(self, obj):
        """Ümumi dəyər: multiplier * amount * effective_price (müştəri statusuna görə)"""
        multiplier = self._get_multiplier(obj)
        amount = float(obj.amount) if obj.amount else 0
        effective_price = get_effective_price(obj.customer, obj.price, obj.discount_price)
        return round(multiplier * amount * float(effective_price), 2)

    def get_total_measure(self, obj):
        """Ümumi çəki/uzunluq"""
        if not obj or not obj.product:
            return None

        multiplier = self._get_multiplier(obj)
        amount = float(obj.amount) if obj.amount else 0

        if obj.product.unit == 'piece' and multiplier > 1:
            return round(multiplier * amount, 2)
        if obj.product.unit == 'kg' or obj.product.unit == 'metre':
            return round(amount, 2)
        return None

    def get_unit_display(self, obj):
        """Vahid göstəricisi"""
        if not obj or not obj.product:
            return '-'

        if obj.product.unit == 'kg':
            return 'kq'
        if obj.product.unit == 'metre':
            return 'm'
        if obj.product.unit == 'piece':
            if obj.product.unit_weight:
                return f"əd. ({obj.product.unit_weight} kq/əd.)"
            if obj.product.unit_length:
                return f"əd. ({obj.product.unit_length} m/əd.)"
            return 'əd.'
        return '-'

    def get_profit(self, obj):
        """
        Gəlir = satış dəyəri - maya dəyəri
        DƏYİŞDİ: maya dəyəri obj.cost_price-ın (yuvarlaqlaşdırılmış orta
        qiymət) yerinə, consumed_batches-dəki əsl partiya qiymətlərindən
        Decimal ilə dəqiq hesablanır.
        """
        if not obj or not obj.product:
            return 0

        multiplier = Decimal(str(self._get_multiplier(obj)))
        amount = Decimal(str(obj.amount)) if obj.amount else Decimal('0')
        effective_price = get_effective_price(obj.customer, obj.price, obj.discount_price)

        revenue = multiplier * amount * effective_price

        if obj.consumed_batches:
            batches_total = Decimal('0')
            for batch in obj.consumed_batches:
                b_amount = Decimal(str(batch["amount"]))
                b_price = Decimal(str(batch["purchase_price"]))
                batches_total += b_amount * b_price
            cost = multiplier * batches_total
        else:
            cost_price = Decimal(str(obj.cost_price)) if obj.cost_price else Decimal('0')
            cost = multiplier * amount * cost_price

        profit = (revenue - cost).quantize(Decimal("0.01"))
        return float(profit)

class SaleListRetrieveSerializer(serializers.ModelSerializer):
    customer = serializers.SerializerMethodField()
    old_debt = serializers.SerializerMethodField()
    new_debt = serializers.SerializerMethodField()
    paid_amount = serializers.SerializerMethodField()
    total_debt = serializers.SerializerMethodField()
    total_profit = serializers.SerializerMethodField()
    salelist_sales = SaleSerializer(many=True)

    class Meta:
        model = SaleList
        fields = "__all__"

    # ================== KÖMƏKÇİ FUNKSİYALAR ==================

    # ================== KÖMƏKÇİ FUNKSİYALAR ==================

    def _get_multiplier(self, product):
        if not product:
            return Decimal('1')

        if product.unit == 'piece':
            if product.unit_weight:
                return Decimal(str(product.unit_weight))
            if product.unit_length:
                return Decimal(str(product.unit_length))
            return Decimal('1')
        return Decimal('1')

    def _get_total_value(self, sale):
        """
        Bir satışın ümumi dəyərini hesablayır: multiplier * amount * effective_price
        """
        if not sale or not sale.product:
            return Decimal('0')

        multiplier = self._get_multiplier(sale.product)
        amount = Decimal(str(sale.amount)) if sale.amount else Decimal('0')
        effective_price = get_effective_price(sale.customer, sale.price, sale.discount_price)

        return multiplier * amount * effective_price

    def _get_product_cost_value(self, sale):
        """
        sale.cost_price (satış anında FIFO ilə hesablanmış, YUVARLAQLAŞDIRILMIŞ
        orta snapshot) üzərindən — fallback məqsədilə saxlanılır.
        """
        if not sale:
            return Decimal('0')

        multiplier = self._get_multiplier(sale.product)
        amount = Decimal(str(sale.amount)) if sale.amount else Decimal('0')
        cost_price = Decimal(str(sale.cost_price)) if sale.cost_price else Decimal('0')

        return multiplier * amount * cost_price

    def _get_exact_cost_value(self, sale):
        """
        consumed_batches-dəki HƏR BİR əsl partiyanın öz DƏQİQ (yuvarlaqlaşdırılmamış)
        qiymətindən maya dəyərini hesablayır. Köhnə/consumed_batches olmayan
        qeydlərdə _get_product_cost_value-a fallback edir.
        """
        if not sale or not sale.product:
            return Decimal('0')

        if sale.consumed_batches:
            multiplier = self._get_multiplier(sale.product)
            batches_total = Decimal('0')
            for batch in sale.consumed_batches:
                b_amount = Decimal(str(batch["amount"]))
                b_price = Decimal(str(batch["purchase_price"]))
                batches_total += b_amount * b_price
            return multiplier * batches_total

        return self._get_product_cost_value(sale)

    # ================== GETTER METODLARI ==================

    def get_customer(self, obj):
        """Müştəri ID-sini qaytarır"""
        if obj.salelist_sales.exists():
            return obj.salelist_sales.first().customer.id
        return None

    def get_customer_obj(self, obj):
        """Müştəri obyektini qaytarır"""
        if obj.salelist_sales.exists():
            return obj.salelist_sales.first().customer
        return None

    # def get_total_paid_amount(self, obj):
    #     """Müştərinin ümumi ödədiyi məbləğ"""
    #     customer = self.get_customer_obj(obj)
    #     if not customer:
    #         return Decimal('0')

    #     payments = Payment.objects.filter(customer=customer)
    #     total = Decimal('0')
    #     for payment in payments:
    #         total += Decimal(str(payment.amount)) if payment.amount else Decimal('0')
    #     return total

    # def get_total_supplier_paid_amount(self, obj):
    #     """Tədarükçüyə ödənilən ümumi məbləğ"""
    #     customer = self.get_customer_obj(obj)
    #     if not customer:
    #         return Decimal('0')

    #     payments = SupplierPayment.objects.filter(supplier=customer, currency="M")
    #     total = Decimal('0')
    #     for payment in payments:
    #         total += Decimal(str(payment.amount)) if payment.amount else Decimal('0')
    #     return total

    # def get_total_sales_amount(self, customer, before_id=None):
    #     """
    #     Müştərinin ümumi satış məbləği (status='S')
    #     before_id varsa, həmin ID-dən əvvəlkilər
    #     """
    #     sales = Sale.objects.filter(customer=customer, status="S")
    #     if before_id:
    #         sales = sales.filter(id__lt=before_id)

    #     total = Decimal('0')
    #     for sale in sales:
    #         total += self._get_total_value(sale)
    #     return total

    # def get_total_purchase_amount(self, customer):
    #     """Müştərinin ümumi alış məbləği (status='A', currency='M')"""
    #     purchases = Purchase.objects.filter(
    #         supplier=customer,
    #         status="A",
    #         purchaselist__currency="M"
    #     )

    #     total = Decimal('0')
    #     for purchase in purchases:
    #         if purchase.product:
    #             multiplier = self._get_multiplier(purchase.product)
    #             amount = Decimal(str(purchase.amount)) if purchase.amount else Decimal('0')
    #             price = Decimal(str(purchase.price)) if purchase.price else Decimal('0')
    #             total += multiplier * amount * price
    #     return total

    # # ================== SERIALIZER METODLARI ==================

    # def get_old_debt(self, obj):
    #     """
    #     Köhnə borc - cari satışdan əvvəlki borc
    #     """
    #     customer = self.get_customer_obj(obj)
    #     if not customer:
    #         return 0

    #     old_sales_amount = self.get_total_sales_amount(customer, obj.id)
    #     total_purchase_amount = self.get_total_purchase_amount(customer)
    #     total_paid = self.get_total_paid_amount(obj)
    #     total_supplier_paid = self.get_total_supplier_paid_amount(obj)

    #     old_debt = old_sales_amount - total_paid - total_purchase_amount + total_supplier_paid
    #     return float(max(old_debt, Decimal('0')).quantize(Decimal("0.01")))

    # def get_new_debt(self, obj):
    #     """
    #     Yeni borc - cari satışın məbləği (vahid * miqdar * qiymət)
    #     """
    #     total = Decimal('0')
    #     for sale in obj.salelist_sales.filter(status="S"):
    #         total += self._get_total_value(sale)
    #     return float(total.quantize(Decimal("0.01")))

    # def get_paid_amount(self, obj):
    #     """
    #     Müştərinin ödədiyi məbləğ
    #     """
    #     customer = self.get_customer_obj(obj)
    #     if not customer:
    #         return 0

    #     old_sales_amount = self.get_total_sales_amount(customer, obj.id)
    #     total_paid = self.get_total_paid_amount(obj)

    #     paid_amount = total_paid - old_sales_amount
    #     return float(max(paid_amount, Decimal('0')).quantize(Decimal("0.01")))

    # def get_total_debt(self, obj):
    #     """
    #     Ümumi borc - bütün satışlar - ödənişlər - alışlar + tədarükçü ödənişləri
    #     """
    #     customer = self.get_customer_obj(obj)
    #     if not customer:
    #         return 0

    #     total_sales = self.get_total_sales_amount(customer, None)
    #     total_purchase = self.get_total_purchase_amount(customer)
    #     total_paid = self.get_total_paid_amount(obj)
    #     total_supplier_paid = self.get_total_supplier_paid_amount(obj)

    #     total_debt = total_sales - total_paid - total_purchase + total_supplier_paid
    #     return float(max(total_debt, Decimal('0')).quantize(Decimal("0.01")))



    # ================== QAİMƏ ÜZRƏ BORC HESABLAMASI ==================

    def _list_datetime(self, salelist):
        """Qaimənin tarixi = daxilindəki satışların ən son datetime-ı"""
        return salelist.salelist_sales.aggregate(dt=Max("datetime"))["dt"]

    def _calc(self, obj):
        """
        Hər qaimə üçün zaman çərçivəsinə görə hesablama.
        Nəticə keşlənir ki, 4 field üçün təkrar sorğu getməsin.
        """
        cache = self.__dict__.setdefault("_calc_cache", {})
        if obj.id in cache:
            return cache[obj.id]

        customer = self.get_customer_obj(obj)
        zero = Decimal("0")
        if not customer:
            result = dict(old=zero, new=zero, paid=zero, total=zero)
            cache[obj.id] = result
            return result

        start = self._list_datetime(obj)

        # Bu müştərinin bütün qaimələri (tarix, id) sırası ilə
        lists = list(
            SaleList.objects.filter(salelist_sales__customer=customer)
            .annotate(dt=Max("salelist_sales__datetime"))
            .distinct()
            .order_by("dt", "id")
        )
        idx = next((i for i, l in enumerate(lists) if l.id == obj.id), 0)
        prev_ids = [l.id for l in lists[:idx]]
        next_list = lists[idx + 1] if idx + 1 < len(lists) else None
        end = next_list.dt if next_list else None  # None = indiyə qədər

        # ---------- KÖHNƏ BORC (bu qaimədən əvvəl) ----------
        old_sales = Sale.objects.filter(customer=customer, status="S").filter(
            salelist_id__in=prev_ids
        ).select_related("product", "customer")
        old_sales_total = sum((self._get_total_value(s) for s in old_sales), zero)

        pay_before = Payment.objects.filter(customer=customer, datetime__lt=start)
        old_payments = sum((Decimal(str(p.amount or 0)) for p in pay_before), zero)

        pur_before = Purchase.objects.filter(
            supplier=customer, status="A", purchaselist__currency="M",
            date__lt=start.date(),
        ).select_related("product")
        old_purchases = sum(
            (self._purchase_value(p) for p in pur_before), zero
        )

        sp_before = SupplierPayment.objects.filter(
            supplier=customer, currency="M", datetime__lt=start
        )
        old_sp = sum((Decimal(str(p.amount or 0)) for p in sp_before), zero)

        old_debt = old_sales_total - old_payments - old_purchases + old_sp

        # ---------- YENİ BORC (bu qaimənin özü) ----------
        new_debt = sum(
            (self._get_total_value(s) for s in
             obj.salelist_sales.filter(status="S").select_related("product", "customer")),
            zero,
        )

        # ---------- ÖDƏDİYİ (bu qaimədən növbəti qaimənin tarixinə qədər) ----------
        pay_window = Payment.objects.filter(customer=customer, datetime__gte=start)
        pur_window = Purchase.objects.filter(
            supplier=customer, status="A", purchaselist__currency="M",
            date__gte=start.date(),
        ).select_related("product")
        sp_window = SupplierPayment.objects.filter(
            supplier=customer, currency="M", datetime__gte=start
        )
        if end:
            pay_window = pay_window.filter(datetime__lt=end)
            pur_window = pur_window.filter(date__lt=end.date())
            sp_window = sp_window.filter(datetime__lt=end)

        paid = sum((Decimal(str(p.amount or 0)) for p in pay_window), zero)
        window_purchases = sum((self._purchase_value(p) for p in pur_window), zero)
        window_sp = sum((Decimal(str(p.amount or 0)) for p in sp_window), zero)

        total_debt = old_debt + new_debt - paid - window_purchases + window_sp

        result = dict(old=old_debt, new=new_debt, paid=paid, total=total_debt)
        cache[obj.id] = result
        return result

    def _purchase_value(self, purchase):
        if not purchase or not purchase.product:
            return Decimal("0")
        multiplier = self._get_multiplier(purchase.product)
        amount = Decimal(str(purchase.amount or 0))
        price = Decimal(str(purchase.price or 0))
        return multiplier * amount * price

    # ================== SERIALIZER METODLARI ==================

    def get_old_debt(self, obj):
        return float(self._calc(obj)["old"].quantize(Decimal("0.01")))

    def get_new_debt(self, obj):
        return float(self._calc(obj)["new"].quantize(Decimal("0.01")))

    def get_paid_amount(self, obj):
        return float(self._calc(obj)["paid"].quantize(Decimal("0.01")))

    def get_total_debt(self, obj):
        return float(self._calc(obj)["total"].quantize(Decimal("0.01")))

    def get_total_profit(self, obj):
        """
        Ümumi gəlir - satış qiyməti - FIFO maya dəyəri (consumed_batches-dən DƏQİQ)
        """
        total_revenue = Decimal('0')
        total_cost = Decimal('0')

        for sale in obj.salelist_sales.filter(status="S"):
            total_revenue += self._get_total_value(sale)
            total_cost += self._get_exact_cost_value(sale)

        total_profit = total_revenue - total_cost
        return float(total_profit.quantize(Decimal("0.01")))
    
class SaleListDestroySerializer(serializers.ModelSerializer):
    class Meta:
        model = SaleList
        fields = "__all__"

class SaleCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Sale
        fields = "__all__"

    

class SaleListUpdateSerializer(serializers.Serializer):
    customer_id = serializers.IntegerField(required=False)
    status = serializers.CharField(allow_blank=True)
    dt = serializers.DateTimeField(allow_null=True) # datetime
    
class PaymentSerializer(serializers.ModelSerializer):
    customer = CustomUserSerializer()
    class Meta:
        model = Payment
        fields = "__all__"

class PaymentCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = "__all__"

class ProductActionSerializer(serializers.ModelSerializer):
    customer = CustomUserSerializer()
    product = ProductSerializer()
    class Meta:
        model = ProductAction
        fields = "__all__"

class CustomerActionSerializer(serializers.ModelSerializer):
    customer = serializers.SerializerMethodField()
    product = ProductSerializer()
    class Meta:
        model = CustomerAction
        fields = "__all__"

    def get_customer(self, obj):
        return obj.customer.username

class CustomerActionListSerializer(serializers.ModelSerializer):
    customer = serializers.SerializerMethodField()
    date = serializers.SerializerMethodField()
    product_price = serializers.SerializerMethodField()
    payment_amount = serializers.SerializerMethodField()
    total_amount = serializers.SerializerMethodField()
    remaining_amount = serializers.SerializerMethodField()
    action = serializers.SerializerMethodField()

    class Meta:
        model = CustomerActionList
        fields = "__all__"

    def get_customer(self, obj):
        if obj.c_customer_actions.exists():
            return obj.c_customer_actions.first().customer.username
        return None
    
    def get_date(self, obj):
        if obj.c_customer_actions.exists():
            return obj.c_customer_actions.first().date
        return None
    
    def get_product_price(self, obj):
        return sum([action.product_price for action in obj.c_customer_actions.all() if action.product_price is not None])
    
    def get_payment_amount(self, obj):
        return sum([action.payment_amount for action in obj.c_customer_actions.all() if action.product_price is None])
    
    def get_total_amount(self, obj):
        return sum(action.total_amount for action in obj.c_customer_actions.all() if action.total_amount is not None)
    
    def get_remaining_amount(self, obj):
        return sum(action.remaining_amount for action in obj.c_customer_actions.all() if action.total_amount is not None)
    
    def get_action(self, obj):
        return obj.c_customer_actions.first().action if obj.c_customer_actions.exists() else ""
    
    

class BulkPurchaseSerializer(serializers.Serializer):
    purchaselist = serializers.IntegerField(required=False)
    supplier = serializers.IntegerField()
    date = serializers.DateField()
    status = serializers.CharField()
    currency = serializers.CharField()
    products = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)
    amounts = serializers.ListField(
    child=serializers.DecimalField(max_digits=13, decimal_places=3),
    allow_empty=False
)
    purchase_prices = serializers.ListField(child=serializers.DecimalField(max_digits=13, decimal_places=3), allow_empty=False)
    cost_prices = serializers.ListField(child=serializers.DecimalField(max_digits=13, decimal_places=3), allow_empty=False)
    prices = serializers.ListField(child=serializers.DecimalField(max_digits=13, decimal_places=3), allow_empty=False)
    discount_prices = serializers.ListField(child=serializers.DecimalField(max_digits=13, decimal_places=3), allow_empty=False)
    # Yeni sahə - vahidlərin siyahısı (hər məhsul üçün)
    units = serializers.ListField(child=serializers.CharField(), required=False)
    # Yeni sahə - vahid qiymətləri (1 kq və ya 1 metr üçün)
    unit_prices = serializers.ListField(child=serializers.DecimalField(max_digits=13, decimal_places=3), required=False)

    def validate(self, attrs):
        products = attrs.get('products', [])
        amounts = attrs.get('amounts', [])
        units = attrs.get('units', [])
        
        # Əgər units göndərilməyibsə, hər məhsulun öz unit-indən istifadə et
        if not units:
            units = []
            for product_id in products:
                product = Product.objects.get(id=product_id)
                units.append(product.unit)
            attrs['units'] = units
        
        # units və amounts uzunluqları eyni olmalıdır
        if len(units) != len(amounts):
            raise serializers.ValidationError("Units and amounts lengths must be equal")
        
        # Hər bir məhsul üçün unit yoxlaması
        for i, product_id in enumerate(products):
            product = Product.objects.get(id=product_id)
            unit = units[i]
            amount = Decimal(str(amounts[i]))
            
            # Məhsulun unit-i ilə göndərilən unit uyğun olmalıdır
            if unit != product.unit:
                raise serializers.ValidationError(
                    f"'{product.name}' məhsulu '{product.unit}' vahidi ilə satılır, siz '{unit}' göndərdiniz."
                )
            
            # Əgər unit 'piece' dirsə, amount tam ədəd olmalıdır
            if unit == "piece" and amount != amount.to_integral_value():
                raise serializers.ValidationError(
                    f"'{product.name}' məhsulu ədədlə satılır, kəsr ədəd daxil edilə bilməz."
                )
        
        return attrs

class BulkSaleSerializer(serializers.Serializer):
    salelist = serializers.IntegerField(required=False)
    customer = serializers.IntegerField()
    products = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)
    prices = serializers.ListField(child=serializers.DecimalField(max_digits=13, decimal_places=3), allow_empty=False)
    discount_prices = serializers.ListField(
        child=serializers.DecimalField(max_digits=13, decimal_places=3),
        required=False
    )
    amounts = serializers.ListField(
    child=serializers.DecimalField(max_digits=13, decimal_places=3),
    allow_empty=False
)
    datetimes = serializers.ListField(child=serializers.DateTimeField(), allow_empty=False)
    statuses = serializers.ListField(child=serializers.CharField(), allow_empty=False)
    # Yeni sahə - vahidlərin siyahısı (hər məhsul üçün)
    units = serializers.ListField(child=serializers.CharField(), required=False)

    def validate(self, attrs):
        products = attrs.get('products', [])
        amounts = attrs.get('amounts', [])
        units = attrs.get('units', [])
        
        # Əgər units göndərilməyibsə, hər məhsulun öz unit-indən istifadə et
        if not units:
            units = []
            for product_id in products:
                product = Product.objects.get(id=product_id)
                units.append(product.unit)
            attrs['units'] = units
        
        # units və amounts uzunluqları eyni olmalıdır
        if len(units) != len(amounts):
            raise serializers.ValidationError("Units and amounts lengths must be equal")
        
        # Hər bir məhsul üçün unit yoxlaması
        for i, product_id in enumerate(products):
            product = Product.objects.get(id=product_id)
            unit = units[i]
            amount = Decimal(str(amounts[i]))
            
            # Məhsulun unit-i ilə göndərilən unit uyğun olmalıdır
            if unit != product.unit:
                raise serializers.ValidationError(
                    f"'{product.name}' məhsulu '{product.unit}' vahidi ilə satılır, siz '{unit}' göndərdiniz."
                )
            
            # Əgər unit 'piece' dirsə, amount tam ədəd olmalıdır
            if unit == "piece" and amount != amount.to_integral_value():
                raise serializers.ValidationError(
                    f"'{product.name}' məhsulu ədədlə satılır, kəsr ədəd daxil edilə bilməz."
                )
        
        return attrs
class ReturnBackSerializer(serializers.ModelSerializer):
    sale = SaleSerializer()
    class Meta:
        model = ReturnBack
        fields = "__all__"

class ReturnBackCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReturnBack
        fields = "__all__"

class ExpenseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Expense
        fields = "__all__"

class SupplierPaymentSerializer(serializers.ModelSerializer):
    supplier = CustomUserSerializer()
    class Meta:
        model = SupplierPayment
        fields = "__all__"

class SupplierPaymentCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = SupplierPayment
        fields = "__all__"