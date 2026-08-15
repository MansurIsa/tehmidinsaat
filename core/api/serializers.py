from decimal import Decimal

from rest_framework import serializers
from core.models import (
    CustomUser, SiteSettings, Banner, ProductCategory,
     Product, ProductAbout, Application, SocialMedia, Advantage,
    Activity, Service, Mission, BasketItem, Article, Order, OrderItem, WantedProduct
)
from accounting.models import ReturnBack
from accounting.utils import get_effective_price
from django.contrib.auth.password_validation import validate_password

class CustomUserCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True)

    class Meta:
        model = CustomUser
        fields = ("username", "first_name", "last_name", "address", "password", "phone_number", "status", "is_staff", "is_superuser")

    def validate(self, data):
        validate_password(data["password"])
        return data
    
    def create(self, validated_data):
        user = CustomUser.objects.create_user(
            username = validated_data["username"],
            first_name = validated_data["first_name"],
            last_name = validated_data["last_name"],
            address = validated_data["address"],
            password = validated_data["password"],
            phone_number = validated_data["phone_number"],
            status = validated_data["status"],
            is_staff = validated_data["is_staff"],
            is_superuser = validated_data["is_superuser"]
        )
        return user

class CustomUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomUser
        exclude = ("password", "groups", "user_permissions")
    
class CustomUserRetrieveSerializer(serializers.ModelSerializer):
    customer_debt_amount = serializers.SerializerMethodField()
    our_debt_amount = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = ("id", "customer_debt_amount", "our_debt_amount")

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
            return Decimal('1')
        
        if product.unit == 'piece':
            if product.unit_weight:
                return Decimal(str(product.unit_weight))
            if product.unit_length:
                return Decimal(str(product.unit_length))
            return Decimal('1')
        return Decimal('1')

    def _get_sale_total_value(self, sale):
        """
        Bir satışın ümumi dəyərini hesablayır: multiplier * amount * effective_price
        """
        if not sale or not sale.product:
            return Decimal('0')
        
        multiplier = self._get_multiplier(sale.product)
        amount = Decimal(str(sale.amount)) if sale.amount else Decimal('0')
        effective_price = get_effective_price(sale.customer, sale.price, sale.discount_price)
        
        return multiplier * amount * effective_price

    def _get_purchase_total_value(self, purchase):
        """
        Bir alışın ümumi dəyərini hesablayır: multiplier * amount * price
        """
        if not purchase or not purchase.product:
            return Decimal('0')
        
        multiplier = self._get_multiplier(purchase.product)
        amount = Decimal(str(purchase.amount)) if purchase.amount else Decimal('0')
        price = Decimal(str(purchase.price)) if purchase.price else Decimal('0')
        
        return multiplier * amount * price

    # ================== GETTER METODLARI ==================

    def get_total_sales_amount(self, obj):
        """
        Müştərinin ümumi satış məbləği (status='S')
        """
        total = Decimal('0')
        for sale in obj.customer_sales.filter(status="S"):
            total += self._get_sale_total_value(sale)
        return total

    def get_total_payments_amount(self, obj):
        """
        Müştərinin ümumi ödədiyi məbləğ
        """
        total = Decimal('0')
        for payment in obj.payments.all():
            total += Decimal(str(payment.amount)) if payment.amount else Decimal('0')
        return total

    def get_total_purchases_amount(self, obj):
        """
        Müştərinin (tədarükçü kimi) ümumi alış məbləği (status='A', currency='M')
        """
        total = Decimal('0')
        for purchase in obj.supplier_purchases.filter(status="A", purchaselist__currency="M"):
            total += self._get_purchase_total_value(purchase)
        return total

    def get_total_supplier_payments_amount(self, obj):
        """
        Tədarükçüyə ödənilən ümumi məbləğ (currency='M')
        """
        total = Decimal('0')
        for payment in obj.supplier_payments.filter(currency="M"):
            total += Decimal(str(payment.amount)) if payment.amount else Decimal('0')
        return total

    def get_total_supplier_payments_by_currency(self, obj, currency):
        """
        Tədarükçüyə ödənilən ümumi məbləğ (müəyyən valyutada)
        """
        total = Decimal('0')
        for payment in obj.supplier_payments.filter(currency=currency):
            total += Decimal(str(payment.amount)) if payment.amount else Decimal('0')
        return total

    def get_total_purchases_by_currency(self, obj, currency):
        """
        Müştərinin (tədarükçü kimi) ümumi alış məbləği (müəyyən valyutada)
        """
        total = Decimal('0')
        for purchase in obj.supplier_purchases.filter(status="A", purchaselist__currency=currency):
            total += self._get_purchase_total_value(purchase)
        return total

    # ================== ƏSAS HESABLAMALAR ==================

    def get_customer_debt_amount(self, obj):
        """
        Müştərinin borcu: satışlar - ödənişlər - alışlar + tədarükçü ödənişləri
        """
        total_sales = self.get_total_sales_amount(obj)
        total_payments = self.get_total_payments_amount(obj)
        total_purchases = self.get_total_purchases_amount(obj)
        total_supplier_payments = self.get_total_supplier_payments_amount(obj)
        
        debt = total_sales - total_payments - total_purchases + total_supplier_payments
        return max(debt, Decimal('0'))

    def get_our_debt_amount(self, obj):
        """
        Bizim tədarükçüyə borcumuz: alışlar - tədarükçü ödənişləri - müştəri borcu
        Hər valyuta üçün ayrıca hesablanır
        """
        if not obj.is_supplier:
            return None
        
        result = []
        currencies = ['M', 'D', 'R']
        
        for currency in currencies:
            total_purchases = self.get_total_purchases_by_currency(obj, currency)
            total_supplier_payments = self.get_total_supplier_payments_by_currency(obj, currency)
            
            # Müştəri borcunu (AZN) çıxırıq (yalnız manat üçün)
            customer_debt = Decimal('0')
            if currency == 'M':
                customer_debt = self.get_customer_debt_amount(obj)
            
            debt = total_purchases - total_supplier_payments - customer_debt
            result.append(max(debt, Decimal('0')))
        
        return result

    # ================== KÖHNƏ METODLAR (UYĞUNLUQ ÜÇÜN) ==================
    
    def get_total_amount(self, obj):
        """Köhnə metod - uyğunluq üçün saxlanılır"""
        total = Decimal('0')
        for sale in obj.customer_sales.filter(status="S"):
            total += self._get_sale_total_value(sale)
        return total
    
    def get_total_paid_amount(self, obj):
        """Köhnə metod - uyğunluq üçün saxlanılır"""
        return self.get_total_payments_amount(obj)
class SiteSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = SiteSettings
        fields = "__all__"

class BannerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Banner
        fields = "__all__"
    
class ProductCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductCategory
        fields = "__all__"

# class BrandSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = Brand
#         fields = "__all__"

# class StoreSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = Store
#         fields = "__all__"

class ArticleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Article
        fields = "__all__"
        validators = [
            serializers.UniqueTogetherValidator(
                queryset=Article.objects.all(),
                fields=["product", "name"],
                message="Bu product üçün bu artikl artıq mövcuddur."
            )
        ]

class ProductAboutSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductAbout
        fields = "__all__"

class ProductListSerializer(serializers.ModelSerializer):
    article_names = serializers.SlugRelatedField(
        many=True,
        read_only=True,
        slug_field="name",
        source="articles"
    )
    
    # ================== YENİ SAHƏLƏR ==================
    unit_display = serializers.SerializerMethodField()
    total_measure = serializers.SerializerMethodField()
    unit_weight_display = serializers.SerializerMethodField()
    unit_length_display = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = (
            "id",
            "name",
            "image",
            "unit",
            "unit_display",
            "amount",
            "price",
            "discount_price",
            "article_names",
            "unit_weight",
            "unit_length",
            "unit_weight_display",
            "unit_length_display",
            "total_measure",
        )

    def get_unit_display(self, obj):
        """Məhsulun vahidini göstərmək üçün"""
        if obj.unit == 'kg':
            return 'kq'
        if obj.unit == 'metre':
            return 'm'
        if obj.unit == 'piece':
            if obj.unit_weight:
                return f"əd. ({obj.unit_weight} kq/əd.)"
            if obj.unit_length:
                return f"əd. ({obj.unit_length} m/əd.)"
            return 'əd.'
        return '-'

    def get_total_measure(self, obj):
        """Məhsulun ümumi çəkisini/uzunluğunu hesablayır"""
        if not obj.amount:
            return 0
        
        amount = float(obj.amount)
        
        if obj.unit == 'piece':
            if obj.unit_weight:
                return round(amount * float(obj.unit_weight), 2)
            if obj.unit_length:
                return round(amount * float(obj.unit_length), 2)
            return amount
        if obj.unit == 'kg' or obj.unit == 'metre':
            return round(amount, 2)
        return 0

    def get_unit_weight_display(self, obj):
        """1 ədədin çəkisini göstərmək üçün"""
        if obj.unit == 'piece' and obj.unit_weight:
            return f"{obj.unit_weight} kq/əd."
        return None

    def get_unit_length_display(self, obj):
        """1 ədədin uzunluğunu göstərmək üçün"""
        if obj.unit == 'piece' and obj.unit_length:
            return f"{obj.unit_length} m/əd."
        return None

class ProductSerializer(serializers.ModelSerializer):
    category = ProductCategorySerializer()
    # brand = BrandSerializer()
    # store = StoreSerializer()
    articles = ArticleSerializer(many=True)
    product_abouts = ProductAboutSerializer(many=True)

    class Meta:
        model = Product
        fields = "__all__"

class ProductCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ("name", "image", "category", "unit", "unit_weight", "unit_length")
    
    def validate(self, attrs):
        unit = attrs.get("unit", "piece")
        unit_weight = attrs.get("unit_weight")
        unit_length = attrs.get("unit_length")
        
        # Əgər unit 'piece' deyilsə, unit_weight və unit_length göndərilə bilməz
        if unit != "piece":
            if unit_weight:
                raise serializers.ValidationError({
                    "unit_weight": "Yalnız 'Ədəd' vahidi üçün çəki təyin edilə bilər."
                })
            if unit_length:
                raise serializers.ValidationError({
                    "unit_length": "Yalnız 'Ədəd' vahidi üçün uzunluq təyin edilə bilər."
                })
        
        # Əgər unit 'piece' dirsə, hər ikisi birdən ola bilməz
        if unit == "piece":
            if unit_weight and unit_length:
                raise serializers.ValidationError({
                    "unit_weight": "Bir məhsul həm çəki, həm də uzunluq ilə təyin edilə bilməz."
                })
        
        return attrs
class ProductUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = "__all__"
    
    def validate(self, attrs):
        unit = attrs.get("unit", self.instance.unit if self.instance else "piece")
        amount = attrs.get("amount", self.instance.amount if self.instance else None)
        unit_weight = attrs.get("unit_weight")
        unit_length = attrs.get("unit_length")
        
        if amount is not None:
            amt = Decimal(str(amount))
            if unit == "piece" and amt != amt.to_integral_value():
                raise serializers.ValidationError({
                    "amount": "Ədəd üçün miqdar tam ədəd olmalıdır."
                })
        
        if unit == "piece":
            if unit_weight and unit_length:
                raise serializers.ValidationError({
                    "unit_weight": "Bir məhsul həm çəki, həm də uzunluq ilə təyin edilə bilməz."
                })
        else:
            if unit_weight:
                raise serializers.ValidationError({
                    "unit_weight": "Yalnız 'Ədəd' vahidi üçün çəki təyin edilə bilər."
                })
            if unit_length:
                raise serializers.ValidationError({
                    "unit_length": "Yalnız 'Ədəd' vahidi üçün uzunluq təyin edilə bilər."
                })
        
        return attrs
class ApplicationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Application
        fields = "__all__"

class SocialMediaSerializer(serializers.ModelSerializer):
    class Meta:
        model = SocialMedia
        fields = "__all__"

class AdvantageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Advantage
        fields = "__all__"

class ActivitySerializer(serializers.ModelSerializer):
    class Meta:
        model = Activity
        fields = "__all__"

class ServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = "__all__"

class MissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Mission
        fields = "__all__"

# core/api/serializers.py

class BasketItemSerializer(serializers.ModelSerializer):
    product = ProductSerializer()
    
    # ================== YENİ SAHƏLƏR ==================
    total_measure = serializers.SerializerMethodField()
    unit_display = serializers.SerializerMethodField()
    total_value = serializers.SerializerMethodField()
    
    class Meta:
        model = BasketItem
        fields = "__all__"
    
    def get_total_measure(self, obj):
        """Məhsulun ümumi çəkisini/uzunluğunu hesablayır"""
        if not obj or not obj.product:
            return 0
        
        product = obj.product
        quantity = float(obj.quantity) if obj.quantity else 0
        amount = float(product.amount) if product.amount else 0
        
        if product.unit == 'piece':
            if product.unit_weight:
                return {
                    'value': round(quantity * float(product.unit_weight), 2),
                    'unit': 'kq'
                }
            if product.unit_length:
                return {
                    'value': round(quantity * float(product.unit_length), 2),
                    'unit': 'm'
                }
            return {
                'value': quantity,
                'unit': 'ədəd'
            }
        if product.unit == 'kg':
            return {
                'value': round(quantity, 2),
                'unit': 'kq'
            }
        if product.unit == 'metre':
            return {
                'value': round(quantity, 2),
                'unit': 'm'
            }
        return None
    
    def get_unit_display(self, obj):
        """Məhsulun vahidini göstərmək üçün"""
        if not obj or not obj.product:
            return '-'
        
        product = obj.product
        
        if product.unit == 'kg':
            return 'kq'
        if product.unit == 'metre':
            return 'm'
        if product.unit == 'piece':
            if product.unit_weight:
                return f"ədəd ({product.unit_weight} kq/ədəd)"
            if product.unit_length:
                return f"ədəd ({product.unit_length} m/ədəd)"
            return 'ədəd'
        return '-'
    
    def get_total_value(self, obj):
        """Məhsulun ümumi dəyərini hesablayır"""
        if not obj or not obj.product:
            return 0
        
        product = obj.product
        quantity = float(obj.quantity) if obj.quantity else 0
        price = float(product.price) if product.price else 0
        
        if product.unit == 'piece':
            if product.unit_weight:
                return round(quantity * float(product.unit_weight) * price, 2)
            if product.unit_length:
                return round(quantity * float(product.unit_length) * price, 2)
            return round(quantity * price, 2)
        if product.unit == 'kg' or product.unit == 'metre':
            return round(quantity * price, 2)
        return 0
class BasketItemCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = BasketItem
        fields = "__all__"

class BasketCleanSerializer(serializers.Serializer):
    item_ids = serializers.ListField(
        child = serializers.IntegerField(), allow_empty=False
    )

class OrderCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = "__all__"

class ProductArticleSerializer(serializers.Serializer):
    article_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=True)
    articles = serializers.ListField(child=serializers.CharField(), allow_empty=True)
    about_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=True)
    titles = serializers.ListField(child=serializers.CharField(), allow_empty=True)
    contents = serializers.ListField(child=serializers.CharField(), allow_empty=True)


class WantedProductCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = WantedProduct
        fields = "__all__"

# from django.db import transaction
# import json

# def normalize_list(value):
#     if isinstance(value, str):
#         try:
#             return json.loads(value.replace("'", '"'))
#         except Exception:
#             return []
#     return value

# class ProductCreateSerializer(serializers.ModelSerializer):
#     article_names = serializers.ListField(
#         child=serializers.CharField(),
#         write_only=True,
#         required=False
#     )
#     titles = serializers.ListField(
#         child=serializers.CharField(),
#         write_only=True,
#         required=False
#     )
#     contents = serializers.ListField(
#         child=serializers.CharField(),
#         write_only=True,
#         required=False
#     )

#     class Meta:
#         model = Product
#         fields = (
#             "name", "degree", "image",
#             "category", "brand", "store",
#             "article_names",
#             "titles",
#             "contents",
#         )

#     def to_internal_value(self, data):
#         data = data.copy()  # 🔥 QueryDict fix

#         def parse_list(value):
#             if isinstance(value, str):
#                 try:
#                     return json.loads(value)
#                 except Exception:
#                     return []
#             return value

#         for field in ("article_names", "titles", "contents"):
#             if field in data:
#                 data[field] = parse_list(data[field])

#         return super().to_internal_value(data)
    
#     def validate(self, attrs):
#         store = attrs.get("store")
#         article_names = attrs.get("article_names", [])

#         for name in article_names:
#             if Article.objects.filter(
#                 name=name,
#                 product__store=store
#             ).exists():
#                 raise serializers.ValidationError(
#                     f"Artikl '{name}' artıq mövcuddur."
#                 )
#         return attrs
    
#     def create(self, validated_data):
#         article_names = validated_data.pop("article_names", [])
#         titles = validated_data.pop("titles", [])
#         contents = validated_data.pop("contents", [])

#         with transaction.atomic():
#             product = Product.objects.create(**validated_data)

#             Article.objects.bulk_create([
#                 Article(name=name, product=product)
#                 for name in article_names
#             ])

#             ProductAbout.objects.bulk_create([
#                 ProductAbout(
#                     product=product,
#                     title=titles[i],
#                     content=contents[i]
#                 )
#                 for i in range(min(len(titles), len(contents)))
#             ])

#         return product

