import uuid
from django.db import models
from django.core.validators import RegexValidator
from django.contrib.auth.models import User


class Product(models.Model):
    product_name = models.CharField(max_length=100)
    category = models.CharField(max_length=50, default='')
    subcategory = models.CharField(max_length=50, default='')
    price = models.IntegerField(default=0)
    stock_quantity = models.PositiveIntegerField(default=0)
    desc = models.TextField()
    pub_date = models.DateField()
    image = models.ImageField(
        upload_to='shop/images/',
        default=""
    )

    def __str__(self):
        return self.product_name


class Contact(models.Model):
    msg_id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=50)
    email = models.EmailField(max_length=70, blank=True)
    phone = models.CharField(max_length=15, blank=True)
    desc = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Order(models.Model):

    REFUND_NOT_REQUIRED = 'Not Required'
    REFUND_INITIATING = 'Initiating'
    REFUND_PENDING = 'Pending'
    REFUND_PROCESSED = 'Processed'
    REFUND_FAILED = 'Failed'

    REFUND_STATUS_CHOICES = [
        (REFUND_NOT_REQUIRED, 'Not Required'),
        (REFUND_INITIATING, 'Initiating'),
        (REFUND_PENDING, 'Pending'),
        (REFUND_PROCESSED, 'Processed'),
        (REFUND_FAILED, 'Failed'),
    ]

    PAYMENT_RAZORPAY = 'razorpay'
    PAYMENT_COD = 'cod'
    PAYMENT_UPI = 'upi'

    PAYMENT_METHOD_CHOICES = [
        (PAYMENT_RAZORPAY, 'Razorpay'),
        (PAYMENT_COD, 'Cash on Delivery'),
        (PAYMENT_UPI, 'Manual UPI'),
    ]

    order_id = models.AutoField(primary_key=True)

    tracking_token = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False
    )

    items_json = models.TextField()
    amount = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    name = models.CharField(max_length=50)
    email = models.CharField(max_length=70, blank=True)
    address = models.CharField(max_length=200)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=50, blank=True)

    zip_code = models.CharField(
        max_length=6,
        validators=[
            RegexValidator(
                regex=r'^\d{6}$',
                message='Enter a valid 6-digit PIN code.'
            )
        ]
    )

    phone = models.CharField(max_length=15, blank=True)

    razorpay_order_id = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    razorpay_payment_id = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    razorpay_signature = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    payment_status = models.CharField(
        max_length=20,
        default='Pending'
    )

    paid = models.BooleanField(default=False)

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True
    )

    # Cancellation details
    is_cancelled = models.BooleanField(default=False)

    cancellation_reason = models.TextField(
        blank=True,
        default=''
    )

    cancelled_at = models.DateTimeField(
        null=True,
        blank=True
    )

    payment_method = models.CharField(
        max_length=20,
        choices=PAYMENT_METHOD_CHOICES,
        default=PAYMENT_RAZORPAY
    )

    inventory_deducted = models.BooleanField(default=False)

    inventory_restored = models.BooleanField(default=False)

    # Refund details
    refund_status = models.CharField(
        max_length=20,
        choices=REFUND_STATUS_CHOICES,
        default=REFUND_NOT_REQUIRED
    )

    razorpay_refund_id = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    refund_idempotency_key = models.UUIDField(
        null=True,
        blank=True,
        editable=False
    )

    ORDER_PENDING = 'Pending'
    ORDER_PROCESSING = 'Processing'
    ORDER_SHIPPED = 'Shipped'
    ORDER_DELIVERED = 'Delivered'
    ORDER_CANCELLED = 'Cancelled'

    ORDER_STATUS_CHOICES = [
        (ORDER_PENDING, 'Pending'),
        (ORDER_PROCESSING, 'Processing'),
        (ORDER_SHIPPED, 'Shipped'),
        (ORDER_DELIVERED, 'Delivered'),
        (ORDER_CANCELLED, 'Cancelled'),
    ]

    order_status = models.CharField(
        max_length=20,
        choices=ORDER_STATUS_CHOICES,
        default=ORDER_PENDING
    )

    def __str__(self):
        return f"Order #{self.order_id}"


class OrderUpdate(models.Model):
    update_id = models.AutoField(primary_key=True)

    order_id = models.IntegerField(default=0)

    update_desc = models.CharField(
        max_length=5000,
        default=''
    )

    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return (
            self.update_desc[:7] + "..."
            if self.update_desc
            else "No Update"
        )
