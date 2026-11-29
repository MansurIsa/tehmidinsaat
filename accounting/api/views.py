from rest_framework.generics import ListAPIView, CreateAPIView, RetrieveUpdateDestroyAPIView, RetrieveAPIView, DestroyAPIView, UpdateAPIView
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, filters
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from rest_framework.pagination import PageNumberPagination
from accounting.models import PurchaseList, Purchase, Stock, SaleList, Sale, Payment, ProductAction, CustomerAction, ReturnBack, Expense, SupplierPayment, CustomerActionList
from accounting.api.serializers import (
    PurchaseCreateSerializer, PurchaseSerializer, PurchaseListSerializer, PurchaseListRetrieveSerializer, PurchaseListUpdateSerializer,
    PurchaseListDestroySerializer, AddToStockSerializer, StockSerializer, StockUpdateSerializer, SaleSerializer, 
    SaleListSerializer, SaleListRetrieveSerializer, SaleListDestroySerializer, SaleCreateSerializer, SaleListUpdateSerializer, PaymentSerializer, 
    PaymentCreateSerializer, ProductActionSerializer, CustomerActionSerializer, BulkPurchaseSerializer, BulkSaleSerializer, 
    ReturnBackSerializer, ReturnBackCreateSerializer, ExpenseSerializer, SupplierPaymentSerializer, SupplierPaymentCreateSerializer,
    CustomerActionListSerializer, ShortSaleSerializer
)
from core.models import Product, CustomUser
from core.api.serializers import ProductSerializer, ProductUpdateSerializer, CustomUserSerializer,CustomUserRetrieveSerializer
from django.shortcuts import get_object_or_404
from datetime import datetime
from django.utils import timezone
from decimal import Decimal

from rest_framework.filters import BaseFilterBackend

from datetime import timedelta

from accounting.utils import get_effective_price


def get_fifo_cost_and_consume(stock: Stock, amount: Decimal):
    """
    Stock-dan FIFO ilə `amount` qədər çıxarır.
    Qaytarır: (weighted_avg_cost_price: Decimal, consumed_batches: list)

    DƏYİŞDİ: artıq yalnız ortalama qiyməti yox, istifadə olunan HƏR BİR
    əsl partiyanı da (öz orijinal purchase_id/amount/price-ı ilə) qaytarır.
    Bu siyahı Sale.consumed_batches-də saxlanılmalıdır ki, sonradan
    (edit/delete zamanı) partiyalar ortalama ilə yox, öz əsl
    qiymətləri ilə geri qaytarıla bilsin — əks halda təkrarlanan
    edit-lərdə FIFO dəqiqliyi itir.
    """
    removed_batches = stock.remove_from_batches(amount)
    total_cost = Decimal("0.00")
    total_amount = Decimal("0.00")
    for batch in removed_batches:
        b_amount = Decimal(str(batch["amount"]))
        b_price = Decimal(str(batch["purchase_price"]))
        total_cost += b_amount * b_price
        total_amount += b_amount

    if total_amount > 0:
        avg_cost = (total_cost / total_amount).quantize(Decimal("0.01"))
    else:
        avg_cost = Decimal("0.00")

    return avg_cost, removed_batches


def return_consumed_batches_to_stock(stock: Stock, consumed_batches):
    """
    YENİ: ortalama cost_price ilə tək partiya əlavə etmək əvəzinə,
    FIFO zamanı istifadə olunmuş HƏR BİR əsl partiyanı öz orijinal
    qiyməti ilə geri qaytarır.
    """
    if not consumed_batches:
        return
    for batch in consumed_batches:
        stock.add_batch(
            batch["amount"],
            batch["purchase_price"],
            batch.get("date") or timezone.now().date(),
            purchase_id=batch.get("purchase_id"),
        )


def return_amount_to_stock(stock: Stock, amount: Decimal, cost_price: Decimal, date=None, purchase_id=None):
    """
    KÖHNƏ FUNKSİYA — artıq Sale axınlarında İSTİFADƏ OLUNMUR (ortalama
    qiymətlə qaytardığı üçün FIFO dəqiqliyini pozur). Yalnız geriyə
    uyğunluq üçün saxlanılıb; başqa modullarda lazım olarsa istifadə et.
    """
    stock.add_batch(amount, cost_price, date or timezone.now().date(), purchase_id=purchase_id)
class TotalDebtFilterBackend(BaseFilterBackend):
    """
    Filter queryset by min_total_debt and max_total_debt query params.
    """
    def filter_queryset(self, request, queryset, view):
        min_amount = request.query_params.get('min_total_amount')
        max_amount = request.query_params.get('max_total_amount')

        if not min_amount and not max_amount:
            return queryset

        # convert to float
        if min_amount:
            min_amount = float(min_amount)
        if max_amount:
            max_amount = float(max_amount)

        # filter manually because total_debt is Python property
        filtered = []
        for sale in queryset:
            amount = sale.total_amount
            if min_amount is not None and amount < min_amount:
                continue
            if max_amount is not None and amount > max_amount:
                continue
            filtered.append(sale)

        return filtered
    
from django.utils.dateparse import parse_date


class PurchaseDateFilterBackend(BaseFilterBackend):
    """
    start_date / end_date (YYYY-MM-DD) üzrə PurchaseList filtri.
    PurchaseListListAPIView.get_queryset()-dəki `date` annotasiyasından istifadə edir.
    """
    def filter_queryset(self, request, queryset, view):
        start_date = parse_date(request.query_params.get('start_date') or '')
        end_date = parse_date(request.query_params.get('end_date') or '')

        if start_date:
            queryset = queryset.filter(date__gte=start_date)
        if end_date:
            queryset = queryset.filter(date__lte=end_date)
        return queryset


class SaleDateFilterBackend(BaseFilterBackend):
    """
    start_date / end_date (YYYY-MM-DD) üzrə SaleList filtri.
    SaleListListAPIView.get_queryset()-dəki `dt` annotasiyasından istifadə edir.
    """
    def filter_queryset(self, request, queryset, view):
        start_date = parse_date(request.query_params.get('start_date') or '')
        end_date = parse_date(request.query_params.get('end_date') or '')

        if start_date:
            queryset = queryset.filter(dt__date__gte=start_date)
        if end_date:
            queryset = queryset.filter(dt__date__lte=end_date)
        return queryset

class CustomPagination(PageNumberPagination):
    page_size = 10  # default olaraq hər səhifədə 10 obyekt
    page_size_query_param = 'page_size'  # istifadəçi ?page_size=20 yaza bilər
    max_page_size = 100  # maksimum icazə verilən ölçü

class PurchaseCreateAPIView(CreateAPIView):
    queryset = Purchase.objects.all()
    serializer_class = PurchaseCreateSerializer

    def create(self, request, *args, **kwargs):

        purchase_data = {
            "supplier": request.data.get("supplier"),
            "product": request.data.get("product"),
            "amount": request.data.get("amount"),
            "date": request.data.get("date"),
            "status": request.data.get("status"),
            "price": request.data.get("purchase_price"),
            "cost_price": request.data.get("cost_price"),
            "sale_price": request.data.get("price"),
            "discount_price": request.data.get("discount_price"),
        }

        product_data = {
            "cost_price": request.data.get("cost_price"),
            "purchase_price": request.data.get("purchase_price"),
            "price": request.data.get("price"),
            "discount_price": request.data.get("discount_price"),
            "currency": request.data.get("currency")
        }

        serializer = self.get_serializer(data=purchase_data)
        if serializer.is_valid():
            purchase = serializer.save()
            product = Product.objects.get(id=purchase_data["product"])

            product.cost_price = product_data["cost_price"]
            product.purchase_price = product_data["purchase_price"]
            product.price = product_data["price"]
            product.discount_price = product_data["discount_price"]
            product.currency = product_data["currency"] if product_data["currency"] else product.currency
            product.save()

            stock_status = serializer.data.get("status")
            if stock_status == "A":
                stock, created = Stock.objects.get_or_create(product=product)
                # DƏYİŞDİ: birbaşa amount artırmaq yerinə FIFO partiyası kimi əlavə edirik
                stock.add_batch(
                    purchase_data["amount"],
                    purchase_data["cost_price"],
                    purchase_data["date"],
                    purchase_id=purchase.id
                )
                product.amount = stock.amount
                product.save()

            response_data = {
                "message": f"{Decimal(str(purchase_data['amount']))} Məhsul alındı: {product.name}"
            }
            return Response(response_data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
class PurchaseRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    queryset = Purchase.objects.all()
    serializer_class = PurchaseCreateSerializer
    lookup_field = "id"

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=True)
        if serializer.is_valid():
            previous_instance_amount = instance.amount
            previous_instance_status = instance.status
            serializer.save()
            instance.product.purchase_price = instance.price
            instance.product.save()

            customeractionlist = CustomerActionList.objects.create()

            if previous_instance_status == "G" and instance.status == "A":
                stock, created = Stock.objects.get_or_create(product=instance.product)
                # DƏYİŞDİ: FIFO partiyası kimi əlavə et
                stock.add_batch(instance.amount, instance.cost_price, instance.date, purchase_id=instance.id)
                instance.product.amount = stock.amount
                instance.product.save()

                ProductAction.objects.create(
                    product=instance.product,
                    date=instance.date,
                    incoming_product_number=instance.amount,
                    remaining_product_number=stock.amount,
                    action="Anbara əlavə edildi"
                )
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=instance.supplier,
                    product=instance.product,
                    date=instance.date,
                    product_price=instance.price * instance.amount,
                    action="Məhsul alışı icra edildi"
                )
            elif previous_instance_status == "A" and instance.status == "G":
                stock = Stock.objects.get(product=instance.product)
                # DƏYİŞDİ: bu partiyanı FIFO strukturundan sil
                stock.remove_batch_by_purchase_id(instance.id)
                instance.product.amount = stock.amount
                instance.product.save()
                ProductAction.objects.create(
                    product=instance.product,
                    date=instance.date,
                    remaining_product_number=stock.amount,
                    action="Anbardan silindi"
                )
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=instance.supplier,
                    product=instance.product,
                    date=instance.date,
                    product_price=instance.price * instance.amount,
                    action="Məhsul alışı ləğv edildi"
                )
            elif previous_instance_status == "A" and instance.status == "A":
                stock = Stock.objects.get(product=instance.product)
                # DƏYİŞDİ: köhnə partiyanı sil, yenisini instance-un cari amount/cost_price-ı ilə əlavə et
                stock.remove_batch_by_purchase_id(instance.id)
                stock.add_batch(instance.amount, instance.cost_price, instance.date, purchase_id=instance.id)
                instance.product.amount = stock.amount
                instance.product.save()
                ProductAction.objects.create(
                    product=instance.product,
                    date=instance.date,
                    incoming_product_number=instance.amount - previous_instance_amount,
                    remaining_product_number=stock.amount,
                    action="Anbara əlavə edildi"
                )
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=instance.supplier,
                    product=instance.product,
                    date=instance.date,
                    product_price=instance.price * (instance.amount - previous_instance_amount),
                    action="Məhsul alışı əlavə edildi"
                )

            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance.status == 'A':
            stock = instance.product.stock
            customeractionlist = CustomerActionList.objects.create()
            # DƏYİŞDİ: FIFO strukturundan bu partiyanı sil
            stock.remove_batch_by_purchase_id(instance.id)

            if stock.amount > 0:
                instance.product.amount = stock.amount
                instance.product.save()
                ProductAction.objects.create(
                    product=instance.product,
                    date=instance.date,
                    remaining_product_number=stock.amount,
                    action="Anbardan silindi"
                )
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=instance.supplier,
                    product=instance.product,
                    date=instance.date,
                    product_price=instance.price * instance.amount,
                    action="Məhsul alışı ləğv edildi"
                )
            else:
                stock.delete()
                instance.product.amount = 0
                instance.product.save()
                ProductAction.objects.create(
                    product=instance.product,
                    date=instance.date,
                    remaining_product_number=0,
                    action="Anbardan silindi"
                )
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=instance.supplier,
                    product=instance.product,
                    date=instance.date,
                    product_price=instance.price * instance.amount,
                    action="Məhsul alışı ləğv edildi"
                )
        return super().delete(request, *args, **kwargs)

class PurchaseListAPIView(ListAPIView):
    queryset = Purchase.objects.all()
    serializer_class = PurchaseSerializer
    pagination_class = CustomPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["product__name", "product__articles__name",  "product__category__name"]

from django.db.models import Max
class PurchaseListListAPIView(ListAPIView):
    def get_queryset(self):
        return PurchaseList.objects.annotate(
                date=Max("purchaselist_purchases__date")
            ).order_by("-date")
    serializer_class = PurchaseListSerializer
    pagination_class = CustomPagination
    filter_backends = [filters.SearchFilter, PurchaseDateFilterBackend]
    search_fields = ["purchaselist_purchases__supplier__username", "purchaselist_purchases__supplier__first_name", "purchaselist_purchases__supplier__last_name"]

class PurchaseListRetrieveAPIView(RetrieveAPIView):
    queryset = PurchaseList.objects.all()
    serializer_class = PurchaseListRetrieveSerializer
    lookup_field = "id"

class PurchaseListUpdateAPIView(UpdateAPIView):
    queryset = PurchaseList.objects.all()
    serializer_class = PurchaseListUpdateSerializer
    lookup_field = "id"

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(data=request.data, partial=True)
        if serializer.is_valid():
            supplier_id = serializer.validated_data.get("supplier_id")
            currency = serializer.validated_data.get("currency")
            p_status = serializer.validated_data.get("status")
            date = serializer.validated_data.get("date")
            purchases = instance.purchaselist_purchases.all()
            customeractionlist = CustomerActionList.objects.create()
            if supplier_id:
                supplier = get_object_or_404(CustomUser, id=supplier_id)
                for purchase in purchases:
                    purchase.supplier = supplier
                    purchase.save()
            if currency:
                instance.currency = currency
                instance.save()
            if p_status:
                for purchase in purchases:
                    if purchase.status == 'A' and p_status == 'G':
                        purchase.status = 'G'
                        purchase.save()
                        purchase.product.stock.amount = purchase.product.stock.amount - purchase.amount
                        if purchase.product.stock.amount > 0:
                            purchase.product.stock.save()
                            purchase.product.amount = purchase.product.stock.amount
                            purchase.product.save()
                        else:
                            purchase.product.stock.delete()
                            purchase.product.amount = 0
                            purchase.product.save()

                        # if customeractionlist.id is not None:

                        #     customeractionlist.delete() 

                        ProductAction.objects.create(
                            product = purchase.product,
                            date = purchase.date,
                            remaining_product_number = purchase.product.amount,
                            action = "Anbardan silindi"
                        )

                        CustomerAction.objects.create(
                            customeractionlist = customeractionlist,
                            customer = purchase.supplier,
                            product = purchase.product,
                            date = purchase.date,
                            product_price = purchase.price * purchase.amount,
                            action = "Məhsul alışı ləğv edildi"
                        )

                    elif purchase.status == 'G' and p_status == 'A':
                        purchase.status = 'A'
                        purchase.save()
                        stock, created = Stock.objects.get_or_create(
                            product = purchase.product
                        )
                        stock.amount = stock.amount + purchase.amount
                        stock.save()
                        purchase.product.amount = stock.amount
                        purchase.product.save()

                        ProductAction.objects.create(
                            product = purchase.product,
                            date = purchase.date,
                            incoming_product_number = purchase.amount,
                            remaining_product_number = purchase.product.amount,
                            action = "Anbara əlavə edildi"
                        )

                        CustomerAction.objects.create(
                            customeractionlist = customeractionlist,
                            customer = purchase.supplier,
                            product = purchase.product,
                            date = purchase.date,
                            product_price = purchase.price * purchase.amount,
                            action = "Məhsul alışı icra edildi"
                        )
            if date:
                purchases.update(date=date)
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
class PurchaseListDestroyAPIView(DestroyAPIView):
    queryset = PurchaseList.objects.all()
    serializer_class = PurchaseListDestroySerializer
    lookup_field = "id"

    def delete(self, request, *args, **kwargs):
        instance = self.get_object()
        purchases = instance.purchaselist_purchases.filter(status='A')
        customeractionlist = CustomerActionList.objects.create()

        for purchase in purchases:
            if hasattr(purchase.product, "stock"):
                purchase.product.stock.amount = purchase.product.stock.amount - purchase.amount
                if purchase.product.stock.amount > 0:
                    purchase.product.stock.save()
                    purchase.product.amount = purchase.product.stock.amount
                    purchase.product.save()

                    ProductAction.objects.create(
                        product = purchase.product,
                        date = timezone.now(),
                        remaining_product_number = purchase.product.stock.amount,
                        action = "Anbardan silindi"
                    )
                    CustomerAction.objects.create(
                        customeractionlist = customeractionlist,
                        customer = purchase.supplier,
                        product = purchase.product,
                        date = timezone.now(),
                        product_price = purchase.price * purchase.amount,
                        action = "Məhsul alışı ləğv edildi"
                    )

                else:
                    purchase.product.stock.delete()
                    purchase.product.amount = 0
                    purchase.product.save()

                    ProductAction.objects.create(
                        product = purchase.product,
                        date = timezone.now(),
                        remaining_product_number = 0,
                        action = "Anbardan silindi"
                    )
                    CustomerAction.objects.create(
                        customeractionlist = customeractionlist,
                        customer = purchase.supplier,
                        product = purchase.product,
                        date = timezone.now(),
                        product_price = purchase.price * purchase.amount,
                        action = "Məhsul alışı ləğv edildi"
                    )

        return super().delete(request, *args, **kwargs)

class BulkPurchaseAPIView(APIView):
    def post(self, request):
        serializer = BulkPurchaseSerializer(data=request.data)
        if serializer.is_valid():
            purchaselist_id = serializer.validated_data.get("purchaselist")
            supplier_id = serializer.validated_data.get("supplier")
            date = serializer.validated_data.get("date")
            p_status = serializer.validated_data.get("status")
            currency = serializer.validated_data.get("currency")
            products = serializer.validated_data.get("products")
            amounts = serializer.validated_data.get("amounts")
            purchase_prices = serializer.validated_data.get("purchase_prices")
            cost_prices = serializer.validated_data.get("cost_prices")
            prices = serializer.validated_data.get("prices")
            discount_prices = serializer.validated_data.get("discount_prices")

            supplier = get_object_or_404(CustomUser, id=supplier_id)
            customeractionlist = CustomerActionList.objects.create()

            if purchaselist_id:
                purchaselist = PurchaseList.objects.get(id=purchaselist_id)
                for i in range(len(products)):
                    product = get_object_or_404(Product, id=products[i])
                    purchase, created = Purchase.objects.get_or_create(
                        supplier=supplier,
                        product=product,
                        purchaselist=purchaselist
                    )
                    if created:
                        purchase.amount = amounts[i]
                        purchase.date = date
                        purchase.status = p_status
                        purchase.price = purchase_prices[i]
                        purchase.cost_price = cost_prices[i]
                        purchase.sale_price = prices[i]
                        purchase.discount_price = discount_prices[i]
                        purchase.save()

                        product.purchase_price = purchase_prices[i]
                        product.cost_price = cost_prices[i]
                        product.price = prices[i]
                        product.discount_price = discount_prices[i]
                        product.currency = currency
                        product.updated_at_purchase_time = timezone.now()
                        product.save()

                        if p_status == "A":
                            stock, created = Stock.objects.get_or_create(product=product)
                            # DƏYİŞDİ: FIFO partiyası kimi əlavə et
                            stock.add_batch(amounts[i], cost_prices[i], date, purchase_id=purchase.id)
                            product.amount = stock.amount
                            product.save()

                            ProductAction.objects.create(
                                product=product,
                                date=date,
                                incoming_product_number=amounts[i],
                                remaining_product_number=stock.amount,
                                action="Anbara əlavə edildi"
                            )
                            CustomerAction.objects.create(
                                customeractionlist=customeractionlist,
                                customer=supplier,
                                product=product,
                                date=date,
                                product_price=purchase_prices[i] * amounts[i],
                                action="Məhsul alışı icra edildi"
                            )
                        else:
                            if customeractionlist.id is not None:
                                customeractionlist.delete()
                    else:
                        old_p_amount = purchase.amount
                        purchase.amount = amounts[i]
                        purchase.date = date
                        purchase.status = p_status
                        purchase.price = purchase_prices[i]
                        purchase.cost_price = cost_prices[i]
                        purchase.sale_price = prices[i]
                        purchase.discount_price = discount_prices[i]
                        purchase.save()

                        product.purchase_price = purchase_prices[i]
                        product.cost_price = cost_prices[i]
                        product.price = prices[i]
                        product.discount_price = discount_prices[i]
                        product.currency = currency
                        product.updated_at_purchase_time = timezone.now()
                        product.save()

                        if p_status == "A":
                            stock, created = Stock.objects.get_or_create(product=product)
                            # DƏYİŞDİ: köhnə partiyanı sil, yenisini əlavə et (FIFO strukturu korlanmasın deyə)
                            stock.remove_batch_by_purchase_id(purchase.id)
                            stock.add_batch(amounts[i], cost_prices[i], date, purchase_id=purchase.id)
                            product.amount = stock.amount
                            product.save()

                            ProductAction.objects.create(
                                product=product,
                                date=date,
                                incoming_product_number=amounts[i] - old_p_amount,
                                remaining_product_number=stock.amount,
                                action="Anbara əlavə edildi"
                            )

                            CustomerAction.objects.create(
                                customeractionlist=customeractionlist,
                                customer=supplier,
                                product=product,
                                date=date,
                                product_price=purchase_prices[i] * (amounts[i] - old_p_amount),
                                action="Məhsul alışı icra edildi"
                            )
                        else:
                            if customeractionlist.id is not None:
                                customeractionlist.delete()

            else:
                purchaselist = PurchaseList.objects.create(currency=currency)
                for i in range(len(products)):
                    product = get_object_or_404(Product, id=products[i])
                    purchase = Purchase.objects.create(
                        supplier=supplier,
                        product=product,
                        purchaselist=purchaselist,
                        amount=amounts[i],
                        price=purchase_prices[i],
                        date=date,
                        status=p_status,
                        cost_price=cost_prices[i],
                        sale_price=prices[i],
                        discount_price=discount_prices[i],
                    )
                    product.purchase_price = purchase_prices[i]
                    product.cost_price = cost_prices[i]
                    product.price = prices[i]
                    product.discount_price = discount_prices[i]
                    product.currency = currency
                    product.updated_at_purchase_time = timezone.now()
                    product.save()

                    if p_status == "A":
                        stock, created = Stock.objects.get_or_create(product=product)
                        # DƏYİŞDİ: FIFO partiyası kimi əlavə et
                        stock.add_batch(amounts[i], cost_prices[i], date, purchase_id=purchase.id)
                        product.amount = stock.amount
                        product.save()

                        ProductAction.objects.create(
                            product=product,
                            date=date,
                            incoming_product_number=amounts[i],
                            remaining_product_number=stock.amount,
                            action="Anbara əlavə edildi"
                        )

                        CustomerAction.objects.create(
                            customeractionlist=customeractionlist,
                            customer=supplier,
                            product=product,
                            date=date,
                            product_price=purchase_prices[i] * amounts[i],
                            action="Məhsul alışı icra edildi"
                        )
                    else:
                        if customeractionlist.id is not None:
                            customeractionlist.delete()

            response_data = {
                "message": f"{len(products)} məhsul alışı icra edildi."
            }
            return Response(response_data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class StockListAPIView(ListAPIView):
    queryset = Stock.objects.all()
    serializer_class = StockSerializer
    pagination_class = CustomPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["product__name", "product__articles__name"]

class AddToStockAPIView(APIView):
    def post(self, request):
        serializer = AddToStockSerializer(data=request.data)

        if serializer.is_valid():
            item_ids = serializer.validated_data["item_ids"]
            items = Purchase.objects.filter(id__in=item_ids)

            customeractionlist = CustomerActionList.objects.create()

            for item in items:
                stock, created = Stock.objects.get_or_create(product=item.product)
                # DƏYİŞDİ: FIFO partiyası kimi əlavə et
                stock.add_batch(item.amount, item.cost_price, item.date, purchase_id=item.id)
                item.status = "A"
                item.save()
                item.product.amount = stock.amount
                item.product.save()

                ProductAction.objects.create(
                    product=item.product,
                    date=item.date,
                    incoming_product_number=item.amount,
                    remaining_product_number=stock.amount,
                    action="Anbara əlavə edildi"
                )

                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=item.supplier,
                    product=item.product,
                    date=item.date,
                    product_price=item.price * item.amount,
                    action="Məhsul alışı icra edildi"
                )

            response_data = {
                "message": f"{len(items)} məhsul anbara əlavə edildi."
            }
            return Response(response_data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)    
class StockRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    queryset = Stock.objects.all()
    serializer_class = StockUpdateSerializer
    lookup_field = "id"

# class ShortSaleListAPIView(ListAPIView):
#     queryset = Sale.objects.all()
#     serializer_class = ShortSaleSerializer
#     pagination_class = CustomPagination
#     filter_backends = [filters.SearchFilter]
#     search_fields = ["customer__username", "customer__first_name", "customer__last_name", "product__name", "product__store__name"]

from django.db.models import Value, CharField, Case, When, F,DecimalField
from django.db.models.functions import Concat,Coalesce
from decimal import Decimal

class ShortSaleListAPIView(ListAPIView):
    serializer_class = ShortSaleSerializer
    pagination_class = CustomPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["sale_text"]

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

    def get_queryset(self):
        # Müştəri adını birləşdir
        full_name = Concat(
            F("customer__first_name"), Value(" "), F("customer__last_name")
        )

        customer_name = Case(
            When(
                customer__first_name__isnull=False,
                customer__first_name__gt="",
                customer__last_name__isnull=False,
                customer__last_name__gt="",
                then=full_name
            ),
            default=F("customer__username"),
            output_field=CharField()
        )

        # Unit weight/length üçün yardımçı annotasiyalar
        unit_weight_value = Case(
            When(
                product__unit="piece",
                product__unit_weight__isnull=False,
                then=F("product__unit_weight")
            ),
            default=Value(1, output_field=DecimalField()),
            output_field=DecimalField()
        )

        unit_length_value = Case(
            When(
                product__unit="piece",
                product__unit_length__isnull=False,
                then=F("product__unit_length")
            ),
            default=Value(1, output_field=DecimalField()),
            output_field=DecimalField()
        )

        # Çarpanı hesabla (multiplier)
        multiplier = Case(
            # piece + unit_weight varsa
            When(
                product__unit="piece",
                product__unit_weight__isnull=False,
                then=F("product__unit_weight")
            ),
            # piece + unit_length varsa
            When(
                product__unit="piece",
                product__unit_length__isnull=False,
                then=F("product__unit_length")
            ),
            # piece (çəkisiz) - multiplier = 1
            When(
                product__unit="piece",
                then=Value(1, output_field=DecimalField())
            ),
            # kg - multiplier = 1
            When(
                product__unit="kg",
                then=Value(1, output_field=DecimalField())
            ),
            # metre - multiplier = 1
            When(
                product__unit="metre",
                then=Value(1, output_field=DecimalField())
            ),
            default=Value(1, output_field=DecimalField()),
            output_field=DecimalField()
        )

        # Effektiv qiymət: müştəri statusu "E" (endirim) və discount_price varsa -> discount_price
        effective_price = Case(
            When(
                customer__status="E",
                discount_price__isnull=False,
                discount_price__gt=0,
                then=F("discount_price")
            ),
            default=F("price"),
            output_field=DecimalField()
        )

        # Ümumi dəyər: multiplier * amount * effective_price (yalnız status="S" olduqda)
        total_value = Case(
            When(
                status="S",
                then=F("amount") * effective_price * multiplier
            ),
            default=Value(0, output_field=DecimalField()),
            output_field=DecimalField()
        )

        # Ümumi çəki/uzunluq: multiplier * amount
        total_measure = Case(
            When(
                status="S",
                then=F("amount") * multiplier
            ),
            default=Value(0, output_field=DecimalField()),
            output_field=DecimalField()
        )

        # Vahid göstəricisi
        unit_display = Case(
            When(
                product__unit="kg",
                then=Value("kq")
            ),
            When(
                product__unit="metre",
                then=Value("m")
            ),
            When(
                product__unit="piece",
                product__unit_weight__isnull=False,
                then=Concat(
                    Value("əd. ("),
                    F("product__unit_weight"),
                    Value(" kq/əd.)")
                )
            ),
            When(
                product__unit="piece",
                product__unit_length__isnull=False,
                then=Concat(
                    Value("əd. ("),
                    F("product__unit_length"),
                    Value(" m/əd.)")
                )
            ),
            When(
                product__unit="piece",
                then=Value("əd.")
            ),
            default=Value("-"),
            output_field=CharField()
        )

        # Sale text (axtarış üçün)
        sale_text = Concat(
            customer_name,
            Value(" - "),
            F("product__name"),
            Value(" - "),
            F("datetime"),
            Value(")"),
            output_field=CharField()
        )

        return (
            Sale.objects
            .select_related("customer", "product")
            .annotate(
                sale_text=sale_text,
                total_value=total_value,
                total_measure=total_measure,
                unit_display=unit_display
            )
            .order_by("-datetime")
        )

class SaleListAPIView(ListAPIView):
    queryset = Sale.objects.all()
    serializer_class = SaleSerializer

class SaleListListAPIView(ListAPIView):
    def get_queryset(self):
        return SaleList.objects.annotate(
                dt=Max("salelist_sales__datetime")
            ).order_by("-dt")
    serializer_class = SaleListSerializer
    pagination_class = CustomPagination
    filter_backends = [filters.SearchFilter, TotalDebtFilterBackend, SaleDateFilterBackend]
    search_fields = ["salelist_sales__seller__username", "salelist_sales__seller__first_name", "salelist_sales__seller__last_name", "salelist_sales__customer__username", "salelist_sales__customer__first_name", "salelist_sales__customer__last_name", "salelist_sales__status"]

class SaleListRetrieveAPIView(RetrieveAPIView):
    queryset = SaleList.objects.all()
    serializer_class = SaleListRetrieveSerializer
    lookup_field = "id"

class SaleListUpdateAPIView(UpdateAPIView):
    queryset = SaleList.objects.all()
    serializer_class = SaleListUpdateSerializer
    lookup_field = "id"

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(data=request.data, partial=True)

        if serializer.is_valid():
            customer_id = serializer.validated_data.get("customer_id")
            s_status = serializer.validated_data.get("status")
            dt = serializer.validated_data.get("dt")
            customeractionlist = CustomerActionList.objects.create()

            sales = instance.salelist_sales.all()
            if customer_id:
                customer = get_object_or_404(CustomUser, id=customer_id)
                for sale in sales:
                    sale.customer = customer
                    sale.save()

            if s_status:
                for sale in sales:
                    if sale.status == "S" and s_status == "G":
                        # DÜZƏLİŞ: manual amount əvəzinə əsl partiyaları
                        # öz orijinal qiymətləri ilə batches-ə geri qaytar
                        if hasattr(sale.product, "stock"):
                            stock = sale.product.stock
                            return_consumed_batches_to_stock(stock, sale.consumed_batches)
                            sale.consumed_batches = []
                            sale.status = "G"
                            sale.save(update_fields=["status", "consumed_batches"])
                            sale.product.amount = stock.amount
                        else:
                            sale.status = "G"
                            sale.save()

                        ProductAction.objects.create(
                            product = sale.product,
                            customer = sale.customer,
                            date = dt,
                            remaining_product_number = sale.product.amount,
                            action = "Anbara əlavə edildi"
                        )
                        CustomerAction.objects.create(
                            customeractionlist = customeractionlist,
                            customer = sale.customer,
                            product = sale.product,
                            date = dt,
                            product_price = sale.price * sale.amount,
                            action = "Məhsul satışı ləğv edildi"
                        )

                    elif sale.status == "G" and s_status == "S":
                        if not hasattr(sale.product, "stock"):
                            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

                        stock = sale.product.stock
                        if stock.amount < sale.amount:
                            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

                        # DÜZƏLİŞ: FIFO ilə çıxar, consumed_batches və cost_price-i qeyd et
                        fifo_cost, consumed = get_fifo_cost_and_consume(stock, sale.amount)
                        sale.cost_price = fifo_cost
                        sale.consumed_batches = consumed
                        sale.status = "S"
                        sale.save(update_fields=["status", "cost_price", "consumed_batches"])
                        sale.product.amount = stock.amount

                        ProductAction.objects.create(
                            product = sale.product,
                            customer = sale.customer,
                            date = dt,
                            sold_product_number = sale.amount,
                            remaining_product_number = sale.product.amount,
                            action = "Məhsul satıldı"
                        )
                        CustomerAction.objects.create(
                            customeractionlist = customeractionlist,
                            customer = sale.customer,
                            product = sale.product,
                            date = dt,
                            product_price = sale.price * sale.amount,
                            action = "Məhsul satışı icra edildi"
                        )

                    sale.product.save()

            if dt:
                sales.update(datetime=dt)
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)                
    
class SaleListDestroyAPIView(DestroyAPIView):
    queryset = SaleList.objects.all()
    serializer_class = SaleListDestroySerializer
    lookup_field = "id"

    def delete(self, request, *args, **kwargs):
        instance = self.get_object()
        sales = instance.salelist_sales.filter(status='S')
        customeractionlist = CustomerActionList.objects.create()

        for sale in sales:
            if hasattr(sale.product, "stock"):
                # DƏYİŞDİ: manual amount artırmaq yerinə, əsl partiyaları öz qiymətləri ilə geri qaytar
                return_consumed_batches_to_stock(sale.product.stock, sale.consumed_batches)
                sale.consumed_batches = []
                sale.save(update_fields=["consumed_batches"])
                sale.product.amount = sale.product.stock.amount
                sale.product.save()

                ProductAction.objects.create(
                    product = sale.product,
                    date = timezone.now(),
                    remaining_product_number = sale.product.stock.amount,
                    action = "Anbara əlavə edildi"
                )
                CustomerAction.objects.create(
                    customeractionlist = customeractionlist,
                    customer = sale.customer,
                    product = sale.product,
                    date = timezone.now(),
                    product_price = sale.price * sale.amount,
                    action = "Məhsul satışı ləğv edildi"
                )

        return super().delete(request, *args, **kwargs)

class SaleCreateAPIView(CreateAPIView):
    queryset = Sale.objects.all()
    serializer_class = SaleCreateSerializer

    def create(self, request, *args, **kwargs):
        sale_data = {
            "seller": request.user.id,
            "product": request.data.get("product"),
            "customer": request.data.get("customer"),
            "amount": request.data.get("amount"),
            "datetime": request.data.get("datetime"),
            "price": request.data.get("price"),
            "discount_price": request.data.get("discount_price"),
            "status": request.data.get("status")
        }
        serializer = self.get_serializer(data=sale_data)
        if serializer.is_valid():
            sale = serializer.save()
            product = Product.objects.get(id=sale_data["product"])

            if sale.status == "S" and hasattr(product, "stock"):
                # DƏYİŞDİ: FIFO ilə maya dəyərini hesablayıb Sale.cost_price-ə yazırıq,
                # istifadə olunan partiyaları da consumed_batches-də saxlayırıq
                fifo_cost, consumed = get_fifo_cost_and_consume(product.stock, Decimal(str(sale_data["amount"])))
                sale.cost_price = fifo_cost
                sale.consumed_batches = consumed
                sale.save(update_fields=["cost_price", "consumed_batches"])
                product.amount = product.stock.amount
                product.save()

            customer = CustomUser.objects.get(id=sale_data["customer"])
            dt = sale_data["datetime"].split("T")[0]
            dt_data = dt.split("-")

            effective_price = get_effective_price(
                customer,
                sale_data["price"],
                sale_data.get("discount_price")
            )

            ProductAction.objects.create(
                product=product,
                customer=customer,
                date=datetime.date(year=int(dt_data[0]), month=int(dt_data[1]), day=int(int(dt_data[2]))),
                sold_product_number=sale_data["amount"],
                remaining_product_number=product.amount
            )
            CustomerAction.objects.create(
                customer=customer,
                product=product,
                date=datetime.date(year=int(dt_data[0]), month=int(dt_data[1]), day=int(int(dt_data[2]))),
                product_price=effective_price * Decimal(str(sale_data["amount"]))
            )
            response_data = {"message": "Satış edildi."}
            return Response(response_data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)    
class SaleRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    queryset = Sale.objects.all()
    serializer_class = SaleCreateSerializer
    lookup_field = "id"

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=True)
        if serializer.is_valid():
            previous_instance_amount = instance.amount
            previous_instance_status = instance.status
            previous_consumed_batches = instance.consumed_batches  # DƏYİŞDİ: ortalama əvəzinə əsl partiyalar
            serializer.save()

            customeractionlist = CustomerActionList.objects.create()

            if previous_instance_status == "G" and instance.status == "S":
                if hasattr(instance.product, "stock"):
                    fifo_cost, consumed = get_fifo_cost_and_consume(instance.product.stock, instance.amount)
                    instance.cost_price = fifo_cost
                    instance.consumed_batches = consumed
                    instance.save(update_fields=["cost_price", "consumed_batches"])
                    instance.product.amount = instance.product.stock.amount
                instance.product.save()

                effective_price = get_effective_price(instance.customer, instance.price, instance.discount_price)

                ProductAction.objects.create(
                    product=instance.product,
                    customer=instance.customer,
                    date=instance.datetime.date(),
                    sold_product_number=instance.amount,
                    remaining_product_number=instance.product.amount,
                    action="Məhsul satıldı"
                )
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=instance.customer,
                    product=instance.product,
                    date=instance.datetime.date(),
                    product_price=effective_price * instance.amount,
                    action="Məhsul satışı icra edildi"
                )
            elif previous_instance_status == "S" and instance.status == "G":
                if hasattr(instance.product, "stock"):
                    # DƏYİŞDİ: ortalama qiymət yox, əsl istifadə olunmuş partiyaları öz qiymətləri ilə geri qaytar
                    return_consumed_batches_to_stock(instance.product.stock, previous_consumed_batches)
                    instance.consumed_batches = []
                    instance.save(update_fields=["consumed_batches"])
                    instance.product.amount = instance.product.stock.amount
                instance.product.save()

                effective_price = get_effective_price(instance.customer, instance.price, instance.discount_price)

                ProductAction.objects.create(
                    product=instance.product,
                    customer=instance.customer,
                    date=instance.datetime.date(),
                    remaining_product_number=instance.product.amount,
                    action="Anbara əlavə edildi"
                )
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=instance.customer,
                    product=instance.product,
                    date=instance.datetime.date(),
                    product_price=effective_price * instance.amount,
                    action="Məhsul satışı ləğv edildi"
                )
            elif previous_instance_status == "S" and instance.status == "S":
                if hasattr(instance.product, "stock"):
                    # DƏYİŞDİ: əvvəlcə əsl partiyaları öz qiymətləri ilə geri qaytar, sonra yeni miqdarı FIFO ilə çıxar
                    return_consumed_batches_to_stock(instance.product.stock, previous_consumed_batches)
                    fifo_cost, consumed = get_fifo_cost_and_consume(instance.product.stock, instance.amount)
                    instance.cost_price = fifo_cost
                    instance.consumed_batches = consumed
                    instance.save(update_fields=["cost_price", "consumed_batches"])
                    instance.product.amount = instance.product.stock.amount
                instance.product.save()

                effective_price = get_effective_price(instance.customer, instance.price, instance.discount_price)

                ProductAction.objects.create(
                    product=instance.product,
                    customer=instance.customer,
                    date=instance.datetime.date(),
                    sold_product_number=instance.amount - previous_instance_amount,
                    remaining_product_number=instance.product.amount,
                    action="Məhsul satıldı"
                )
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=instance.customer,
                    product=instance.product,
                    date=instance.datetime.date(),
                    product_price=effective_price * instance.amount,
                    action="Məhsul satışı icra edildi"
                )
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance.status == 'S':
            customeractionlist = CustomerActionList.objects.create()
            # DƏYİŞDİ: ortalama qiymət yox, əsl istifadə olunmuş partiyaları öz qiymətləri ilə geri qaytar
            return_consumed_batches_to_stock(instance.product.stock, instance.consumed_batches)
            instance.product.amount = instance.product.stock.amount
            instance.product.save()
            ProductAction.objects.create(
                product=instance.product,
                date=instance.datetime.date(),
                remaining_product_number=instance.product.stock.amount,
                action="Anbara əlavə edildi"
            )
            CustomerAction.objects.create(
                customeractionlist=customeractionlist,
                customer=instance.customer,
                product=instance.product,
                date=instance.datetime.date(),
                product_price=instance.price * instance.amount,
                action="Məhsul satışı ləğv edildi"
            )

        return super().delete(request, *args, **kwargs)    
class BulkSaleAPIView(APIView):
    def post(self, request):
        serializer = BulkSaleSerializer(data=request.data)
        if serializer.is_valid():
            salelist_id = serializer.validated_data.get("salelist")
            customer_id = serializer.validated_data["customer"]
            products_id = serializer.validated_data["products"]
            prices = serializer.validated_data["prices"]
            discount_prices = serializer.validated_data.get("discount_prices", [])
            amounts = serializer.validated_data["amounts"]
            datetimes = serializer.validated_data["datetimes"]
            statuses = serializer.validated_data["statuses"]

            seller = request.user
            customer = CustomUser.objects.get(id=customer_id)
            customeractionlist = CustomerActionList.objects.create()

            # sale.price = prices[i]
            # sale.discount_price = discount_prices[i] if i < len(discount_prices) else None  # YENİ
            # sale.datetime = datetimes[i]
            # sale.status = statuses[i]
            # sale.save()

            if salelist_id:
                salelist = SaleList.objects.get(id=salelist_id)
                for i in range(len(products_id)):
                    product = get_object_or_404(Product, id=products_id[i])
                    sale, created = Sale.objects.get_or_create(
                        customer=customer,
                        salelist=salelist,
                        product=product,
                    )
                    if created:
                        sale.seller = request.user
                        sale.status = statuses[i]
                        sale.amount = amounts[i]
                        sale.datetime = datetimes[i]
                        sale.price = prices[i]
                        sale.discount_price = discount_prices[i] if i < len(discount_prices) else None
                        sale.save()
                        if sale.status == "S" and hasattr(product, "stock"):
                            # DƏYİŞDİ: FIFO ilə maya dəyərini hesabla, istifadə olunan partiyaları saxla
                            fifo_cost, consumed = get_fifo_cost_and_consume(product.stock, sale.amount)
                            sale.cost_price = fifo_cost
                            sale.consumed_batches = consumed
                            sale.save(update_fields=["cost_price", "consumed_batches"])
                            product.amount = product.stock.amount
                            product.save()

                            effective_price = get_effective_price(customer, sale.price, sale.discount_price)

                            ProductAction.objects.create(
                                product=product,
                                customer=customer,
                                date=datetimes[i].date(),
                                sold_product_number=amounts[i],
                                remaining_product_number=product.amount,
                                action="Məhsul satıldı"
                            )
                            CustomerAction.objects.create(
                                customeractionlist=customeractionlist,
                                customer=customer,
                                product=product,
                                date=datetimes[i].date(),
                                product_price=effective_price * amounts[i],
                                action="Məhsul satışı icra edildi"
                            )
                        else:
                            if customeractionlist.id is not None:
                                customeractionlist.delete()
                    else:
                        old_sale_status = sale.status
                        old_sale_amount = sale.amount
                        old_sale_consumed_batches = sale.consumed_batches  # DƏYİŞDİ: ortalama əvəzinə əsl partiyalar
                        sale.amount = amounts[i]
                        sale.status = statuses[i]
                        sale.datetime = datetimes[i]
                        sale.price = prices[i]
                        sale.discount_price = discount_prices[i] if i < len(discount_prices) else None
                        sale.save()

                        effective_price = get_effective_price(customer, sale.price, sale.discount_price)

                        if old_sale_status == "S" and sale.status == "G":
                            if hasattr(product, "stock"):
                                # DƏYİŞDİ: əsl istifadə olunmuş partiyaları öz qiymətləri ilə geri qaytar
                                return_consumed_batches_to_stock(product.stock, old_sale_consumed_batches)
                                sale.consumed_batches = []
                                sale.save(update_fields=["consumed_batches"])
                                product.amount = product.stock.amount
                                product.save()

                            if customeractionlist.id is not None:
                                customeractionlist.delete()

                            ProductAction.objects.create(
                                product=product,
                                customer=customer,
                                date=datetimes[i].date(),
                                remaining_product_number=product.amount,
                                action="Anbara əlavə edildi"
                            )
                            CustomerAction.objects.create(
                                customeractionlist=customeractionlist,
                                customer=customer,
                                product=product,
                                date=datetimes[i].date(),
                                product_price=effective_price * amounts[i],
                                action="Məhsul satışı ləğv edildi"
                            )

                        elif old_sale_status == "G" and sale.status == "S":
                            if hasattr(product, "stock"):
                                fifo_cost, consumed = get_fifo_cost_and_consume(product.stock, sale.amount)
                                sale.cost_price = fifo_cost
                                sale.consumed_batches = consumed
                                sale.save(update_fields=["cost_price", "consumed_batches"])
                                product.amount = product.stock.amount
                                product.save()

                            ProductAction.objects.create(
                                product=product,
                                customer=customer,
                                date=datetimes[i].date(),
                                sold_product_number=amounts[i],
                                remaining_product_number=product.amount,
                                action="Məhsul satıldı"
                            )
                            CustomerAction.objects.create(
                                customeractionlist=customeractionlist,
                                customer=customer,
                                product=product,
                                date=datetimes[i].date(),
                                product_price=effective_price * amounts[i],
                                action="Məhsul satışı icra edildi"
                            )
                        elif old_sale_status == "S" and sale.status == "S":
                            if hasattr(product, "stock"):
                                # DƏYİŞDİ: əvvəlcə əsl partiyaları geri qaytar, sonra yenidən FIFO ilə çıxar
                                return_consumed_batches_to_stock(product.stock, old_sale_consumed_batches)
                                fifo_cost, consumed = get_fifo_cost_and_consume(product.stock, sale.amount)
                                sale.cost_price = fifo_cost
                                sale.consumed_batches = consumed
                                sale.save(update_fields=["cost_price", "consumed_batches"])
                                product.amount = product.stock.amount
                                product.save()

                            ProductAction.objects.create(
                                product=product,
                                customer=customer,
                                date=datetimes[i].date(),
                                sold_product_number=amounts[i] - old_sale_amount,
                                remaining_product_number=product.amount,
                                action="Məhsul satıldı"
                            )
                            CustomerAction.objects.create(
                                customeractionlist=customeractionlist,
                                customer=customer,
                                product=product,
                                date=datetimes[i].date(),
                                product_price=effective_price * (amounts[i] - old_sale_amount),
                                action="Məhsul satışı icra edildi"
                            )

                    print("Saved value:", sale.datetime, sale.datetime.tzinfo)
            else:
                salelist = SaleList.objects.create()
                for i in range(len(products_id)):
                    product = get_object_or_404(Product, id=products_id[i])
                    sale = Sale.objects.create(
                        seller=seller,
                        customer=customer,
                        salelist=salelist,
                        product=product,
                        amount=amounts[i],
                        datetime=datetimes[i],
                        price=prices[i],
                        discount_price=discount_prices[i] if i < len(discount_prices) else None,
                        status=statuses[i]
                    )
                    if sale.status == "S" and hasattr(product, "stock"):
                        # DƏYİŞDİ: FIFO ilə maya dəyərini hesabla, istifadə olunan partiyaları saxla
                        fifo_cost, consumed = get_fifo_cost_and_consume(product.stock, sale.amount)
                        sale.cost_price = fifo_cost
                        sale.consumed_batches = consumed
                        sale.save(update_fields=["cost_price", "consumed_batches"])
                        product.amount = product.stock.amount
                        product.save()

                        effective_price = get_effective_price(customer, sale.price, sale.discount_price)

                        ProductAction.objects.create(
                            product=product,
                            customer=customer,
                            date=datetimes[i].date(),
                            sold_product_number=amounts[i],
                            remaining_product_number=product.amount,
                            action="Məhsul satıldı"
                        )
                        CustomerAction.objects.create(
                            customeractionlist=customeractionlist,
                            customer=customer,
                            product=product,
                            date=datetimes[i].date(),
                            product_price=effective_price * amounts[i],
                            action="Məhsul satışı icra edildi"
                        )
                    else:
                        if customeractionlist.id is not None:
                            customeractionlist.delete()

            response_data = {
                "message": f"Seçilmiş məhsullar '{customer}' müştəriyə satıldı."
            }
            return Response(response_data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)    
class PaymentListAPIView(ListAPIView):
    queryset = Payment.objects.all()
    serializer_class = PaymentSerializer
    pagination_class = CustomPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["customer__username", "customer__first_name", "customer__last_name"]
    def list(self, request, *args, **kwargs):
        # Bütün ödənişləri əldə edirik (filter tətbiq olunarsa o da daxil)
        queryset = self.filter_queryset(self.get_queryset())
        
        # Ümumi məbləği hesablayırıq
        total_amount = sum(payment.amount for payment in queryset)
        
        # Pagination tətbiq edirik
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            # Pagination response-u alırıq
            response = self.get_paginated_response(serializer.data)
            # Pagination response-un data hissəsinə total_amount əlavə edirik
            response.data['total_amount'] = total_amount
            return response
        
        # Əgər pagination yoxdursa (nadir hal)
        serializer = self.get_serializer(queryset, many=True)
        return Response({
            'results': serializer.data,
            'total_amount': total_amount
        }, status=status.HTTP_200_OK)
# class PaymentCreateAPIView(CreateAPIView):
#     queryset = Payment.objects.all()
#     serializer_class = PaymentCreateSerializer

#     def create(self, request, *args, **kwargs):
#         payment_data = {
#             "customer": request.data.get("customer"),
#             "datetime": request.data.get("datetime"),
#             "amount": request.data.get("amount")
#         }
#         serializer = self.get_serializer(data=payment_data)
#         if serializer.is_valid():
#             serializer.save()
#             customer = CustomUser.objects.get(id=payment_data["customer"])
#             # customer_debt = sum([sale.price * sale.amount for sale in customer.customer_sales.all()])
#             previous_input_amounts = [action.payment_amount if action.payment_amount else 0 for action in customer.customer_actions.filter(action="Kassaya giriş")]
#             previous_output_amounts = [action.payment_amount if action.payment_amount else 0 for action in customer.customer_actions.filter(action="Kassa girişi ləğv edildi")]
#             previous_total_amount = 0 if not previous_input_amounts else sum(previous_input_amounts, start=0) - sum(previous_output_amounts, 0)
#             c_purchases = Purchase.objects.filter(supplier=customer, status="A", purchaselist__currency="M")
#             c_sales = Sale.objects.filter(customer=customer, status="S")
#             c_payments = Payment.objects.filter(customer=customer)
#             c_supplierpayments = SupplierPayment.objects.filter(supplier=customer)

#             total_c_sale = sum(sale.price * sale.amount for sale in c_sales)
#             total_c_payments = sum(payment.amount for payment in c_payments)
#             total_c_purchases = sum(purchase.price * purchase.amount for purchase in c_purchases)
#             total_c_supplierpayments = sum(supplierpayment.amount for supplierpayment in c_supplierpayments)

#             total_c_debt = total_c_sale - total_c_payments - total_c_purchases + total_c_supplierpayments
#             dt = payment_data["datetime"].split("T")[0]
#             dt_data = dt.split("-")

#             customeractionlist = CustomerActionList.objects.create()

#             CustomerAction.objects.create(
#                 customeractionlist = customeractionlist,
#                 customer = customer,
#                 date = datetime.date(year=int(dt_data[0]), month=int(dt_data[1]), day=int(int(dt_data[2]))),
#                 payment_amount = payment_data["amount"],
#                 total_amount = previous_total_amount + float(payment_data["amount"]),
#                 remaining_amount = total_c_debt,
#                 action = "Kassaya giriş"
#             )

#             response_data = {
#                 "message": "Ödəniş əlavə olundu."
#             }
#             return Response(response_data, status=status.HTTP_201_CREATED)
#         return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
class PaymentCreateAPIView(CreateAPIView):
    queryset = Payment.objects.all()
    serializer_class = PaymentCreateSerializer

    def create(self, request, *args, **kwargs):
        payment_data = {
            "customer": request.data.get("customer"),
            "datetime": request.data.get("datetime"),
            "amount": request.data.get("amount")
        }
        serializer = self.get_serializer(data=payment_data)
        if serializer.is_valid():
            serializer.save()
            customer = CustomUser.objects.get(id=payment_data["customer"])
            
            # amount-i Decimal-ə çevirin
            amount = Decimal(str(payment_data["amount"]))
            
            previous_input_amounts = [action.payment_amount if action.payment_amount else Decimal('0.00') for action in customer.customer_actions.filter(action="Kassaya giriş")]
            previous_output_amounts = [action.payment_amount if action.payment_amount else Decimal('0.00') for action in customer.customer_actions.filter(action="Kassa girişi ləğv edildi")]
            previous_total_amount = Decimal('0.00') if not previous_input_amounts else sum(previous_input_amounts, Decimal('0.00')) - sum(previous_output_amounts, Decimal('0.00'))
            
            c_purchases = Purchase.objects.filter(supplier=customer, status="A", purchaselist__currency="M")
            c_sales = Sale.objects.filter(customer=customer, status="S")
            c_payments = Payment.objects.filter(customer=customer)
            c_supplierpayments = SupplierPayment.objects.filter(supplier=customer)

            total_c_sale = Decimal('0.00')
            for sale in c_sales:
                total_c_sale += sale.price * sale.amount
            
            total_c_payments = Decimal('0.00')
            for payment in c_payments:
                total_c_payments += payment.amount
            
            total_c_purchases = Decimal('0.00')
            for purchase in c_purchases:
                total_c_purchases += purchase.price * purchase.amount
            
            total_c_supplierpayments = Decimal('0.00')
            for supplierpayment in c_supplierpayments:
                total_c_supplierpayments += supplierpayment.amount

            total_c_debt = total_c_sale - total_c_payments - total_c_purchases + total_c_supplierpayments
            
            # DÜZƏLİŞ: datetime-dən tarix çıxarılması
            dt = datetime.fromisoformat(payment_data["datetime"])
            
            customeractionlist = CustomerActionList.objects.create()

            CustomerAction.objects.create(
                customeractionlist=customeractionlist,
                customer=customer,
                date=dt.date(),  # DÜZƏLİŞ
                payment_amount=amount,
                total_amount=previous_total_amount + amount,
                remaining_amount=total_c_debt,
                action="Kassaya giriş"
            )

            response_data = {
                "message": "Ödəniş əlavə olundu."
            }
            return Response(response_data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
# class PaymentRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
#     queryset = Payment.objects.all()
#     serializer_class = PaymentCreateSerializer
#     lookup_field = "id"

#     def update(self, request, *args, **kwargs):
#         instance = self.get_object()
#         serializer = self.get_serializer(instance, data=request.data, partial=True)
#         if serializer.is_valid():
#             old_customer = instance.customer
#             old_amount = instance.amount
#             serializer.save()
#             customer = serializer.validated_data.get("customer")
#             amount = serializer.validated_data.get("amount")

#             dt = serializer.validated_data["datetime"].date()

#             previous_input_amounts = [action.payment_amount if action.payment_amount else 0 for action in customer.customer_actions.filter(action="Kassaya giriş")]
#             previous_output_amounts = [action.payment_amount if action.payment_amount else 0 for action in customer.customer_actions.filter(action="Kassa girişi ləğv edildi")]
#             previous_total_amount = 0 if not previous_input_amounts else sum(previous_input_amounts, start=0) - sum(previous_output_amounts, 0)
#             c_purchases = Purchase.objects.filter(supplier=customer, status="A", purchaselist__currency="M")
#             c_sales = Sale.objects.filter(customer=customer, status="S")
#             c_payments = Payment.objects.filter(customer=customer)
#             c_supplierpayments = SupplierPayment.objects.filter(supplier=customer)

#             total_c_sale = sum(sale.price * sale.amount for sale in c_sales)
#             total_c_payments = sum(payment.amount for payment in c_payments)
#             total_c_purchases = sum(purchase.price * purchase.amount for purchase in c_purchases)
#             total_c_supplierpayments = sum(supplierpayment.amount for supplierpayment in c_supplierpayments)

#             total_c_debt = total_c_sale - total_c_payments - total_c_purchases + total_c_supplierpayments

#             if customer != old_customer:
#                 customeractionlist = CustomerActionList.objects.create()
#                 CustomerAction.objects.create(
#                     customeractionlist = customeractionlist,
#                     customer = old_customer,
#                     date = dt,
#                     payment_amount = old_amount,
#                     total_amount = previous_total_amount + float(amount),
#                     remaining_amount = total_c_debt,
#                     action = "Kassa girişi ləğv edildi"
#                 )
#                 customeractionlist = CustomerActionList.objects.create()
#                 CustomerAction.objects.create(
#                     customeractionlist = customeractionlist,
#                     customer = customer,
#                     date = dt,
#                     payment_amount = amount,
#                     total_amount = previous_total_amount + float(amount),
#                     remaining_amount = total_c_debt,
#                     action = "Kassaya giriş"
#                 )
#             else:
#                 customeractionlist = CustomerActionList.objects.create()
#                 CustomerAction.objects.create(
#                     customeractionlist = customeractionlist,
#                     customer = customer,
#                     date = dt,
#                     payment_amount = amount - old_amount,
#                     total_amount = previous_total_amount + float(amount-old_amount),
#                     remaining_amount = total_c_debt,
#                     action = "Kassaya giriş"
#                 )
#             return Response(serializer.data, status=status.HTTP_200_OK)
#         return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
#     def delete(self, request, *args, **kwargs):
#         instance = self.get_object()
#         customeractionlist = CustomerActionList.objects.create()

#         customer = instance.customer

#         previous_input_amounts = [action.payment_amount if action.payment_amount else 0 for action in customer.customer_actions.filter(action="Kassaya giriş")]
#         previous_output_amounts = [action.payment_amount if action.payment_amount else 0 for action in customer.customer_actions.filter(action="Kassa girişi ləğv edildi")]
#         previous_total_amount = 0 if not previous_input_amounts else sum(previous_input_amounts, start=0) - sum(previous_output_amounts, 0)
#         c_purchases = Purchase.objects.filter(supplier=customer, status="A", purchaselist__currency="M")
#         c_sales = Sale.objects.filter(customer=customer, status="S")
#         c_payments = Payment.objects.filter(customer=customer)
#         c_supplierpayments = SupplierPayment.objects.filter(supplier=customer)

#         total_c_sale = sum(sale.price * sale.amount for sale in c_sales)
#         total_c_payments = sum(payment.amount for payment in c_payments)
#         total_c_purchases = sum(purchase.price * purchase.amount for purchase in c_purchases)
#         total_c_supplierpayments = sum(supplierpayment.amount for supplierpayment in c_supplierpayments)

#         total_c_debt = total_c_sale - total_c_payments - total_c_purchases + total_c_supplierpayments
        
#         CustomerAction.objects.create(
#             customeractionlist = customeractionlist,
#             customer = customer,
#             date = timezone.now(),
#             payment_amount = instance.amount,
#             total_amount = previous_total_amount - instance.amount,
#             remaining_amount = total_c_debt + instance.amount,
#             action = "Kassa girişi ləğv edildi"
#         )
#         return super().delete(request, *args, **kwargs)

class PaymentRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    queryset = Payment.objects.all()
    serializer_class = PaymentCreateSerializer
    lookup_field = "id"

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=True)
        if serializer.is_valid():
            old_customer = instance.customer
            old_amount = instance.amount
            serializer.save()
            customer = serializer.validated_data.get("customer")
            amount = serializer.validated_data.get("amount")
            
            # amount Decimal-dir, amma əgər stringdirsə çevirin
            if isinstance(amount, str):
                amount = Decimal(amount)

            dt = serializer.validated_data["datetime"].date()

            previous_input_amounts = [action.payment_amount if action.payment_amount else Decimal('0.00') for action in customer.customer_actions.filter(action="Kassaya giriş")]
            previous_output_amounts = [action.payment_amount if action.payment_amount else Decimal('0.00') for action in customer.customer_actions.filter(action="Kassa girişi ləğv edildi")]
            previous_total_amount = Decimal('0.00') if not previous_input_amounts else sum(previous_input_amounts, Decimal('0.00')) - sum(previous_output_amounts, Decimal('0.00'))
            
            c_purchases = Purchase.objects.filter(supplier=customer, status="A", purchaselist__currency="M")
            c_sales = Sale.objects.filter(customer=customer, status="S")
            c_payments = Payment.objects.filter(customer=customer)
            c_supplierpayments = SupplierPayment.objects.filter(supplier=customer)

            total_c_sale = Decimal('0.00')
            for sale in c_sales:
                total_c_sale += sale.price * sale.amount
            
            total_c_payments = Decimal('0.00')
            for payment in c_payments:
                total_c_payments += payment.amount
            
            total_c_purchases = Decimal('0.00')
            for purchase in c_purchases:
                total_c_purchases += purchase.price * purchase.amount
            
            total_c_supplierpayments = Decimal('0.00')
            for supplierpayment in c_supplierpayments:
                total_c_supplierpayments += supplierpayment.amount

            total_c_debt = total_c_sale - total_c_payments - total_c_purchases + total_c_supplierpayments

            if customer != old_customer:
                customeractionlist = CustomerActionList.objects.create()
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=old_customer,
                    date=dt,
                    payment_amount=old_amount,
                    total_amount=previous_total_amount + amount,
                    remaining_amount=total_c_debt,
                    action="Kassa girişi ləğv edildi"
                )
                customeractionlist = CustomerActionList.objects.create()
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=customer,
                    date=dt,
                    payment_amount=amount,
                    total_amount=previous_total_amount + amount,
                    remaining_amount=total_c_debt,
                    action="Kassaya giriş"
                )
            else:
                customeractionlist = CustomerActionList.objects.create()
                CustomerAction.objects.create(
                    customeractionlist=customeractionlist,
                    customer=customer,
                    date=dt,
                    payment_amount=amount - old_amount,
                    total_amount=previous_total_amount + (amount - old_amount),
                    remaining_amount=total_c_debt,
                    action="Kassaya giriş"
                )
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, *args, **kwargs):
        instance = self.get_object()
        customeractionlist = CustomerActionList.objects.create()

        customer = instance.customer

        previous_input_amounts = [action.payment_amount if action.payment_amount else Decimal('0.00') for action in customer.customer_actions.filter(action="Kassaya giriş")]
        previous_output_amounts = [action.payment_amount if action.payment_amount else Decimal('0.00') for action in customer.customer_actions.filter(action="Kassa girişi ləğv edildi")]
        previous_total_amount = Decimal('0.00') if not previous_input_amounts else sum(previous_input_amounts, Decimal('0.00')) - sum(previous_output_amounts, Decimal('0.00'))
        
        c_purchases = Purchase.objects.filter(supplier=customer, status="A", purchaselist__currency="M")
        c_sales = Sale.objects.filter(customer=customer, status="S")
        c_payments = Payment.objects.filter(customer=customer)
        c_supplierpayments = SupplierPayment.objects.filter(supplier=customer)

        total_c_sale = Decimal('0.00')
        for sale in c_sales:
            total_c_sale += sale.price * sale.amount
        
        total_c_payments = Decimal('0.00')
        for payment in c_payments:
            total_c_payments += payment.amount
        
        total_c_purchases = Decimal('0.00')
        for purchase in c_purchases:
            total_c_purchases += purchase.price * purchase.amount
        
        total_c_supplierpayments = Decimal('0.00')
        for supplierpayment in c_supplierpayments:
            total_c_supplierpayments += supplierpayment.amount

        total_c_debt = total_c_sale - total_c_payments - total_c_purchases + total_c_supplierpayments
        
        CustomerAction.objects.create(
            customeractionlist=customeractionlist,
            customer=customer,
            date=timezone.now(),
            payment_amount=instance.amount,
            total_amount=previous_total_amount - instance.amount,
            remaining_amount=total_c_debt + instance.amount,
            action="Kassa girişi ləğv edildi"
        )
        return super().delete(request, *args, **kwargs)
class ProductActionListAPIView(ListAPIView):

    def get_queryset(self):
        product_id = self.kwargs.get("id")
        product = get_object_or_404(Product, id=product_id)
        return ProductAction.objects.filter(
            product = product
        )
    serializer_class = ProductActionSerializer

class CustomerActionListAPIView(APIView):
    def get(self, request, id):
        customer_id = self.kwargs.get("id")
        customer = get_object_or_404(CustomUser, id=customer_id)
        customeractionlists = CustomerActionList.objects.filter(
            c_customer_actions__in=customer.customer_actions.all()
        ).distinct()
        # customeractions = CustomerAction.objects.filter(
        #     customer = customer,
        #     customeractionlist = None
        # )

        cl_data = CustomerActionListSerializer(customeractionlists, many=True).data
        # c_data = CustomerActionSerializer(customeractions, many=True).data

        response_data = cl_data

        return Response(response_data, status=status.HTTP_200_OK)
    
class CustomerActionListRetrieveAPIView(ListAPIView):
    def get_queryset(self):
        customeractionlist_id = self.kwargs.get("id")
        customeractionlist = CustomerActionList.objects.get(id=customeractionlist_id)
        return CustomerAction.objects.filter(customeractionlist=customeractionlist)
    serializer_class = CustomerActionSerializer

class ReturnBackListAPIView(ListAPIView):
    queryset = ReturnBack.objects.all()
    serializer_class = ReturnBackSerializer
    pagination_class = CustomPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["sale__customer__username", "sale__customer__first_name", "sale__customer__last_name", "sale__product__name", "sale__product__articles__name", "reason"]

class ReturnBackCreateAPIView(CreateAPIView):
    queryset = ReturnBack.objects.all()
    serializer_class = ReturnBackCreateSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        if serializer.is_valid():
            instance = serializer.save()
            amount = request.data.get("amount")
            rb_status = instance.status  # returnback status
            sale = instance.sale
            
            # ================== DECIMAL ÇEVİRMƏLƏRİ ==================
            # Bütün dəyərləri Decimal-ə çevir
            amount_decimal = Decimal(str(amount))
            sale_amount_decimal = Decimal(str(sale.amount))
            
            # Satışın miqdarını yenilə
            sale.amount = sale_amount_decimal - amount_decimal
            sale.save()
            
            if rb_status == "I":
                # Məhsulun miqdarını artır (işlək vəziyyətdə qaytarılıb)
                product_amount = Decimal(str(sale.product.amount))
                sale.product.amount = product_amount + amount_decimal
                sale.product.save()
                
                if hasattr(sale.product, "stock"):
                    stock_amount = Decimal(str(sale.product.stock.amount))
                    sale.product.stock.amount = stock_amount + amount_decimal
                    sale.product.stock.save()
            
            # ================== MULTIPLIER HESABLA ==================
            def get_multiplier(product):
                if not product:
                    return Decimal('1')
                
                if product.unit == 'piece':
                    if product.unit_weight:
                        return Decimal(str(product.unit_weight))
                    if product.unit_length:
                        return Decimal(str(product.unit_length))
                    return Decimal('1')
                return Decimal('1')
            
            multiplier = get_multiplier(sale.product)
            
            # ================== PRODUCT ACTION ==================
            ProductAction.objects.create(
                product=sale.product,
                customer=sale.customer,
                date=request.data.get("date"),
                return_product_number=float(amount_decimal),
                remaining_product_number=float(Decimal(str(sale.product.amount))),
                action="Geri qaytarıldı"
            )
            
            # ================== CUSTOMER ACTION ==================
            customeractionlist = CustomerActionList.objects.create()
            
            # sale.amount Decimal-ə çevir, qiyməti isə müştəri statusuna görə seç
            sale_price = get_effective_price(sale.customer, sale.price, sale.discount_price)
            sale_amount = Decimal(str(sale.amount)) if sale.amount else Decimal('0')
            
            CustomerAction.objects.create(
                customeractionlist=customeractionlist,
                customer=sale.customer,
                product=sale.product,
                date=request.data.get("date"),
                product_price=float(sale_price * sale_amount),
                return_amount=float(sale_price * amount_decimal),
                action="Geri qaytarma icra olundu"
            )
            
            response_data = {
                "message": f"{amount} ədəd '{sale.product.name}' məhsulu geri qaytarıldı."
            }
            return Response(response_data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
class ReturnBackRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    queryset = ReturnBack.objects.all()
    serializer_class = ReturnBackCreateSerializer
    lookup_field = "id" 

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=True)
        if serializer.is_valid():
            previous_instance_amount = Decimal(str(instance.amount))
            previous_instance_status = instance.status
            
            serializer.save()
            
            # Bütün dəyərləri Decimal-ə çevir
            current_amount = Decimal(str(instance.amount))
            sale_amount = Decimal(str(instance.sale.amount))
            
            instance.sale.amount = sale_amount + previous_instance_amount - current_amount
            instance.sale.save()
            
            # Product miqdarını yenilə
            product_amount = Decimal(str(instance.sale.product.amount))
            
            if previous_instance_status == "Y" and instance.status == "I":
                instance.sale.product.amount = product_amount + current_amount
                instance.sale.product.save()
                if hasattr(instance.sale.product, "stock"):
                    stock_amount = Decimal(str(instance.sale.product.stock.amount))
                    instance.sale.product.stock.amount = stock_amount + current_amount
                    instance.sale.product.stock.save()
                    
            elif previous_instance_status == "I" and instance.status == "Y":
                instance.sale.product.amount = product_amount - current_amount
                instance.sale.product.save()
                if hasattr(instance.sale.product, "stock"):
                    stock_amount = Decimal(str(instance.sale.product.stock.amount))
                    instance.sale.product.stock.amount = stock_amount - current_amount
                    instance.sale.product.stock.save()
                    
            elif previous_instance_status == "I" and instance.status == "I":
                instance.sale.product.amount = product_amount - previous_instance_amount + current_amount
                instance.sale.product.save()
                if hasattr(instance.sale.product, "stock"):
                    stock_amount = Decimal(str(instance.sale.product.stock.amount))
                    instance.sale.product.stock.amount = stock_amount - previous_instance_amount + current_amount
                    instance.sale.product.stock.save()

            # get_multiplier funksiyası
            def get_multiplier(product):
                if not product:
                    return Decimal('1')
                
                if product.unit == 'piece':
                    if product.unit_weight:
                        return Decimal(str(product.unit_weight))
                    if product.unit_length:
                        return Decimal(str(product.unit_length))
                    return Decimal('1')
                return Decimal('1')
            
            multiplier = get_multiplier(instance.sale.product)
            
            ProductAction.objects.create(
                product=instance.sale.product,
                customer=instance.sale.customer,
                date=request.data.get("date"),
                return_product_number=float(current_amount - previous_instance_amount),
                remaining_product_number=float(Decimal(str(instance.sale.product.amount))),
                action="Geri qaytarıldı"
            )
            
            customeractionlist = CustomerActionList.objects.create()
            
            sale_price = get_effective_price(instance.sale.customer, instance.sale.price, instance.sale.discount_price)
            sale_amount = Decimal(str(instance.sale.amount)) if instance.sale.amount else Decimal('0')
            
            CustomerAction.objects.create(
                customeractionlist=customeractionlist,
                customer=instance.sale.customer,
                product=instance.sale.product,
                date=request.data.get("date"),
                product_price=float(sale_price * sale_amount),
                return_amount=float(sale_price * current_amount),
                action="Geri qaytarma icra olundu"
            )
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, *args, **kwargs):
        instance = self.get_object()
        
        # Bütün dəyərləri Decimal-ə çevir
        instance_amount = Decimal(str(instance.amount))
        sale_amount = Decimal(str(instance.sale.amount))
        product_amount = Decimal(str(instance.sale.product.amount))
        
        instance.sale.amount = sale_amount + instance_amount
        instance.sale.save()
        
        instance.sale.product.amount = product_amount - instance_amount
        instance.sale.product.save()

        if hasattr(instance.sale.product, "stock"):
            stock_amount = Decimal(str(instance.sale.product.stock.amount))
            instance.sale.product.stock.amount = stock_amount - instance_amount
            instance.sale.product.stock.save()

        ProductAction.objects.create(
            product=instance.sale.product,
            customer=instance.sale.customer,
            date=timezone.now().date(),
            return_product_number=float(instance_amount),
            remaining_product_number=float(Decimal(str(instance.sale.product.amount))),
            action="Geri qaytarma ləğv edildi"
        )
        
        customeractionlist = CustomerActionList.objects.create()
        
        sale_price = get_effective_price(instance.sale.customer, instance.sale.price, instance.sale.discount_price)
        sale_amount_new = Decimal(str(instance.sale.amount)) if instance.sale.amount else Decimal('0')
        
        CustomerAction.objects.create(
            customeractionlist=customeractionlist,
            customer=instance.sale.customer,
            product=instance.sale.product,
            date=timezone.now().date(),
            product_price=float(sale_price * sale_amount_new),
            return_amount=float(sale_price * instance_amount),
            action="Geri qaytarma ləğv edildi"
        )
        return super().delete(request, *args, **kwargs)

class ExpenseListAPIView(ListAPIView):
    queryset = Expense.objects.all()
    serializer_class = ExpenseSerializer
    pagination_class = CustomPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["name"]

class ExpenseCreateAPIView(CreateAPIView):
    queryset = Expense.objects.all()
    serializer_class = ExpenseSerializer

class ExpenseRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    queryset = Expense.objects.all()
    serializer_class = ExpenseSerializer
    lookup_field = "id"

class InvoiceListAPIView(ListAPIView):
    def get_queryset(self):
        customer_id = self.kwargs.get("id")
        customer = get_object_or_404(CustomUser, id=customer_id)
        return Sale.objects.filter(customer=customer)
    
    serializer_class = SaleSerializer




class DashboardAPIView(APIView):
    permission_classes = (IsAdminUser,)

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

    def _get_sale_total_value(self, sale):
        if not sale or not sale.product:
            return Decimal('0')
        
        multiplier = self._get_multiplier(sale.product)
        amount = Decimal(str(sale.amount)) if sale.amount else Decimal('0')
        effective_price = get_effective_price(sale.customer, sale.price, sale.discount_price)
        
        return multiplier * amount * effective_price

    def _get_sale_total_cost(self, sale):
        """
        DƏYİŞDİ: sale.cost_price (yuvarlaqlaşdırılmış orta qiymət) yox,
        consumed_batches-dəki əsl partiya qiymətlərindən dəqiq hesablanır.
        """
        if not sale or not sale.product:
            return Decimal('0')

        multiplier = self._get_multiplier(sale.product)
        amount = Decimal(str(sale.amount)) if sale.amount else Decimal('0')

        if sale.consumed_batches:
            batches_total = Decimal('0')
            for batch in sale.consumed_batches:
                b_amount = Decimal(str(batch["amount"]))
                b_price = Decimal(str(batch["purchase_price"]))
                batches_total += b_amount * b_price
            return multiplier * batches_total

        cost_price = Decimal(str(sale.cost_price)) if sale.cost_price else Decimal('0')
        return multiplier * amount * cost_price

    def _get_purchase_total_value(self, purchase):
        if not purchase or not purchase.product:
            return Decimal('0')
        
        multiplier = self._get_multiplier(purchase.product)
        amount = Decimal(str(purchase.amount)) if purchase.amount else Decimal('0')
        price = Decimal(str(purchase.price)) if purchase.price else Decimal('0')
        
        return multiplier * amount * price

    def _get_stock_total_value(self, stock):
        """
        DÜZƏLİŞ: product.cost_price (son alışın snapshot dəyəri) yox,
        HƏR PARTİYANIN öz qiymətindən hesablanan ümumi maya dəyəri.
        """
        if not stock or not stock.product:
            return Decimal('0')

        product = stock.product
        multiplier = self._get_multiplier(product)

        if stock.batches:
            total = Decimal('0')
            for batch in stock.batches:
                b_amount = Decimal(str(batch["amount"]))
                b_price = Decimal(str(batch["purchase_price"]))
                total += b_amount * b_price * multiplier
            return total

        # Fallback: batches boşdursa
        amount = Decimal(str(stock.amount)) if stock.amount else Decimal('0')
        cost_price = Decimal(str(product.cost_price)) if product.cost_price else Decimal('0')
        return multiplier * amount * cost_price

    def _normalize_month(self, month_str):
        month_variants = {
            'yanvar': 1, 'fevral': 2, 'mart': 3, 'aprel': 4,
            'may': 5, 'iyun': 6, 'iyul': 7, 'avqust': 8,
            'sentyabr': 9, 'oktyabr': 10, 'noyabr': 11, 'dekabr': 12,
        }
        
        normalized = month_str.lower().strip()
        normalized = normalized.replace('i̇', 'i').replace('ı', 'i')
        
        return month_variants.get(normalized)

    def _get_date_range(self, year, month=None):
        """
        Tarix aralığını qaytarır: (start_date, end_date)
        """
        if month is not None:
            # Müəyyən ay
            start_date = datetime(year, month, 1, 0, 0, 0)
            if month == 12:
                end_date = datetime(year + 1, 1, 1, 0, 0, 0)
            else:
                end_date = datetime(year, month + 1, 1, 0, 0, 0)
        else:
            # Bütün il
            start_date = datetime(year, 1, 1, 0, 0, 0)
            end_date = datetime(year + 1, 1, 1, 0, 0, 0)
        
        # Vaxt zonasını aktiv et (əgər USE_TZ=True-dirsə)
        if timezone.is_aware(start_date):
            start_date = timezone.make_aware(start_date)
            end_date = timezone.make_aware(end_date)
        
        return start_date, end_date

    def get(self, request, seller_id, month, year):
        user = get_object_or_404(CustomUser, id=seller_id)

        # ================== MONTH PARAMETRİ ==================
        month_str = str(month).strip()

        if month_str.lower() == "all" or month_str == "0":
            m = None
        elif month_str.isdigit():
            m = int(month_str)
            if not (1 <= m <= 12):
                return Response(
                    {"message": "Ay 1-12 arası olmalıdır (0 = All)"},
                    status=status.HTTP_400_BAD_REQUEST
                )
        else:
            m = self._normalize_month(month_str)
            if m is None:
                return Response(
                    {"message": f"'{month}' adlı ay tapılmadı."},
                    status=status.HTTP_400_BAD_REQUEST
                )

        # ================== TARİX ARALIĞI ==================
        start_date, end_date = self._get_date_range(year, m)

        print(f"📅 Date range: {start_date} - {end_date}")

        # ================== SORGULAR - TARİX ARALIĞI İLƏ ==================
        sales = Sale.objects.filter(
            datetime__gte=start_date,
            datetime__lt=end_date,
            status="S"
        )
        
        payments = Payment.objects.filter(
            datetime__gte=start_date,
            datetime__lt=end_date
        )
        
        expenses = Expense.objects.filter(
            date__gte=start_date.date(),
            date__lt=end_date.date()
        )
        
        returnbacks = ReturnBack.objects.filter(
            date__gte=start_date.date(),
            date__lt=end_date.date()
        )
        
        supplierpayments = SupplierPayment.objects.filter(
            datetime__gte=start_date,
            datetime__lt=end_date
        )
        
        purchases = Purchase.objects.filter(
            date__gte=start_date.date(),
            date__lt=end_date.date()
        )

        # ================== SATICI FİLTRİ ==================
        if not user.is_superuser:
            sales = sales.filter(seller=user)

        # ================== DEBUG ==================
        print(f"📊 Dashboard - User: {user.username}, Month: {m}, Year: {year}")
        print(f"📊 Sales count: {sales.count()}")
        print(f"📊 Payments count: {payments.count()}")
        print(f"📊 Expenses count: {expenses.count()}")
        print(f"📊 Purchases count: {purchases.count()}")

        # ================== HESABLAMALAR ==================
        
        # ================== SOLD_PRODUCT_NUMBER - VAHİDƏ GÖRƏ ==================
        # Əvvəl: sadəcə amount cəmi
        # sold_product_number = sum(float(sale.amount) for sale in sales)
        
        # İndi: multiplier * amount (vahidə görə)
        sold_product_number = Decimal("0")
        for sale in sales:
            multiplier = self._get_multiplier(sale.product)
            amount = Decimal(str(sale.amount or 0))
            sold_product_number += multiplier * amount

        customer_number = sales.values("customer").distinct().count()

        # Ümumi satış məbləği
        total_sale_amount = Decimal("0")
        for sale in sales:
            total_sale_amount += self._get_sale_total_value(sale)

        # Ümumi maya dəyəri
        total_cost_amount = Decimal("0")
        for sale in sales:
            total_cost_amount += self._get_sale_total_cost(sale)

        # Ümumi gəlir
        total_income = Decimal("0")
        for payment in payments:
            total_income += Decimal(str(payment.amount or 0))

        # Ümumi xərc
        total_outcome = Decimal("0")
        for expense in expenses:
            total_outcome += Decimal(str(expense.amount or 0))

        # Geri qaytarılan məbləğ
        total_returnback = Decimal("0")
        for returnback in returnbacks:
            if returnback.sale and returnback.sale.product:
                multiplier = self._get_multiplier(returnback.sale.product)
                amount = Decimal(str(returnback.amount or 0))
                price = Decimal(str(returnback.sale.price or 0))
                total_returnback += multiplier * amount * price

        # Tədarükçü ödənişləri
        total_m_supplierpayments = Decimal("0")
        total_d_supplierpayments = Decimal("0")
        total_r_supplierpayments = Decimal("0")

        for payment in supplierpayments:
            amount = Decimal(str(payment.amount or 0))
            if payment.currency == "M":
                total_m_supplierpayments += amount
            elif payment.currency == "D":
                total_d_supplierpayments += amount
            elif payment.currency == "R":
                total_r_supplierpayments += amount

        # Alışlar
        total_m_purchase = Decimal("0")
        total_d_purchase = Decimal("0")
        total_r_purchase = Decimal("0")

        for purchase in purchases.filter(status="A"):
            value = self._get_purchase_total_value(purchase)
            if purchase.purchaselist and purchase.purchaselist.currency == "M":
                total_m_purchase += value
            elif purchase.purchaselist and purchase.purchaselist.currency == "D":
                total_d_purchase += value
            elif purchase.purchaselist and purchase.purchaselist.currency == "R":
                total_r_purchase += value

        # Ümumi stok dəyəri
        total_stock_value = Decimal("0")
        for stock in Stock.objects.select_related("product"):
            total_stock_value += self._get_stock_total_value(stock)

        # ================== CAVAB ==================
        dashboard_data = {
            "sold_product_number": float(sold_product_number),
            "customer_number": customer_number,
            "total_sale_amount": float(total_sale_amount),
            "total_income": float(total_income),
            "total_outcome": float(total_outcome),
            "total_returnback": float(total_returnback),
            "total_cost_amount": float(total_cost_amount),
            "total_supplier_m_payment_amount": float(total_m_supplierpayments),
            "total_supplier_d_payment_amount": float(total_d_supplierpayments),
            "total_supplier_r_payment_amount": float(total_r_supplierpayments),
            "total_m_purchase": float(total_m_purchase),
            "total_d_purchase": float(total_d_purchase),
            "total_r_purchase": float(total_r_purchase),
            "total_stock_value": float(total_stock_value),
        }

        return Response(dashboard_data, status=status.HTTP_200_OK)
class SaleDynamicsAPIView(APIView):
    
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

    def _get_sale_total_value(self, sale):
        if not sale or not sale.product:
            return Decimal('0')
        
        multiplier = self._get_multiplier(sale.product)
        amount = Decimal(str(sale.amount)) if sale.amount else Decimal('0')
        effective_price = get_effective_price(sale.customer, sale.price, sale.discount_price)
        
        return multiplier * amount * effective_price

    def get(self, request, seller_id, filter_data, year=None):
        user = get_object_or_404(CustomUser, id=seller_id)
        
        # Əgər year göndərilməyibsə, cari ili istifadə et
        if year is None:
            year = datetime.now().year
        else:
            year = int(year)
        
        # ================== AYLIQ DİNAMİKA (filter_data = "A") ==================
        if filter_data == "A":
            months = ["Yanvar", "Fevral", "Mart", "Aprel", "May", "İyun", "İyul", "Avqust", "Sentyabr", "Oktyabr", "Noyabr", "Dekabr"]
            total_sale_amounts = []
            
            if user.is_superuser:
                for i in range(len(months)):
                    sales = Sale.objects.filter(
                        datetime__year=year,
                        datetime__month=i + 1,
                        status="S"
                    )
                    total_sale_amount = sum([self._get_sale_total_value(sale) for sale in sales])
                    total_sale_amounts.append(float(total_sale_amount))
            
            elif user.is_staff:
                for i in range(len(months)):
                    sales = Sale.objects.filter(
                        seller=user,
                        datetime__year=year,
                        datetime__month=i + 1,
                        status="S"
                    )
                    total_sale_amount = sum([self._get_sale_total_value(sale) for sale in sales])
                    total_sale_amounts.append(float(total_sale_amount))
            
            else:
                for i in range(len(months)):
                    sales = Sale.objects.filter(
                        customer=user,
                        datetime__year=year,
                        datetime__month=i + 1,
                        status="S"
                    )
                    total_sale_amount = sum([self._get_sale_total_value(sale) for sale in sales])
                    total_sale_amounts.append(float(total_sale_amount))
            
            response_data = {
                month: amount for (month, amount) in zip(months, total_sale_amounts)
            }
            return Response(response_data, status=status.HTTP_200_OK)
        
        # ================== İLLİK DİNAMİKA (filter_data = "I") ==================
        elif filter_data == "I":
            if user.is_superuser:
                # Bütün satışların illərini tap
                all_sale_years = Sale.objects.filter(status="S").dates('datetime', 'year')
                all_sale_years = [d.year for d in all_sale_years]
                
                if not all_sale_years:
                    all_sale_years = [year]  # Heç bir məlumat yoxdursa, cari ili göstər
                
                total_sale_amounts = []
                for y in all_sale_years:
                    sales = Sale.objects.filter(
                        datetime__year=y,
                        status="S"
                    )
                    total_sale_amount = sum([self._get_sale_total_value(sale) for sale in sales])
                    total_sale_amounts.append(float(total_sale_amount))
            
            else:
                all_sale_years = Sale.objects.filter(seller=user, status="S").dates('datetime', 'year')
                all_sale_years = [d.year for d in all_sale_years]
                
                if not all_sale_years:
                    all_sale_years = [year]
                
                total_sale_amounts = []
                for y in all_sale_years:
                    sales = Sale.objects.filter(
                        seller=user,
                        datetime__year=y,
                        status="S"
                    )
                    total_sale_amount = sum([self._get_sale_total_value(sale) for sale in sales])
                    total_sale_amounts.append(float(total_sale_amount))
            
            response_data = {
                str(y): amount for (y, amount) in zip(all_sale_years, total_sale_amounts)
            }
            return Response(response_data, status=status.HTTP_200_OK)
        
        else:
            return Response(
                {"errors": "Göndərilən məlumat doğru deyil. 'A' (aylıq) və ya 'I' (illik) olmalıdır."},
                status=status.HTTP_400_BAD_REQUEST
            )


# class MostInDebtedCustomerAPIView(APIView):
#     def get(self, request):
#         customers = CustomUser.objects.all()
#         customer_debts = []
#         for customer in customers:
#             customer_debt = sum([sale.price * sale.amount for sale in customer.customer_sales.all()]) - sum([payment.amount for payment in customer.payments.all()])
#             customer_debts.append(customer_debt)
        
#         indebted_customers = list(zip(customers, customer_debts))
#         indebted_customers.sort(reverse=True, key=lambda x: x[1])
#         most_indebted_customers = indebted_customers[:5]
#         customers_data = []
#         for customer in most_indebted_customers:
#             customer_data = {
#                 "name": customer[0].username,
#                 "debt": customer[1],
#                 "phone_number": customer[0].phone_number
#             }
#             customers_data.append(customer_data)
#         response_data = {"most_indebted_customers": customers_data}
#         return Response(response_data, status=status.HTTP_200_OK)

from django.db.models import Sum, F, Q, Value, FloatField, Subquery, OuterRef, Prefetch
from django.db.models.functions import Coalesce

class MostInDebtedCustomerAPIView(APIView):
    """
    Ən çox borcu olan müştərilərin siyahısı
    """
    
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

    def get(self, request):
        # Bütün müştəriləri əldə edirik
        customers = CustomUser.objects.all()
        
        customers_with_debt = []
        total_customer_debt = Decimal('0')  # Ümumi borc cəmi
        
        for customer in customers:
            # 1. Satışlar (status = "S")
            sales = Sale.objects.filter(customer=customer, status="S")
            total_sales = Decimal('0')
            for sale in sales:
                total_sales += self._get_sale_total_value(sale)
            
            # 2. Ödənişlər
            payments = Payment.objects.filter(customer=customer)
            total_payments = Decimal('0')
            for payment in payments:
                total_payments += Decimal(str(payment.amount)) if payment.amount else Decimal('0')
            
            # 3. Alışlar (status = "A" və currency = "M")
            purchases = Purchase.objects.filter(
                supplier=customer, 
                status="A", 
                purchaselist__currency="M"
            )
            total_purchases = Decimal('0')
            for purchase in purchases:
                total_purchases += self._get_purchase_total_value(purchase)
            
            # 4. Tədarükçü ödənişləri (currency = "M")
            supplier_payments = SupplierPayment.objects.filter(
                supplier=customer, 
                currency="M"
            )
            total_supplier_payments = Decimal('0')
            for sp in supplier_payments:
                total_supplier_payments += Decimal(str(sp.amount)) if sp.amount else Decimal('0')
            
            # Borc hesablanması
            # Borc = Satışlar - Ödənişlər - Alışlar + Tədarükçü ödənişləri
            debt = total_sales - total_payments - total_purchases + total_supplier_payments
            
            # Yalnız borcu olan müştəriləri götür (debt > 0)
            if debt > Decimal('0'):
                # Ümumi borc cəminə əlavə et
                total_customer_debt += debt
                
                customers_with_debt.append({
                    "id": customer.id,
                    "username": customer.username,
                    "full_name": f"{customer.first_name} {customer.last_name}".strip() or customer.username,
                    "phone_number": customer.phone_number,
                    "debt": float(debt),  # JSON serialization üçün float-a çevir
                    "total_sales": float(total_sales),
                    "total_payments": float(total_payments),
                    "total_purchases": float(total_purchases),
                    "total_supplier_payments": float(total_supplier_payments),
                })
        
        # Borca görə azalan sıraya düzürük (ən çox borcdan ən az borca)
        customers_with_debt.sort(key=lambda x: x["debt"], reverse=True)
        
        # Pagination
        paginator = CustomPagination()
        paginated_customers = paginator.paginate_queryset(customers_with_debt, request)
        
        # Pagination response-a ümumi borc cəmini əlavə et
        response = paginator.get_paginated_response(paginated_customers)
        response.data['total_customer_debt'] = float(total_customer_debt)
        response.data['total_customers_with_debt'] = len(customers_with_debt)
        
        return response


class OurDebtsAPIView(APIView):
    """Tədarükçülərə borcumuz (M, D, R ayrıca), səhifələmə ilə"""
    permission_classes = (IsAdminUser,)

    def get(self, request):
        ser = CustomUserRetrieveSerializer()
        eps = Decimal("0.0001")
        rows = []
        totals = {"M": Decimal("0"), "D": Decimal("0"), "R": Decimal("0")}

        for customer in CustomUser.objects.filter(is_supplier=True):
            debts = ser.get_our_debt_amount(customer)
            if not debts:
                continue
            m, d, r = debts
            if m <= eps and d <= eps and r <= eps:
                continue
            totals["M"] += m
            totals["D"] += d
            totals["R"] += r
            rows.append({
                "id": customer.id,
                "username": customer.username,
                "full_name": f"{customer.first_name} {customer.last_name}".strip() or customer.username,
                "phone_number": customer.phone_number,
                "debt_m": float(m),
                "debt_d": float(d),
                "debt_r": float(r),
            })

        rows.sort(key=lambda x: (x["debt_m"], x["debt_d"], x["debt_r"]), reverse=True)

        paginator = CustomPagination()
        page = paginator.paginate_queryset(rows, request)
        response = paginator.get_paginated_response(page)
        response.data["total_m"] = float(totals["M"])
        response.data["total_d"] = float(totals["D"])
        response.data["total_r"] = float(totals["R"])
        return response

class StockOutProductsListAPIView(ListAPIView):
    def get_queryset(self):
        return Product.objects.filter(amount__lte=20)
    serializer_class = ProductSerializer
    pagination_class = CustomPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["name", "articles__name",  "category__name"]

class SupplierPaymentListAPIView(ListAPIView):
    queryset = SupplierPayment.objects.all()
    serializer_class = SupplierPaymentSerializer
    pagination_class = CustomPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["supplier__username", "supplier__first_name", "supplier__last_name"]

class SupplierPaymentCreateAPIView(CreateAPIView):
    queryset = SupplierPayment.objects.all()
    serializer_class = SupplierPaymentCreateSerializer

    def create(self, request, *args, **kwargs):
        payment_data = {
            "supplier": request.data.get("supplier"),
            "currency": request.data.get("currency"),
            "datetime": request.data.get("datetime"),
            "amount": request.data.get("amount")
        }
        serializer = self.get_serializer(data=payment_data)
        if serializer.is_valid():
            serializer.save()
            customer = CustomUser.objects.get(id=payment_data["supplier"])
            
            c_purchases = Purchase.objects.filter(supplier=customer, status="A", purchaselist__currency="M")
            c_sales = Sale.objects.filter(customer=customer, status="S")
            c_payments = Payment.objects.filter(customer=customer)
            c_supplierpayments = SupplierPayment.objects.filter(supplier=customer)

            total_c_sale = sum(sale.price * sale.amount for sale in c_sales)
            total_c_payments = sum(payment.amount for payment in c_payments)
            total_c_purchases = sum(purchase.price * purchase.amount for purchase in c_purchases)
            total_c_supplierpayments = sum(supplierpayment.amount for supplierpayment in c_supplierpayments)

            total_c_debt = total_c_sale - total_c_payments - total_c_purchases + total_c_supplierpayments
            
            # DÜZƏLİŞ: datetime obyektindən tarix çıxarılması
            # Əgər payment_data["datetime"] stringdirsə, əvvəlcə datetime-ə çevir
            if isinstance(payment_data["datetime"], str):
                dt = datetime.fromisoformat(payment_data["datetime"])
            else:
                dt = payment_data["datetime"]  # artıq datetime obyektidirsə
            
            customeractionlist = CustomerActionList.objects.create()

            CustomerAction.objects.create(
                customeractionlist=customeractionlist,
                customer=customer,
                date=dt.date(),  # DÜZƏLİŞ: .date() istifadə et
                payment_amount=payment_data["amount"],
                total_amount=0,
                remaining_amount=total_c_debt,
                action="Kassadan çıxış"
            )

            response_data = {
                "message": "Ödəniş əlavə olundu."
            }
            return Response(response_data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)    
class SupplierPaymentRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    queryset = SupplierPayment.objects.all()
    serializer_class = SupplierPaymentCreateSerializer
    lookup_field = "id"

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=True)
        if serializer.is_valid():
            old_customer = instance.supplier
            old_amount = instance.amount
            serializer.save()
            customer = serializer.validated_data.get("supplier")
            amount = serializer.validated_data.get("amount")

            dt = serializer.validated_data["datetime"].date()

            c_purchases = Purchase.objects.filter(supplier=customer, status="A", purchaselist__currency="M")
            c_sales = Sale.objects.filter(customer=customer, status="S")
            c_payments = Payment.objects.filter(customer=customer)
            c_supplierpayments = SupplierPayment.objects.filter(supplier=customer)

            total_c_sale = sum(sale.price * sale.amount for sale in c_sales)
            total_c_payments = sum(payment.amount for payment in c_payments)
            total_c_purchases = sum(purchase.price * purchase.amount for purchase in c_purchases)
            total_c_supplierpayments = sum(supplierpayment.amount for supplierpayment in c_supplierpayments)

            total_c_debt = total_c_sale - total_c_payments - total_c_purchases + total_c_supplierpayments

            if customer != old_customer:
                customeractionlist = CustomerActionList.objects.create()
                CustomerAction.objects.create(
                    customeractionlist = customeractionlist,
                    customer = old_customer,
                    date = dt,
                    payment_amount = old_amount,
                    total_amount = 0,
                    remaining_amount = total_c_debt,
                    action = "Kassa çıxışı ləğv edildi"
                )
                customeractionlist = CustomerActionList.objects.create()
                CustomerAction.objects.create(
                    customeractionlist = customeractionlist,
                    customer = customer,
                    date = dt,
                    payment_amount = amount,
                    total_amount = 0,
                    remaining_amount = total_c_debt,
                    action = "Kassadan çıxış"
                )
            else:
                customeractionlist = CustomerActionList.objects.create()
                CustomerAction.objects.create(
                    customeractionlist = customeractionlist,
                    customer = customer,
                    date = dt,
                    payment_amount = amount - old_amount,
                    total_amount = 0,
                    remaining_amount = total_c_debt,
                    action = "Kassadan çıxış"
                )
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, *args, **kwargs):
        instance = self.get_object()
        customeractionlist = CustomerActionList.objects.create()

        customer = instance.supplier

        c_purchases = Purchase.objects.filter(supplier=customer, status="A", purchaselist__currency="M")
        c_sales = Sale.objects.filter(customer=customer, status="S")
        c_payments = Payment.objects.filter(customer=customer)
        c_supplierpayments = SupplierPayment.objects.filter(supplier=customer)

        total_c_sale = sum(sale.price * sale.amount for sale in c_sales)
        total_c_payments = sum(payment.amount for payment in c_payments)
        total_c_purchases = sum(purchase.price * purchase.amount for purchase in c_purchases)
        total_c_supplierpayments = sum(supplierpayment.amount for supplierpayment in c_supplierpayments)

        total_c_debt = total_c_sale - total_c_payments - total_c_purchases + total_c_supplierpayments


        
        CustomerAction.objects.create(
            customeractionlist = customeractionlist,
            customer = customer,
            date = timezone.now(),
            payment_amount = instance.amount,
            total_amount = 0,
            remaining_amount = total_c_debt + instance.amount,
            action = "Kassadan çıxış ləğv edildi"
        )
        return super().delete(request, *args, **kwargs)


class DailyProfitAPIView(APIView):
    """
    Seçilmiş tarixdə edilmiş satışların ümumi mənfəətini qaytarır.
    Query param: date=YYYY-MM-DD (məcburidir)
    """
    permission_classes = (IsAuthenticated,)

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

    def _get_sale_profit(self, sale):
        if not sale or not sale.product:
            return Decimal('0')
        multiplier = self._get_multiplier(sale.product)
        amount = Decimal(str(sale.amount)) if sale.amount else Decimal('0')
        price = Decimal(str(sale.price)) if sale.price else Decimal('0')

        revenue = multiplier * amount * price

        if sale.consumed_batches:
            batches_total = Decimal('0')
            for batch in sale.consumed_batches:
                b_amount = Decimal(str(batch["amount"]))
                b_price = Decimal(str(batch["purchase_price"]))
                batches_total += b_amount * b_price
            cost = multiplier * batches_total
        else:
            cost_price = Decimal(str(sale.cost_price)) if sale.cost_price else Decimal('0')
            cost = multiplier * amount * cost_price

        return revenue - cost

    def get(self, request):
        date_str = request.query_params.get('date')
        if not date_str:
            return Response(
                {"error": "'date' parametri məcburidir. Format: YYYY-MM-DD"},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            d = date_str.split("-")
            start_dt = datetime(int(d[0]), int(d[1]), int(d[2]))
        except (ValueError, IndexError):
            return Response(
                {"error": "Tarix formatı yanlışdır. Format: YYYY-MM-DD"},
                status=status.HTTP_400_BAD_REQUEST
            )

        end_dt = start_dt + timedelta(days=1)

        if timezone.is_aware(timezone.now()):
            start_dt = timezone.make_aware(start_dt)
            end_dt = timezone.make_aware(end_dt)

        sales = Sale.objects.filter(
            status="S",
            datetime__gte=start_dt,
            datetime__lt=end_dt
        ).select_related("product")

        total_profit = Decimal('0')
        for sale in sales:
            total_profit += self._get_sale_profit(sale)

        return Response({
            "date": date_str,
            "total_profit": float(total_profit.quantize(Decimal("0.01"))),
            "sale_count": sales.count(),
        }, status=status.HTTP_200_OK)

