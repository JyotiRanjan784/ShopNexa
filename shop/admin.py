
from django.contrib import admin, messages
from django.db import transaction

from .models import Product, Contact, Order, OrderUpdate



@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):

    list_display = [
        'id',
        'product_name',
        'category',
        'subcategory',
        'stock_quantity',
        'get_price_display',
        'pub_date',
    ]

    list_editable = [
        'stock_quantity',
    ]

    search_fields = [
        'product_name',
        'category',
        'subcategory',
    ]

    list_filter = [
        'category',
        'subcategory',
        'pub_date',
    ]

    def get_price_display(self, obj):
        return f"₹{obj.price:,}/-"

    get_price_display.short_description = "Price"



@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):

    list_display = [
        'msg_id',
        'name',
        'email',
        'phone',
        'created_at',
    ]

    search_fields = [
        'name',
        'email',
        'phone',
    ]

    list_filter = [
        'created_at',
    ]


@admin.register(Order)
class OrdersAdmin(admin.ModelAdmin):

    list_display = [
        'order_id',
        'tracking_token',
        'name',
        'email',
        'get_amount_display',
        'payment_method',
        'order_status',
        'payment_status',
        'paid',
        'is_cancelled',
        'refund_status',
        'created_at',
    ]

    readonly_fields = [
        'tracking_token',
        'order_status',
        'payment_status',
        'paid',
        'is_cancelled',
        'refund_status',
    ]

    search_fields = [
        'name',
        'email',
        'phone',
        'razorpay_order_id',
        'razorpay_payment_id',
        'razorpay_refund_id',
    ]

    list_filter = [
        'payment_method',
        'order_status',
        'payment_status',
        'paid',
        'is_cancelled',
        'refund_status',
        'created_at',
    ]

    actions = [
        'mark_cod_as_paid',
        'mark_as_shipped',
        'mark_as_delivered',
    ]

    def get_amount_display(self, obj):
        return f"₹{obj.amount:,}/-"

    get_amount_display.short_description = "Amount"

    @admin.action(description="Mark selected COD orders as Cash Collected")
    def mark_cod_as_paid(self, request, queryset):

        collected_count = 0
        skipped_count = 0

        with transaction.atomic():

            for order in queryset.select_for_update():

                if (
                    order.payment_method != Order.PAYMENT_COD
                    or order.is_cancelled
                    or order.paid
                    or not order.inventory_deducted
                    or order.inventory_restored
                ):
                    skipped_count += 1
                    continue

                order.paid = True
                order.payment_status = 'Paid'
                order.order_status = Order.ORDER_PROCESSING

                order.save(update_fields=[
                    'paid',
                    'payment_status',
                    'order_status',
                ])

                OrderUpdate.objects.create(
                    order_id=order.order_id,
                    update_desc=(
                        'Cash on Delivery payment collected successfully. '
                        'Payment marked as paid by administrator.'
                    )
                )

                collected_count += 1

        if collected_count:
            self.message_user(
                request,
                f'{collected_count} COD order(s) marked as paid.',
                messages.SUCCESS
            )

        if skipped_count:
            self.message_user(
                request,
                (
                    f'{skipped_count} order(s) skipped because they are '
                    'not eligible for COD payment collection.'
                ),
                messages.WARNING
            )

    @admin.action(description="Mark selected orders as Shipped")
    def mark_as_shipped(self, request, queryset):

        shipped_count = 0
        skipped_count = 0

        with transaction.atomic():

            for order in queryset.select_for_update():

                if (
                    order.is_cancelled
                    or not order.paid
                    or order.order_status != Order.ORDER_PROCESSING
                ):
                    skipped_count += 1
                    continue

                order.order_status = Order.ORDER_SHIPPED
                order.save(update_fields=['order_status'])

                OrderUpdate.objects.create(
                    order_id=order.order_id,
                    update_desc='Your order has been shipped successfully.'
                )

                shipped_count += 1

        if shipped_count:
            self.message_user(
                request,
                f'{shipped_count} order(s) marked as shipped.',
                messages.SUCCESS
            )

        if skipped_count:
            self.message_user(
                request,
                (
                    f'{skipped_count} order(s) skipped because '
                    'they are unpaid, cancelled, or not processing.'
                ),
                messages.WARNING
            )

    @admin.action(description="Mark selected orders as Delivered")
    def mark_as_delivered(self, request, queryset):

        delivered_count = 0
        skipped_count = 0

        with transaction.atomic():

            for order in queryset.select_for_update():

                if (
                    order.is_cancelled
                    or not order.paid
                    or order.order_status != Order.ORDER_SHIPPED
                ):
                    skipped_count += 1
                    continue

                order.order_status = Order.ORDER_DELIVERED
                order.save(update_fields=['order_status'])

                OrderUpdate.objects.create(
                    order_id=order.order_id,
                    update_desc='Your order has been delivered successfully.'
                )

                delivered_count += 1

        if delivered_count:
            self.message_user(
                request,
                f'{delivered_count} order(s) marked as delivered.',
                messages.SUCCESS
            )

        if skipped_count:
            self.message_user(
                request,
                (
                    f'{skipped_count} order(s) skipped because '
                    'they are unpaid, cancelled, or not shipped.'
                ),
                messages.WARNING
            )


@admin.register(OrderUpdate)
class OrderUpdateAdmin(admin.ModelAdmin):

    list_display = [
        'update_id',
        'order_id',
        'update_desc',
        'timestamp',
    ]

    search_fields = [
        'update_desc',
        'order_id',
    ]

    list_filter = [
        'timestamp',
    ]

    readonly_fields = [
        'timestamp',
    ]
