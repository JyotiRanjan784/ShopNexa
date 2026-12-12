import uuid
import json
import re
import hmac
import hashlib
from math import ceil
from datetime import timedelta
import razorpay
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm, PasswordChangeForm
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from .models import Product, Contact, Order, OrderUpdate
from .forms import CustomerProfileForm, OrderCancellationForm


def get_razorpay_client():
    return razorpay.Client(
        auth=(
            settings.RAZORPAY_KEY_ID,
            settings.RAZORPAY_KEY_SECRET
        )
    )


def user_can_access_order(request, order):
    if order.user_id:
        return (
            request.user.is_authenticated
            and order.user_id == request.user.id
        )

    guest_order_ids = request.session.get('guest_order_ids', [])

    return str(order.order_id) in {
        str(order_id) for order_id in guest_order_ids
    }


def get_order_status(order, updates=None):
    if order.is_cancelled:
        return Order.ORDER_CANCELLED

    return order.order_status


def is_order_delivered(order, updates=None):
    return (
        order.order_status == Order.ORDER_DELIVERED
        and not order.is_cancelled
    )


def deduct_order_inventory(order):
    if order.inventory_deducted:
        return

    if order.inventory_restored:
        raise ValueError("Inventory was already restored.")

    if (
            not order.paid
            and order.payment_method not in [
        Order.PAYMENT_COD,
        Order.PAYMENT_UPI
    ]
    ):
        raise ValueError(
            "Cannot deduct stock for this unpaid order."
        )

    try:
        items = json.loads(order.items_json)
    except (json.JSONDecodeError, TypeError):
        raise ValueError("Invalid order items.")

    if not isinstance(items, dict) or not items:
        raise ValueError("Invalid order items.")

    product_quantities = {}

    for key, item in items.items():
        if (
            not isinstance(key, str)
            or not key.startswith("pr")
            or not key[2:].isdigit()
        ):
            raise ValueError("Invalid product in order.")

        if not isinstance(item, dict):
            raise ValueError("Invalid order item.")

        quantity = item.get("qty")

        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Invalid product quantity.")

        product_id = int(key[2:])

        if product_id in product_quantities:
            raise ValueError("Duplicate products in order.")

        product_quantities[product_id] = quantity

    products = {
        product.id: product
        for product in Product.objects.select_for_update()
        .filter(id__in=product_quantities)
        .order_by("id")
    }

    if len(products) != len(product_quantities):
        raise ValueError("A product in this order no longer exists.")

    # Validate every product before changing any stock.
    for product_id, quantity in product_quantities.items():
        product = products[product_id]

        if product.stock_quantity < quantity:
            raise ValueError(
                f"Insufficient stock for {product.product_name}."
            )

    # Deduct stock only after all products pass validation.
    for product_id, quantity in product_quantities.items():
        products[product_id].stock_quantity -= quantity

    Product.objects.bulk_update(
        products.values(),
        ["stock_quantity"]
    )

    order.inventory_deducted = True
    order.save(update_fields=["inventory_deducted"])


def restore_order_inventory(order):
    if not order.inventory_deducted or order.inventory_restored:
        return

    try:
        items = json.loads(order.items_json)
    except (json.JSONDecodeError, TypeError):
        raise ValueError("Invalid order items.")

    if not isinstance(items, dict) or not items:
        raise ValueError("Invalid order items.")

    product_quantities = {}

    for key, item in items.items():
        if (
            not isinstance(key, str)
            or not key.startswith("pr")
            or not key[2:].isdigit()
        ):
            raise ValueError("Invalid product in order.")

        if not isinstance(item, dict):
            raise ValueError("Invalid order item.")

        quantity = item.get("qty")

        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Invalid product quantity.")

        product_id = int(key[2:])

        if product_id in product_quantities:
            raise ValueError("Duplicate products in order.")

        product_quantities[product_id] = quantity

    products = {
        product.id: product
        for product in Product.objects.select_for_update()
        .filter(id__in=product_quantities)
        .order_by("id")
    }

    if len(products) != len(product_quantities):
        raise ValueError("A product in this order no longer exists.")

    for product_id, quantity in product_quantities.items():
        products[product_id].stock_quantity += quantity

    Product.objects.bulk_update(
        products.values(),
        ["stock_quantity"]
    )

    order.inventory_restored = True
    order.save(update_fields=["inventory_restored"])




def initiate_full_refund(order_id):
    # STEP 1: Read the order and check basic eligibility.
    with transaction.atomic():
        order = Order.objects.select_for_update().get(
            order_id=order_id
        )

        if not order.paid or not order.is_cancelled:
            return False, 'Refund is not applicable to this order.'

        if not order.razorpay_payment_id:
            return False, 'Payment reference is missing.'

        payment_id = order.razorpay_payment_id
        razorpay_order_id = order.razorpay_order_id
        expected_amount = int(order.amount * 100)

        # Do not retry a known failed refund automatically.
        if (
            order.refund_idempotency_key
            and order.refund_status == Order.REFUND_FAILED
        ):
            return (
                False,
                'The previous refund attempt failed. '
                'Please reconcile it before retrying.'
            )

        # Do not retry ambiguous legacy attempts without a key.
        if (
            not order.razorpay_refund_id
            and not order.refund_idempotency_key
            and order.refund_status != Order.REFUND_NOT_REQUIRED
        ):
            return (
                False,
                'This refund needs manual reconciliation. '
                'No new refund request was sent.'
            )

    try:
        client = get_razorpay_client()

        # STEP 2: Verify the original payment BEFORE creating a key.
        payment = client.payment.fetch(payment_id)

        if (
            payment.get('status') != 'captured'
            or payment.get('order_id') != razorpay_order_id
            or payment.get('amount') != expected_amount
            or payment.get('currency') != 'INR'
        ):
            raise ValueError(
                'Razorpay payment verification failed.'
            )

        # STEP 3: Recheck the order and prepare the refund identity.
        with transaction.atomic():
            order = Order.objects.select_for_update().get(
                order_id=order_id
            )

            if (
                not order.paid
                or not order.is_cancelled
                or order.razorpay_payment_id != payment_id
                or order.razorpay_order_id != razorpay_order_id
                or int(order.amount * 100) != expected_amount
            ):
                return (
                    False,
                    'Order details changed during refund verification. '
                    'Please reconcile the refund.'
                )

            existing_refund_id = order.razorpay_refund_id

            if existing_refund_id:
                idempotency_key = None

            elif order.refund_idempotency_key:
                if order.refund_status == Order.REFUND_FAILED:
                    return (
                        False,
                        'The previous refund attempt failed. '
                        'Please reconcile it before retrying.'
                    )

                idempotency_key = str(
                    order.refund_idempotency_key
                )

            else:
                if order.refund_status != Order.REFUND_NOT_REQUIRED:
                    return (
                        False,
                        'This refund needs manual reconciliation. '
                        'No new refund request was sent.'
                    )

                idempotency_key = str(uuid.uuid4())

                order.refund_idempotency_key = uuid.UUID(
                    idempotency_key
                )
                order.refund_status = Order.REFUND_INITIATING

                order.save(update_fields=[
                    'refund_idempotency_key',
                    'refund_status'
                ])

        # STEP 4: Save a provider refund response in ShopNexa.

        def save_refund_response(refund):
            # Verify that Razorpay's response belongs to this order.
            if (
                refund.get('payment_id') != payment_id
                or refund.get('amount') != expected_amount
                or refund.get('receipt') != f'cancel-order-{order_id}'
            ):
                return (
                    False,
                    'Razorpay returned mismatched refund details. '
                    'Manual reconciliation is required.'
                )

            refund_id = refund.get('id')
            provider_status = (
                refund.get('status', '').lower()
            )

            if not refund_id:
                return (
                    False,
                    'Razorpay did not return a refund reference. '
                    'The result needs reconciliation.'
                )

            status_mapping = {
                'created': Order.REFUND_PENDING,
                'pending': Order.REFUND_PENDING,
                'processed': Order.REFUND_PROCESSED,
                'failed': Order.REFUND_FAILED,
            }

            final_status = status_mapping.get(
                provider_status,
                Order.REFUND_INITIATING
            )

            with transaction.atomic():
                saved_order = Order.objects.select_for_update().get(
                    order_id=order_id
                )

                if (
                    saved_order.razorpay_refund_id
                    and saved_order.razorpay_refund_id != refund_id
                ):
                    return (
                        False,
                        'A different refund reference already exists. '
                        'Manual reconciliation is required.'
                    )

                old_status = saved_order.refund_status
                old_refund_id = saved_order.razorpay_refund_id

                saved_order.razorpay_refund_id = refund_id
                saved_order.refund_status = final_status

                saved_order.save(update_fields=[
                    'razorpay_refund_id',
                    'refund_status'
                ])

                if (
                    old_status != final_status
                    or old_refund_id != refund_id
                ):
                    OrderUpdate.objects.create(
                        order_id=order_id,
                        update_desc=(
                            f'Refund status updated to {final_status}. '
                            f'Refund reference: {refund_id}'
                        )
                    )

            if final_status == Order.REFUND_FAILED:
                return (
                    False,
                    'Razorpay reports that the refund failed.'
                )

            if final_status == Order.REFUND_INITIATING:
                return (
                    False,
                    'Refund response received, but its status '
                    'needs reconciliation.'
                )

            return True, f'Refund status: {final_status}.'

        # STEP 5: If a refund ID already exists, fetch its latest status.
        if existing_refund_id:
            refund = client.payment.fetch_refund_id(
                payment_id,
                existing_refund_id
            )

            return save_refund_response(refund)

        # STEP 6: Look for a refund created by an earlier attempt.
        receipt = f'cancel-order-{order_id}'

        try:
            refund_collection = client.payment.fetch_multiple_refund(
                payment_id,
                {'count': 100}
            )

            refunds = refund_collection.get('items', [])

            matching_refund = next(
                (
                    refund for refund in refunds
                    if (
                        refund.get('receipt') == receipt
                        and refund.get('amount') == expected_amount
                        and refund.get('payment_id') == payment_id
                    )
                ),
                None
            )

            if matching_refund:
                return save_refund_response(matching_refund)

        except Exception as lookup_error:
            print(
                'RAZORPAY REFUND LOOKUP ERROR:',
                lookup_error
            )

        # STEP 7: Submit using the persisted idempotency key.
        refund_response = client.payment.refund(
            payment_id,
            {
                'amount': expected_amount,
                'receipt': receipt
            },
            headers={
                'X-Refund-Idempotency': idempotency_key
            }
        )

        return save_refund_response(refund_response)

    except Exception as e:
        print('RAZORPAY REFUND ERROR:', e)

        return (
            False,
            'Refund outcome could not be confirmed. '
            'The original refund key has been preserved. '
            'Please retry reconciliation or contact support.'
        )


def index(request):
    allProds = []

    categories = set(
        Product.objects.values_list('category', flat=True)
    )

    for cat in categories:
        prod = Product.objects.filter(category=cat)
        n = prod.count()
        nSlides = ceil(n / 4)

        allProds.append([
            prod,
            list(range(1, nSlides)),
            nSlides
        ])

    return render(
        request,
        'shop/index.html',
        {'allProds': allProds}
    )


def about(request):
    return render(request, 'shop/about.html')


def contact(request):
    if request.method == "POST":
        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip()
        phone = request.POST.get('phone', '').strip()
        desc = request.POST.get('desc', '').strip()

        contact_entry = Contact(
            name=name,
            email=email,
            phone=phone,
            desc=desc
        )

        try:
            contact_entry.full_clean()
            contact_entry.save()

            return render(
                request,
                'shop/contact.html',
                {'thank': True}
            )

        except ValidationError as e:
            return render(
                request,
                'shop/contact.html',
                {
                    'thank': False,
                    'errors': e.messages
                }
            )

    return render(
        request,
        'shop/contact.html',
        {'thank': False}
    )


def tracker(request):
    if request.method == "POST":
        tracking_method = request.POST.get(
            'tracking_method',
            'token'
        ).strip()

        order = None

        if tracking_method == 'token':
            tracking_token = request.POST.get(
                'tracking_token',
                ''
            ).strip()

            if not tracking_token:
                return JsonResponse({
                    'success': False,
                    'message': 'Please enter your tracking token.'
                }, status=400)

            try:
                order = Order.objects.get(
                    tracking_token=tracking_token
                )
            except (
                Order.DoesNotExist,
                ValidationError,
                ValueError
            ):
                order = None

        elif tracking_method == 'order':
            order_id = request.POST.get(
                'order_id',
                ''
            ).strip()

            email = request.POST.get(
                'email',
                ''
            ).strip()

            if not order_id or not email:
                return JsonResponse({
                    'success': False,
                    'message': 'Please enter both Order ID and email.'
                }, status=400)

            try:
                order = Order.objects.get(
                    order_id=order_id,
                    email__iexact=email
                )
            except (
                Order.DoesNotExist,
                ValidationError,
                ValueError
            ):
                order = None

        else:
            return JsonResponse({
                'success': False,
                'message': 'Invalid tracking method.'
            }, status=400)

        if order is None:
            return JsonResponse({
                'success': False,
                'message': 'Order not found. Please check your details.'
            }, status=404)

        updates_qs = OrderUpdate.objects.filter(
            order_id=order.order_id
        ).order_by('timestamp')

        updates = [
            {
                'text': item.update_desc,
                'time': item.timestamp.isoformat()
            }
            for item in updates_qs
        ]

        is_delivered = is_order_delivered(order, updates_qs)
        order_date = timezone.localtime(order.created_at)

        estimated_delivery_date = (
            order_date + timedelta(days=5)
        ).date().isoformat()

        return JsonResponse({
            'success': True,
            'order_id': order.order_id,
            'payment_status': order.payment_status,
            'order_status': get_order_status(order, updates_qs),
            'is_cancelled': order.is_cancelled,
            'refund_status': order.refund_status,
            'amount': str(order.amount),
            'items': order.items_json,
            'updates': updates,
            'estimated_delivery_date': estimated_delivery_date,
            'is_delivered': is_delivered
        })

    return render(request, 'shop/tracker.html')


def searchMatch(query, item):
    query = query.lower().strip()

    if not query:
        return False

    return (
        query in item.product_name.lower()
        or query in item.category.lower()
        or query in item.subcategory.lower()
        or query in item.desc.lower()
    )


def search(request):
    query = request.GET.get('search', '').strip()
    allProds = []

    if query:
        prod = Product.objects.filter(
            Q(product_name__icontains=query)
            | Q(category__icontains=query)
            | Q(subcategory__icontains=query)
            | Q(desc__icontains=query)
        )

        n = prod.count()
        nSlides = ceil(n / 4)

        if n > 0:
            allProds.append([
                prod,
                list(range(1, nSlides)),
                nSlides
            ])

    return render(
        request,
        'shop/search.html',
        {
            'allProds': allProds,
            'query': query
        }
    )


def productView(request, myid):
    product = get_object_or_404(Product, id=myid)

    return render(
        request,
        'shop/prodView.html',
        {'product': product}
    )



@login_required(login_url='Login')
def checkout(request):
    if request.method == "POST":
        items_json = request.POST.get('items_json', '').strip()

        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip()
        address = request.POST.get('address', '').strip()
        city = request.POST.get('city', '').strip()
        state = request.POST.get('state', '').strip()
        zip_code = request.POST.get('zip_code', '').strip()
        phone = request.POST.get('phone', '').strip()

        payment_method = request.POST.get(
            'payment_method',
            Order.PAYMENT_RAZORPAY
        ).strip().lower()

        errors = []

        form_data = {
            'name': name,
            'email': email,
            'address': address,
            'city': city,
            'state': state,
            'zip_code': zip_code,
            'phone': phone,
            'payment_method': payment_method,
        }

        required_fields = {
            'Name': name,
            'Email': email,
            'Address': address,
            'City': city,
            'State': state,
            'PIN Code': zip_code,
            'Phone Number': phone,
        }

        for field, value in required_fields.items():
            if not value:
                errors.append(f'{field} is required.')

        if payment_method not in {
            Order.PAYMENT_RAZORPAY,
            Order.PAYMENT_COD,
            Order.PAYMENT_UPI,
        }:
            errors.append('Please select a valid payment method.')

        field_limits = {
            'Name': (name, 50),
            'Email': (email, 70),
            'Address': (address, 200),
            'City': (city, 50),
            'State': (state, 50),
            'PIN Code': (zip_code, 6),
            'Phone Number': (phone, 15),
        }

        for field, (value, limit) in field_limits.items():
            if len(value) > limit:
                errors.append(
                    f'{field} cannot exceed {limit} characters.'
                )

        if email:
            try:
                validate_email(email)
            except ValidationError:
                errors.append('Please enter a valid email address.')

        if zip_code and not re.fullmatch(r'\d{6}', zip_code):
            errors.append('Please enter a valid 6-digit PIN code.')

        if errors:
            return render(
                request,
                'shop/checkout.html',
                {
                    'thank': False,
                    'errors': errors,
                    'form_data': form_data,
                }
            )

        if not items_json:
            return render(
                request,
                'shop/checkout.html',
                {
                    'thank': False,
                    'errors': [
                        'Your cart is empty. Please add products first.'
                    ],
                    'form_data': form_data,
                }
            )

        try:
            cart = json.loads(items_json)

            if not isinstance(cart, dict) or not cart:
                raise ValueError('Invalid or empty cart.')

            if len(cart) > 50:
                raise ValueError(
                    'Too many different products in your cart.'
                )

            product_ids = []
            cart_items = []

            for cart_key, item in cart.items():
                if (
                    not isinstance(cart_key, str)
                    or not cart_key.startswith('pr')
                ):
                    raise ValueError('Invalid product in cart.')

                product_id_text = cart_key[2:]

                if not product_id_text.isdigit():
                    raise ValueError('Invalid product ID.')

                product_id = int(product_id_text)

                if (
                    product_id < 1
                    or str(product_id) != product_id_text
                ):
                    raise ValueError('Invalid product ID.')

                if not isinstance(item, dict):
                    raise ValueError('Invalid cart item.')

                quantity = item.get('qty')

                if (
                    type(quantity) is not int
                    or not 1 <= quantity <= 100
                ):
                    raise ValueError('Invalid product quantity.')

                product_ids.append(product_id)
                cart_items.append((
                    cart_key,
                    product_id,
                    quantity
                ))

            if len(product_ids) != len(set(product_ids)):
                raise ValueError(
                    'Duplicate products found in cart.'
                )

            products = Product.objects.in_bulk(product_ids)

            if len(products) != len(product_ids):
                raise ValueError(
                    'One or more products are no longer available.'
                )

            verified_items = {}
            amount = 0

            for cart_key, product_id, quantity in cart_items:
                product = products[product_id]

                if quantity > product.stock_quantity:
                    raise ValueError(
                        f'Only {product.stock_quantity} units of '
                        f'{product.product_name} are available.'
                    )

                if product.price < 0:
                    raise ValueError(
                        f'Invalid price for {product.product_name}.'
                    )

                verified_items[cart_key] = {
                    'qty': quantity,
                    'name': product.product_name,
                    'price': product.price,
                }

                amount += quantity * product.price

            if amount <= 0:
                raise ValueError(
                    'The order amount must be greater than zero.'
                )

            # Create the order and deduct inventory atomically.
            with transaction.atomic():
                order = Order.objects.create(
                    items_json=json.dumps(verified_items),
                    name=name,
                    amount=amount,
                    email=email,
                    address=address,
                    city=city,
                    state=state,
                    zip_code=zip_code,
                    phone=phone,
                    user=request.user,
                    payment_method=payment_method,
                )

                # COD and Manual UPI deduct stock at order creation.
                # Razorpay continues to deduct stock after verified payment.
                if payment_method in {
                    Order.PAYMENT_COD,
                    Order.PAYMENT_UPI,
                }:
                    deduct_order_inventory(order)

                if payment_method == Order.PAYMENT_COD:
                    update_message = (
                        'Cash on Delivery order placed successfully. '
                        'Payment is pending until cash is collected.'
                    )
                elif payment_method == Order.PAYMENT_UPI:
                    update_message = (
                        'Manual UPI order placed successfully. '
                        'Payment is pending admin verification.'
                    )
                else:
                    update_message = (
                        'The order has been placed successfully. '
                        'Awaiting Razorpay payment.'
                    )

                OrderUpdate.objects.create(
                    order_id=order.order_id,
                    update_desc=update_message
                )

        except (
            json.JSONDecodeError,
            ValueError,
            TypeError
        ) as e:
            return render(
                request,
                'shop/checkout.html',
                {
                    'thank': False,
                    'errors': [str(e)],
                    'form_data': form_data,
                }
            )

        # Keep the existing Razorpay payment flow unchanged.
        if payment_method == Order.PAYMENT_RAZORPAY:
            return redirect(
                f'/shop/payment/?order_id={order.order_id}'
            )

        # COD and Manual UPI do not go through Razorpay.
        return redirect(
            f'/shop/checkout/?order_id={order.order_id}'
        )

    order_id = request.GET.get('order_id')
    order = None

    if order_id:
        order = Order.objects.filter(
            order_id=order_id,
            user=request.user
        ).first()

    return render(
        request,
        'shop/checkout.html',
        {
            'thank': bool(order),
            'order_id': order.order_id if order else None,
            'payment_method': (
                order.payment_method if order else None
            ),
        }
    )


def payment(request):
    order_id = request.GET.get('order_id')

    if not order_id:
        return HttpResponse('Order ID is missing.', status=400)

    try:
        order = Order.objects.get(order_id=order_id)
    except (Order.DoesNotExist, ValueError):
        return HttpResponse('Order not found.', status=404)

    if not user_can_access_order(request, order):
        return HttpResponse('Access denied.', status=403)

    # Allow Razorpay orders only.
    if order.payment_method != Order.PAYMENT_RAZORPAY:
        return HttpResponse(
            'This order does not use Razorpay.',
            status=400
        )

    if order.is_cancelled:
        return HttpResponse(
            'This order has been cancelled and cannot be paid.',
            status=400
        )

    if order.paid:
        return HttpResponse(
            'This order has already been paid.',
            status=400
        )

    if (
        not settings.RAZORPAY_KEY_ID
        or not settings.RAZORPAY_KEY_SECRET
    ):
        return HttpResponse(
            'Payment configuration is missing. Please contact support.',
            status=500
        )

    amount_paise = int(order.amount * 100)

    if amount_paise <= 0:
        return HttpResponse('Invalid payment amount.', status=400)

    try:
        client = get_razorpay_client()

        if not order.razorpay_order_id:
            razorpay_order = client.order.create({
                'amount': amount_paise,
                'currency': 'INR',
                'receipt': f'order_{order.order_id}',
            })

            order.razorpay_order_id = razorpay_order['id']

        order.payment_status = 'Pending'

        order.save(update_fields=[
            'razorpay_order_id',
            'payment_status'
        ])

    except Exception as e:
        print('RAZORPAY ORDER CREATION ERROR:', e)

        return HttpResponse(
            'Unable to initialize payment. Please try again.',
            status=502
        )

    context = {
        'key': settings.RAZORPAY_KEY_ID,
        'amount': amount_paise,
        'amount_rupees': order.amount,
        'order_id': order.razorpay_order_id,
        'name': order.name,
        'email': order.email,
        'phone': order.phone,
    }

    return render(request, 'shop/payment.html', context)



@require_POST
def payment_success(request):
    razorpay_payment_id = request.POST.get(
        'razorpay_payment_id', ''
    ).strip()

    razorpay_order_id = request.POST.get(
        'razorpay_order_id', ''
    ).strip()

    razorpay_signature = request.POST.get(
        'razorpay_signature', ''
    ).strip()

    if not all([
        razorpay_payment_id,
        razorpay_order_id,
        razorpay_signature
    ]):
        return HttpResponse(
            'Payment verification failed: missing payment details.',
            status=400
        )

    if (
        not settings.RAZORPAY_KEY_ID
        or not settings.RAZORPAY_KEY_SECRET
    ):
        return HttpResponse(
            'Payment configuration is missing.',
            status=500
        )

    try:
        client = get_razorpay_client()

        client.utility.verify_payment_signature({
            'razorpay_order_id': razorpay_order_id,
            'razorpay_payment_id': razorpay_payment_id,
            'razorpay_signature': razorpay_signature,
        })

        payment_details = client.payment.fetch(
            razorpay_payment_id
        )

        expected_amount = int(
            payment_details.get('amount', 0)
        )

        cancelled_order_id = None
        process_inventory = False

        # STEP 1: Verify and persist the captured payment.
        with transaction.atomic():
            order = Order.objects.select_for_update().get(
                razorpay_order_id=razorpay_order_id
            )

            if not user_can_access_order(request, order):
                return HttpResponse('Access denied.', status=403)

            if order.payment_method != Order.PAYMENT_RAZORPAY:
                return HttpResponse(
                    'This order does not use Razorpay. Payment verification rejected.',
                    status=400
                )

            expected_order_amount = int(order.amount * 100)

            if (
                payment_details.get('order_id') != razorpay_order_id
                or expected_amount != expected_order_amount
                or payment_details.get('currency') != 'INR'
            ):
                return HttpResponse(
                    'Payment details do not match this order.',
                    status=400
                )

            if order.paid:
                if order.razorpay_payment_id != razorpay_payment_id:
                    return HttpResponse(
                        'This order has already been paid using another payment.',
                        status=409
                    )

            else:
                payment_status = payment_details.get('status')

                if payment_status == 'authorized':
                    capture_response = client.payment.capture(
                        razorpay_payment_id,
                        expected_order_amount
                    )

                    payment_status = capture_response.get('status')

                    if payment_status != 'captured':
                        payment_details = client.payment.fetch(
                            razorpay_payment_id
                        )

                        payment_status = payment_details.get('status')

                if payment_status != 'captured':
                    return HttpResponse(
                        (
                            'Payment has not been captured. '
                            f'Current payment status: {payment_status}.'
                        ),
                        status=409
                    )

                order.razorpay_payment_id = razorpay_payment_id
                order.razorpay_signature = razorpay_signature
                order.payment_status = 'Paid'
                order.paid = True

                if not order.is_cancelled:
                    order.order_status = Order.ORDER_PROCESSING

                order.save(update_fields=[
                    'razorpay_payment_id',
                    'razorpay_signature',
                    'payment_status',
                    'paid',
                    'order_status'
                ])

            if order.is_cancelled:
                cancelled_order_id = order.order_id

            elif not order.inventory_deducted:
                process_inventory = True

            else:
                return render(
                    request,
                    'shop/payment_success.html',
                    {'order': order}
                )

        # STEP 2: Refund if the order was already cancelled.
        if cancelled_order_id:
            success, refund_message = initiate_full_refund(
                cancelled_order_id
            )

            return HttpResponse(
                (
                    'Payment was captured for an order that had '
                    'already been cancelled. ' + refund_message
                ),
                status=409
            )

        # STEP 3: Deduct inventory in a separate transaction.
        if process_inventory:
            try:
                with transaction.atomic():
                    order = Order.objects.select_for_update().get(
                        razorpay_order_id=razorpay_order_id
                    )

                    if order.is_cancelled:
                        cancelled_order_id = order.order_id

                    elif (
                        order.paid
                        and order.razorpay_payment_id == razorpay_payment_id
                    ):
                        deduct_order_inventory(order)

                    else:
                        raise ValueError(
                            'Order payment state changed unexpectedly.'
                        )

                if cancelled_order_id:
                    success, refund_message = initiate_full_refund(
                        cancelled_order_id
                    )

                    return HttpResponse(
                        (
                            'Payment was captured, but the order was '
                            'cancelled during payment processing. '
                            + refund_message
                        ),
                        status=409
                    )

            except ValueError as inventory_error:
                print(
                    'SHOPNEXA INVENTORY ERROR:',
                    inventory_error
                )

                # STEP 4: Preserve payment record and cancel the order.
                with transaction.atomic():
                    order = Order.objects.select_for_update().get(
                        razorpay_order_id=razorpay_order_id
                    )

                    if not order.is_cancelled:
                        order.is_cancelled = True
                        order.order_status = Order.ORDER_CANCELLED

                        order.save(update_fields=[
                            'is_cancelled',
                            'order_status'
                        ])

                    cancelled_order_id = order.order_id

                # STEP 5: Initiate a full refund after transaction commits.
                success, refund_message = initiate_full_refund(
                    cancelled_order_id
                )

                return HttpResponse(
                    (
                        'Payment was captured, but the order could '
                        'not be fulfilled because inventory validation '
                        'failed. The order has been cancelled. '
                        + refund_message
                    ),
                    status=409
                )

        # STEP 6: Show success after inventory is deducted.
        order = Order.objects.get(
            razorpay_order_id=razorpay_order_id
        )

        return render(
            request,
            'shop/payment_success.html',
            {'order': order}
        )

    except Order.DoesNotExist:
        return HttpResponse('Order not found.', status=404)

    except razorpay.errors.SignatureVerificationError:
        return HttpResponse(
            'Payment verification failed: invalid signature.',
            status=400
        )

    except Exception as e:
        print('RAZORPAY PAYMENT SUCCESS ERROR:', e)

        return HttpResponse(
            (
                'Payment processing failed. '
                'Please contact support if money was deducted.'
            ),
            status=500
        )



@require_POST
def payment_failed(request):
    razorpay_order_id = request.POST.get(
        'razorpay_order_id',
        ''
    ).strip()

    razorpay_payment_id = request.POST.get(
        'razorpay_payment_id',
        ''
    ).strip()

    if not razorpay_order_id or not razorpay_payment_id:
        return JsonResponse({
            'success': False,
            'message': 'Missing payment details.'
        }, status=400)

    try:
        order = Order.objects.get(
            razorpay_order_id=razorpay_order_id
        )
    except Order.DoesNotExist:
        return JsonResponse({
            'success': False,
            'message': 'Order not found.'
        }, status=404)

    if not user_can_access_order(request, order):
        return JsonResponse({
            'success': False,
            'message': 'Access denied.'
        }, status=403)

    if order.payment_method != Order.PAYMENT_RAZORPAY:
        return JsonResponse({
            'success': False,
            'message': 'This order does not use Razorpay.'
        }, status=400)

    try:
        client = get_razorpay_client()

        payment_details = client.payment.fetch(
            razorpay_payment_id
        )

        expected_amount = int(order.amount * 100)

        if (
            payment_details.get('order_id') != razorpay_order_id
            or int(payment_details.get('amount', 0)) != expected_amount
            or payment_details.get('currency') != 'INR'
        ):
            return JsonResponse({
                'success': False,
                'message': 'Payment details do not match.'
            }, status=400)

        if payment_details.get('status') != 'failed':
            return JsonResponse({
                'success': False,
                'message': (
                    'Razorpay has not confirmed this payment as failed.'
                )
            }, status=409)

        with transaction.atomic():
            order = Order.objects.select_for_update().get(
                order_id=order.order_id
            )

            if order.payment_method != Order.PAYMENT_RAZORPAY:
                return JsonResponse({
                    'success': False,
                    'message': 'This order does not use Razorpay.'
                }, status=400)

            if order.paid:
                return JsonResponse({
                    'success': False,
                    'message': 'This order is already paid.'
                }, status=409)

            order.payment_status = 'Failed'
            order.save(update_fields=['payment_status'])

        return JsonResponse({
            'success': True,
            'message': 'Failed payment status updated. You can retry.'
        })

    except Exception as e:
        print('RAZORPAY PAYMENT FAILURE ERROR:', e)

        return JsonResponse({
            'success': False,
            'message': 'Unable to verify payment status.'
        }, status=500)



def register(request):
    if request.user.is_authenticated:
        return redirect('CustomerDashboard')

    if request.method == 'POST':
        form = UserCreationForm(request.POST)

        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect('CustomerDashboard')
    else:
        form = UserCreationForm()

    return render(
        request,
        'shop/register.html',
        {'form': form}
    )


@login_required
def dashboard(request):
    orders = list(
        Order.objects.filter(
            user=request.user
        ).order_by('-created_at')
    )

    total_orders = len(orders)

    paid_orders = sum(
        1 for order in orders if order.paid
    )

    total_spent = sum(
        order.amount
        for order in orders
        if (
            order.paid
            and order.refund_status != Order.REFUND_PROCESSED
        )
    )

    order_ids = [
        order.order_id for order in orders
    ]

    updates_by_order = {}

    all_updates = OrderUpdate.objects.filter(
        order_id__in=order_ids
    ).order_by('timestamp')

    for update in all_updates:
        updates_by_order.setdefault(
            update.order_id,
            []
        ).append(update)

    for order in orders:
        order.order_status = get_order_status(
            order,
            updates_by_order.get(order.order_id, [])
        )

    context = {
        'orders': orders,
        'total_orders': total_orders,
        'paid_orders': paid_orders,
        'total_spent': total_spent,
    }

    return render(
        request,
        'shop/dashboard.html',
        context
    )


@login_required
def order_detail(request, order_id):
    order = get_object_or_404(
        Order,
        order_id=order_id,
        user=request.user
    )

    try:
        items = json.loads(order.items_json)
    except (json.JSONDecodeError, TypeError):
        items = {}

    updates = list(
        OrderUpdate.objects.filter(
            order_id=order.order_id
        ).order_by('-timestamp')
    )

    is_delivered = is_order_delivered(order, updates)

    can_cancel = (
        not order.is_cancelled
        and order.order_status not in [
            Order.ORDER_SHIPPED,
            Order.ORDER_DELIVERED
        ]
    )

    order_status = get_order_status(order, updates)

    context = {
        'order': order,
        'items': items,
        'updates': updates,
        'is_delivered': is_delivered,
        'can_cancel': can_cancel,
        'order_status': order_status,
    }

    return render(
        request,
        'shop/order_detail.html',
        context
    )



@login_required
def cancel_order(request, order_id):
    if request.method != 'POST':
        return HttpResponse(
            'Invalid request method.',
            status=405
        )

    form = OrderCancellationForm(request.POST)

    if not form.is_valid():
        messages.error(
            request,
            'Please provide a valid cancellation reason.'
        )
        return redirect(
            'OrderDetail',
            order_id=order_id
        )

    try:
        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update(),
                order_id=order_id,
                user=request.user
            )

            if order.is_cancelled:
                messages.error(
                    request,
                    'This order has already been cancelled.'
                )
                return redirect(
                    'OrderDetail',
                    order_id=order.order_id
                )

            if order.order_status in [
                Order.ORDER_SHIPPED,
                Order.ORDER_DELIVERED
            ]:
                messages.error(
                    request,
                    'A shipped or delivered order cannot be cancelled.'
                )
                return redirect(
                    'OrderDetail',
                    order_id=order.order_id
                )

            if (
                order.inventory_deducted
                and not order.inventory_restored
            ):
                restore_order_inventory(order)

            order.is_cancelled = True
            order.order_status = Order.ORDER_CANCELLED

            order.cancellation_reason = (
                form.cleaned_data['cancellation_reason']
            )

            order.cancelled_at = timezone.now()

            order.save(update_fields=[
                'is_cancelled',
                'order_status',
                'cancellation_reason',
                'cancelled_at'
            ])

            OrderUpdate.objects.create(
                order_id=order.order_id,
                update_desc=(
                    'Order cancelled by customer. '
                    f'Reason: {order.cancellation_reason}'
                )
            )

            paid_order = order.paid
            payment_method = order.payment_method
            saved_order_id = order.order_id

    except ValueError as e:
        print('SHOPNEXA INVENTORY RESTORATION ERROR:', e)

        messages.error(
            request,
            (
                'Cancellation could not be completed because '
                'inventory restoration failed. Please contact support.'
            )
        )

        return redirect(
            'OrderDetail',
            order_id=order_id
        )

    # Handle refunds according to the payment method.
    if paid_order:
        if payment_method == Order.PAYMENT_RAZORPAY:
            success, refund_message = initiate_full_refund(
                saved_order_id
            )

            if success:
                messages.success(
                    request,
                    f'Your order has been cancelled. {refund_message}'
                )
            else:
                messages.warning(
                    request,
                    (
                        'Your order has been cancelled, but the refund '
                        'could not be confirmed automatically. '
                        'Please contact support. ' + refund_message
                    )
                )

        else:
            messages.warning(
                request,
                (
                    'Your order has been cancelled. Since this order '
                    'was not paid through Razorpay, its refund requires '
                    'manual processing by the administrator.'
                )
            )

    else:
        messages.success(
            request,
            'Your order has been cancelled successfully.'
        )

    return redirect(
        'OrderDetail',
        order_id=saved_order_id
    )


@login_required
def edit_profile(request):
    if request.method == 'POST':
        form = CustomerProfileForm(
            request.POST,
            instance=request.user
        )

        if form.is_valid():
            form.save()

            messages.success(
                request,
                'Your profile has been updated successfully.'
            )

            return redirect('CustomerDashboard')

    else:
        form = CustomerProfileForm(
            instance=request.user
        )

    return render(
        request,
        'shop/edit_profile.html',
        {'form': form}
    )


@login_required
def change_password(request):
    if request.method == 'POST':
        form = PasswordChangeForm(
            user=request.user,
            data=request.POST
        )

        if form.is_valid():
            user = form.save()

            update_session_auth_hash(
                request,
                user
            )

            messages.success(
                request,
                'Your password has been changed successfully.'
            )

            return redirect('CustomerDashboard')

    else:
        form = PasswordChangeForm(
            user=request.user
        )

    return render(
        request,
        'shop/change_password.html',
        {'form': form}
    )


@csrf_exempt
def razorpay_webhook(request):
    if request.method != 'POST':
        return JsonResponse(
            {'error': 'Invalid request method'},
            status=405
        )

    webhook_secret = settings.RAZORPAY_WEBHOOK_SECRET

    if not webhook_secret:
        return JsonResponse(
            {'error': 'Webhook secret is not configured'},
            status=500
        )

    received_signature = request.headers.get(
        'X-Razorpay-Signature',
        ''
    )

    expected_signature = hmac.new(
        webhook_secret.encode('utf-8'),
        request.body,
        hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(
        expected_signature,
        received_signature
    ):
        return JsonResponse(
            {'error': 'Invalid webhook signature'},
            status=400
        )

    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse(
            {'error': 'Invalid JSON'},
            status=400
        )

    event = payload.get('event')

    print('Razorpay Webhook Event:', event)

    return JsonResponse({
        'status': 'success',
        'event': event
    })
