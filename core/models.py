from django.db import models
from django.contrib.auth.models import AbstractUser
from tinymce.models import HTMLField
from django.utils import timezone
from decimal import Decimal
from django.core.exceptions import ValidationError
from decimal import Decimal, ROUND_DOWN

class CustomUser(AbstractUser):
    PAYMENT_STATUS = (
        ("S", "Satış qiyməti"),
        ("E", "Endirimli qiymət"),
    )
    address = models.TextField("Ünvan", blank=True, null=True)
    phone_number = models.CharField("Telefon nömrəsi", max_length=20, blank=True, null=True)
    status = models.CharField("Ödəniş statusu", max_length=2, choices=PAYMENT_STATUS, blank=True, null=True)
    website = models.CharField("Vebsayt", max_length=256, blank=True, null=True)
    is_supplier = models.BooleanField("Tədarükçü statusu", default=True, editable=False)

class SiteSettings(models.Model):
    logo = models.ImageField("Loqo", upload_to="site_imgs/", blank=True, null=True)
    favicon = models.ImageField("Favikon", upload_to="site_imgs/", blank=True, null=True)

    about_title = models.TextField("Haqqımızda başlıq", blank=True, null=True)
    about_content = models.TextField("Haqqımızda kontent", blank=True, null=True)
    about_image = models.ImageField("Haqqımızda şəkil", upload_to="site_imgs/", blank=True, null=True)

    address = models.TextField("Ünvan", blank=True, null=True)
    contact_number = models.CharField("Əlaqə nömrəsi", max_length=20, blank=True, null=True)

    about_services = models.TextField("Xidmətlərimiz", blank=True, null=True)

    contact_title = models.TextField("Əlaqə başlıq", blank=True, null=True)
    contact_content = models.TextField("Əlaqə kontent", blank=True, null=True)
    contact_image = models.ImageField("Əlaqə şəkil", upload_to="site_imgs/", blank=True, null=True)

    class Meta:
        verbose_name = "parametr"
        verbose_name_plural = "Parametrlər"

    def __str__(self):
        return "Parametrlər"

class Banner(models.Model):
    title = models.CharField("Başlıq", max_length=150)
    content = models.TextField("Kontent")
    image = models.ImageField("Şəkil", upload_to="banner_imgs/")

    class Meta:
        verbose_name = "banner"
        verbose_name_plural = "Bannerlər"
        ordering = ("-id",)

    def __str__(self):
        return self.title
    
class ProductCategory(models.Model):
    name = models.CharField("Ad", max_length=100)
    image = models.ImageField("Şəkil", upload_to="category_imgs/")

    class Meta:
        verbose_name = "məhsul kateqoriyası"
        verbose_name_plural = "Məhsul kateqoriyaları"
        ordering = ("-id",)

    def __str__(self):
        return self.name
    
# class Brand(models.Model):
#     name = models.CharField("Ad", max_length=100)
    
#     class Meta:
#         verbose_name = "marka"
#         verbose_name_plural = "Markalar"
#         ordering = ("-id",)

#     def __str__(self):
#         return self.name
    
# class Store(models.Model):
#     name = models.CharField("Ad", max_length=100)
    
#     class Meta:
#         verbose_name = "brend"
#         verbose_name_plural = "Brendlər"
#         ordering = ("-id",)

#     def __str__(self):
#         return self.name
    
class Product(models.Model):
    CURRENCIES = (
        ('M', 'Manat'),
        ('D', 'Dollar'),
        ('R', 'Rubl')
    )
    UNITS = (
        ('piece', 'Ədəd'),
        ('kg', 'Kq'),
        ('metre', 'Metr'),
    )
    name = models.CharField("Ad", max_length=256)
    image = models.ImageField("Şəkil", upload_to="product_imgs/", blank=True, null=True)
    cost_price = models.DecimalField("Maya dəyəri", max_digits=13, decimal_places=3, default=Decimal("0.00"))
    purchase_price = models.DecimalField("Alış qiyməti", max_digits=13, decimal_places=3, default=Decimal("0.00"))
    currency = models.CharField("Valyuta", max_length=1, default='M')
    price = models.DecimalField("Satış qiyməti", max_digits=13, decimal_places=3, default=Decimal("0.00"))
    discount_price = models.DecimalField("Endirimli qiyməti", max_digits=13, decimal_places=3, blank=True, null=True)
    category = models.ForeignKey(ProductCategory, verbose_name="Kateqoriya", on_delete=models.SET_NULL, related_name="category_products", blank=True, null=True)
    unit = models.CharField(
        "Ölçü vahidi", max_length=10, choices=UNITS, default="piece"
    )
    amount = models.DecimalField(
        "Miqdar", max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    # Əgər məhsul 'piece' vahidindədirsə və daxilində çəki/ölçü varsa
    # Məsələn: 1 ədəd = 20 kq
    unit_weight = models.DecimalField(
        "Ədədin çəkisi (kq)", 
        max_digits=10, 
        decimal_places=2, 
        blank=True, 
        null=True,
        help_text="Yalnız 'piece' vahidi üçün: 1 ədədin neçə kq olduğu"
    )
    unit_length = models.DecimalField(
        "Ədədin uzunluğu (metr)", 
        max_digits=10, 
        decimal_places=2, 
        blank=True, 
        null=True,
        help_text="Yalnız 'piece' vahidi üçün: 1 ədədin neçə metr olduğu"
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_at_purchase_time = models.DateTimeField("Alış yenilənmə tarixi", default=timezone.now)

    class Meta:
        verbose_name = "məhsul"
        verbose_name_plural = "Məhsullar"
        ordering = ("-id",)

    @property
    def full_name(self):
        return self.name 
    
    def clean(self):
        # Ədəd üçün miqdar tam ədəd olmalıdır
        if self.unit == "piece" and self.amount != self.amount.to_integral_value():
            raise ValidationError({
                "amount": "Ədəd üçün miqdar tam ədəd olmalıdır."
            })
        
        # unit 'piece' dirsə, unit_weight və unit_length yoxlanışı
        if self.unit == "piece":
            # Hər ikisi birdən ola bilməz
            if self.unit_weight and self.unit_length:
                raise ValidationError({
                    "unit_weight": "Bir məhsul həm çəki, həm də uzunluq ilə təyin edilə bilməz."
                })
            # Hər ikisi də boş ola bilər (araba kimi məhsullar)
        else:
            # kg və metre üçün unit_weight və unit_length istifadə edilmir
            if self.unit_weight:
                raise ValidationError({
                    "unit_weight": "Yalnız 'Ədəd' vahidi üçün çəki təyin edilə bilər."
                })
            if self.unit_length:
                raise ValidationError({
                    "unit_length": "Yalnız 'Ədəd' vahidi üçün uzunluq təyin edilə bilər."
                })    
    def __str__(self):
        return self.name
    
    @property
    def total_weight_kg(self):
        """Məhsulun ümumi çəkisini kq ilə qaytarır (əgər varsa)"""
        if self.unit == "piece" and self.unit_weight:
            return self.amount * self.unit_weight
        return None
    
    @property
    def total_length_metre(self):
        """Məhsulun ümumi uzunluğunu metr ilə qaytarır (əgər varsa)"""
        if self.unit == "piece" and self.unit_length:
            return self.amount * self.unit_length
        return None 
class ProductAbout(models.Model):
    product = models.ForeignKey(Product, verbose_name="Məhsul", on_delete=models.CASCADE, related_name="product_abouts")
    title = models.CharField("Başlıq", max_length=200)
    content = HTMLField("Məzmun")

    class Meta:
        verbose_name = "Məhsul məlumatı"
        verbose_name_plural = "Məhsul məlumatları"
        ordering = ("-id",)

    def __str__(self):
        return self.product.name + " | " + self.title
    
    
class Article(models.Model):
    name = models.CharField("Artikl", max_length=50)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="articles")

    class Meta:
        verbose_name = "artikl"
        verbose_name_plural = "Artikllar"
        ordering = ("-id",)

    def __str__(self):
        return self.name
    
    # def save(self, *args, **kwargs):
    #     if Article.objects.filter(name=self.name) and (not Product.objects.filter(name=self.product.name).exclude(id=self.product.id).exists() or Product.objects.filter(name=self.product.name, store=self.product.store).exclude(id=self.product.id).exists()):
    #         return None
    #     return super(Article, self).save(*args, **kwargs)

class Application(models.Model):
    name = models.CharField("Ad", max_length=50)
    surname = models.CharField("Soyad", max_length=50)
    email = models.EmailField("Email", max_length=256)
    phone_number = models.CharField("Telefon nömrəsi", max_length=20)
    note = models.TextField("Qeyd")
    created_at = models.DateTimeField("Göndərildi", auto_now_add=True)

    class Meta:
        verbose_name = "müraciət"
        verbose_name_plural = "Müraciətlər"
        ordering = ("-id",)

    def __str__(self):
        return self.name + " " + self.surname
    
class SocialMedia(models.Model):
    icon = models.TextField("İkon")
    link = models.URLField("Link", max_length=256)

    class Meta:
        verbose_name = "sosial media"
        verbose_name_plural = "Sosial Media Hesabları"
        ordering = ("-id",)

    def __str__(self):
        return self.link
    
class Advantage(models.Model):
    icon = models.TextField("İkon")
    title = models.CharField("Başlıq", max_length=150)
    content = models.TextField("Kontent")

    class Meta:
        verbose_name = "üstünlük"
        verbose_name_plural = "Üstünlüklər"
        ordering = ("-id",)

    def __str__(self):
        return self.title
    
class Activity(models.Model):
    name = models.CharField("Ad", max_length=150)
    value = models.CharField("Qiymət", max_length=150)

    class Meta:
        verbose_name = "fəaliyyət"
        verbose_name_plural = "Fəaliyyətlər"
        ordering = ("-id",)

    def __str__(self):
        return self.name
    
class Service(models.Model):
    title = models.CharField("Başlıq", max_length=256)
    image = models.ImageField("Şəkil", upload_to="service_imgs/")

    class Meta:
        verbose_name = "xidmət"
        verbose_name_plural = "xidmətlər"
        ordering = ("-id",)

    def __str__(self):
        return self.title
    
class Mission(models.Model):
    title = models.CharField("Başlıq", max_length=256)
    content = models.TextField("Kontent")
    image = models.ImageField("Şəkil", upload_to="service_imgs/")

    class Meta:
        ordering = ("-id",)
        verbose_name = "missiya və baxış"
        verbose_name_plural = "Missiyalar və Baxışlar"

    def __str__(self):
        return self.title


class BasketItem(models.Model):
    user = models.ForeignKey(CustomUser, verbose_name="İstifadəçi", on_delete=models.CASCADE, related_name="user_basketitems")
    product = models.ForeignKey(Product, verbose_name="Məhsul", on_delete=models.CASCADE, related_name="product_basketitems")
    quantity = models.DecimalField("Miqdar", max_digits=10, decimal_places=2, default=Decimal("1.00"))

    class Meta:
        verbose_name = "səbət elementi"
        verbose_name_plural = "Səbət elementləri"
        ordering = ("-id",)

    def __str__(self):
        return self.user.username + " | " + self.product.name

class Order(models.Model):
    user = models.ForeignKey(CustomUser, verbose_name="İstifadəçi", on_delete=models.CASCADE, related_name="orders")
    amount = models.DecimalField("Ümumi məbləğ", max_digits=10, decimal_places=2)
    date = models.DateField(auto_now_add=True)
    add_to_sale = models.BooleanField("Satışa əlavə et", default=False)

    class Meta:
        verbose_name = "sifariş"
        verbose_name_plural = "Sifarişlər"
        ordering = ("-id",)


    def __str__(self):
        return self.user.username
    
class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="order_orderitems")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="product_orderitems")
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1.00"))

    class Meta:
        verbose_name = "sifariş elementi"
        verbose_name_plural = "Sifariş elementləri"
        ordering = ("-id",)

    def __str__(self):
        return self.product.name
    

class WantedProduct(models.Model):
    user = models.ForeignKey(CustomUser, verbose_name="İstifadəçi", on_delete=models.SET_NULL, blank=True, null=True, related_name="wantedproducts")
    search = models.CharField(max_length=500, verbose_name="Axtarış")
    created = models.DateTimeField(auto_now_add=True, verbose_name="Axtarılma tarixi və vaxtı")

    class Meta:
        verbose_name = "axtarılan məhsul"
        verbose_name_plural = "Axtarılan məhsullar"
        ordering = ("-id",)

    def __str__(self):
        return self.user.username


    