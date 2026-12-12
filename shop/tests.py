
import json
import razorpay
from unittest.mock import Mock, patch
from django.test import override_settings
from django.contrib import admin
from django.contrib.auth.models import User
from django.db import transaction
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone
from .models import Order, OrderUpdate, Product
from .views import deduct_order_inventory, restore_order_inventory, initiate_full_refund
from .admin import OrdersAdmin


class OrderCancellationSecurityTests(TestCase):

    def setUp(self):
        self.customer_a = User.objects.create_user(
            username="customer_a",
            password="TestPassword123!"
        )

        self.customer_b = User.objects.create_user(
            username="customer_b",
            password="TestPassword123!"
        )

        self.order = Order.objects.create(
            user=self.customer_a,
            items_json="{}",
            amount=500,
            name="Customer A",
            email="customer_a@example.com",
            address="Test Address",
            city="Sambalpur",
            state="Odisha",
            zip_code="768004",
            payment_status="Pending",
            paid=False
        )

    def test_other_customer_cannot_cancel_order(self):
        self.client.login(
            username="customer_b",
            password="TestPassword123!"
        )

        response = self.client.post(
            reverse("CancelOrder", args=[self.order.order_id]),
            {"cancellation_reason": "Unauthorized cancellation"}
        )

        self.assertEqual(response.status_code, 404)

        self.order.refresh_from_db()

        self.assertFalse(self.order.is_cancelled)
        self.assertEqual(self.order.cancellation_reason, "")

    def test_other_customer_cannot_access_payment_page(self):
        self.client.login(
            username="customer_b",
            password="TestPassword123!"
        )

        response = self.client.get(
            reverse("payment"),
            {"order_id": self.order.order_id}
        )

        self.assertEqual(response.status_code, 403)

        self.assertContains(
            response,
            "Access denied.",
            status_code=403
        )

    def test_customer_can_cancel_own_order(self):
        self.client.login(
            username="customer_a",
            password="TestPassword123!"
        )

        response = self.client.post(
            reverse("CancelOrder", args=[self.order.order_id]),
            {"cancellation_reason": "Ordered by mistake"}
        )

        self.order.refresh_from_db()

        self.assertRedirects(
            response,
            reverse("OrderDetail", args=[self.order.order_id])
        )

        self.assertTrue(self.order.is_cancelled)

        self.assertEqual(
            self.order.cancellation_reason,
            "Ordered by mistake"
        )

        self.assertEqual(
            self.order.order_status,
            Order.ORDER_CANCELLED
        )

    def test_delivered_order_cannot_be_cancelled(self):
        self.order.order_status = Order.ORDER_DELIVERED
        self.order.save(update_fields=["order_status"])

        self.client.login(
            username="customer_a",
            password="TestPassword123!"
        )

        response = self.client.post(
            reverse("CancelOrder", args=[self.order.order_id]),
            {"cancellation_reason": "Changed my mind"}
        )

        self.order.refresh_from_db()

        self.assertRedirects(
            response,
            reverse("OrderDetail", args=[self.order.order_id])
        )

        self.assertFalse(self.order.is_cancelled)

        self.assertEqual(
            self.order.order_status,
            Order.ORDER_DELIVERED
        )

    def test_already_cancelled_order_cannot_be_cancelled_again(self):
        self.order.is_cancelled = True
        self.order.order_status = Order.ORDER_CANCELLED
        self.order.cancellation_reason = "Previous cancellation"
        self.order.save()

        self.client.login(
            username="customer_a",
            password="TestPassword123!"
        )

        response = self.client.post(
            reverse("CancelOrder", args=[self.order.order_id]),
            {"cancellation_reason": "Another reason"}
        )

        self.order.refresh_from_db()

        self.assertRedirects(
            response,
            reverse("OrderDetail", args=[self.order.order_id])
        )

        self.assertTrue(self.order.is_cancelled)

        self.assertEqual(
            self.order.cancellation_reason,
            "Previous cancellation"
        )

        self.assertEqual(
            self.order.order_status,
            Order.ORDER_CANCELLED
        )

    def test_shipped_order_cannot_be_cancelled(self):
        self.order.order_status = Order.ORDER_SHIPPED
        self.order.save(update_fields=["order_status"])

        self.client.login(
            username="customer_a",
            password="TestPassword123!"
        )

        response = self.client.post(
            reverse("CancelOrder", args=[self.order.order_id]),
            {"cancellation_reason": "Changed my mind"}
        )

        self.order.refresh_from_db()

        self.assertRedirects(
            response,
            reverse("OrderDetail", args=[self.order.order_id])
        )

        self.assertFalse(self.order.is_cancelled)

        self.assertEqual(
            self.order.order_status,
            Order.ORDER_SHIPPED
        )

    def test_cancellation_restores_deducted_stock(self):
        product = Product.objects.create(
            product_name="Cancellation Test Product",
            price=100,
            desc="Product for cancellation testing",
            pub_date=timezone.now(),
            stock_quantity=8
        )

        self.order.items_json = json.dumps({
            f"pr{product.id}": {
                "qty": 2,
                "name": product.product_name,
                "price": 100
            }
        })

        self.order.paid = True
        self.order.payment_status = "Paid"
        self.order.inventory_deducted = True
        self.order.save()

        self.client.login(
            username="customer_a",
            password="TestPassword123!"
        )

        with patch(
            "shop.views.initiate_full_refund",
            return_value=(True, "Refund status: pending.")
        ):
            response = self.client.post(
                reverse("CancelOrder", args=[self.order.order_id]),
                {"cancellation_reason": "Ordered by mistake"}
            )

        self.order.refresh_from_db()
        product.refresh_from_db()

        self.assertRedirects(
            response,
            reverse("OrderDetail", args=[self.order.order_id])
        )

        self.assertTrue(self.order.is_cancelled)
        self.assertTrue(self.order.inventory_restored)
        self.assertEqual(product.stock_quantity, 10)


class OrderStatusAdminTests(TestCase):

    def setUp(self):
        self.order = Order.objects.create(
            items_json="{}",
            amount=500,
            name="Test Customer",
            email="test@example.com",
            address="Test Address",
            city="Sambalpur",
            state="Odisha",
            zip_code="768004",
            payment_status="Paid",
            paid=True,
            order_status=Order.ORDER_PROCESSING
        )

        self.factory = RequestFactory()
        self.model_admin = OrdersAdmin(Order, admin.site)

    def run_admin_action(self, action_name):
        request = self.factory.post("/admin/")
        request._messages = Mock()

        queryset = Order.objects.filter(
            order_id=self.order.order_id
        )

        action = getattr(self.model_admin, action_name)
        action(request, queryset)

    def test_processing_order_can_be_shipped(self):
        self.run_admin_action("mark_as_shipped")

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.order_status,
            Order.ORDER_SHIPPED
        )

        self.assertTrue(
            OrderUpdate.objects.filter(
                order_id=self.order.order_id,
                update_desc__icontains="shipped"
            ).exists()
        )

    def test_shipped_order_can_be_delivered(self):
        self.order.order_status = Order.ORDER_SHIPPED
        self.order.save(update_fields=["order_status"])

        self.run_admin_action("mark_as_delivered")

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.order_status,
            Order.ORDER_DELIVERED
        )

    def test_unpaid_order_cannot_be_shipped(self):
        self.order.paid = False
        self.order.payment_status = "Pending"
        self.order.save()

        self.run_admin_action("mark_as_shipped")

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.order_status,
            Order.ORDER_PROCESSING
        )

    def test_cancelled_order_cannot_be_shipped(self):
        self.order.is_cancelled = True
        self.order.order_status = Order.ORDER_CANCELLED
        self.order.save()

        self.run_admin_action("mark_as_shipped")

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.order_status,
            Order.ORDER_CANCELLED
        )

    def test_processing_order_cannot_be_delivered_directly(self):
        self.run_admin_action("mark_as_delivered")

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.order_status,
            Order.ORDER_PROCESSING
        )


class InventoryDeductionTests(TestCase):

    def setUp(self):
        self.product = Product.objects.create(
            product_name="Test Product",
            price=100,
            desc="Product for inventory testing",
            pub_date=timezone.now(),
            stock_quantity=10
        )

        self.order = Order.objects.create(
            items_json=(
                f'{{"pr{self.product.id}": {{"qty": 2}}}}'
            ),
            amount=200,
            name="Test Customer",
            email="test@example.com",
            address="Test Address",
            city="Sambalpur",
            state="Odisha",
            zip_code="768004",
            payment_status="Paid",
            paid=True
        )

    def test_stock_is_deducted_for_paid_order(self):
        with transaction.atomic():
            deduct_order_inventory(self.order)

        self.product.refresh_from_db()
        self.order.refresh_from_db()

        self.assertEqual(self.product.stock_quantity, 8)
        self.assertTrue(self.order.inventory_deducted)

    def test_stock_is_not_deducted_twice(self):
        with transaction.atomic():
            deduct_order_inventory(self.order)

        with transaction.atomic():
            deduct_order_inventory(self.order)

        self.product.refresh_from_db()

        self.assertEqual(self.product.stock_quantity, 8)

    def test_insufficient_stock_does_not_deduct_any_stock(self):
        self.product.stock_quantity = 1
        self.product.save(update_fields=["stock_quantity"])

        with self.assertRaises(ValueError):
            with transaction.atomic():
                deduct_order_inventory(self.order)

        self.product.refresh_from_db()
        self.order.refresh_from_db()

        self.assertEqual(self.product.stock_quantity, 1)
        self.assertFalse(self.order.inventory_deducted)

    def test_unpaid_order_cannot_deduct_stock(self):
        self.order.paid = False
        self.order.payment_status = "Pending"
        self.order.save(update_fields=["paid", "payment_status"])

        with self.assertRaises(ValueError):
            with transaction.atomic():
                deduct_order_inventory(self.order)

        self.product.refresh_from_db()

        self.assertEqual(self.product.stock_quantity, 10)

    def test_stock_is_restored_after_cancellation(self):
        with transaction.atomic():
            deduct_order_inventory(self.order)

        with transaction.atomic():
            order = Order.objects.select_for_update().get(
                order_id=self.order.order_id
            )
            restore_order_inventory(order)

        self.product.refresh_from_db()
        self.order.refresh_from_db()

        self.assertEqual(self.product.stock_quantity, 10)
        self.assertTrue(self.order.inventory_restored)

    def test_stock_is_not_restored_twice(self):
        with transaction.atomic():
            deduct_order_inventory(self.order)

        with transaction.atomic():
            order = Order.objects.select_for_update().get(
                order_id=self.order.order_id
            )
            restore_order_inventory(order)

        with transaction.atomic():
            order = Order.objects.select_for_update().get(
                order_id=self.order.order_id
            )
            restore_order_inventory(order)

        self.product.refresh_from_db()

        self.assertEqual(self.product.stock_quantity, 10)


class RefundReliabilityTests(TestCase):

    def setUp(self):
        self.order = Order.objects.create(
            items_json="{}",
            amount=500,
            name="Refund Test Customer",
            email="refund@example.com",
            address="Test Address",
            city="Sambalpur",
            state="Odisha",
            zip_code="768004",
            payment_status="Paid",
            paid=True,
            is_cancelled=True,
            order_status=Order.ORDER_CANCELLED,
            razorpay_order_id="order_test123",
            razorpay_payment_id="pay_test123",
            refund_status=Order.REFUND_NOT_REQUIRED,
        )

        self.client_mock = Mock()
        self.client_mock.payment.fetch.return_value = {
            "id": "pay_test123",
            "status": "captured",
            "order_id": "order_test123",
            "amount": 50000,
            "currency": "INR",
        }

        self.client_mock.payment.fetch_multiple_refund.return_value = {
            "items": []
        }

    def refund_response(self, status="pending"):
        return {
            "id": "rfnd_test123",
            "payment_id": "pay_test123",
            "amount": 50000,
            "receipt": f"cancel-order-{self.order.order_id}",
            "status": status,
        }

    @patch("shop.views.get_razorpay_client")
    def test_uncaptured_payment_cannot_be_refunded(
        self, mock_get_client
    ):
        self.client_mock.payment.fetch.return_value = {
            "status": "authorized",
            "order_id": "order_test123",
            "amount": 50000,
            "currency": "INR",
        }
        mock_get_client.return_value = self.client_mock

        success, message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertFalse(success)
        self.assertFalse(
            self.client_mock.payment.refund.called
        )
        self.assertIsNone(
            self.order.refund_idempotency_key
        )

    @patch("shop.views.get_razorpay_client")
    def test_mismatched_payment_amount_cannot_be_refunded(
        self, mock_get_client
    ):
        self.client_mock.payment.fetch.return_value = {
            "status": "captured",
            "order_id": "order_test123",
            "amount": 10000,
            "currency": "INR",
        }
        mock_get_client.return_value = self.client_mock

        success, message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertFalse(success)
        self.client_mock.payment.refund.assert_not_called()
        self.assertIsNone(
            self.order.refund_idempotency_key
        )

    @patch("shop.views.get_razorpay_client")
    def test_legacy_initiating_refund_without_key_is_not_retried(
        self, mock_get_client
    ):
        self.order.refund_status = Order.REFUND_INITIATING
        self.order.refund_idempotency_key = None
        self.order.save(update_fields=[
            "refund_status",
            "refund_idempotency_key",
        ])

        mock_get_client.return_value = self.client_mock

        success, message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertFalse(success)
        self.assertIn("manual reconciliation", message.lower())
        self.assertIsNone(
            self.order.refund_idempotency_key
        )
        self.client_mock.payment.refund.assert_not_called()

    @patch("shop.views.get_razorpay_client")
    def test_first_refund_creates_and_persists_idempotency_key(
        self, mock_get_client
    ):
        mock_get_client.return_value = self.client_mock

        self.client_mock.payment.refund.return_value = (
            self.refund_response()
        )

        success, message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertTrue(success)
        self.assertIsNotNone(
            self.order.refund_idempotency_key
        )
        self.assertEqual(
            self.order.refund_status,
            Order.REFUND_PENDING
        )
        self.assertEqual(
            self.order.razorpay_refund_id,
            "rfnd_test123"
        )

        call_args = (
            self.client_mock.payment.refund.call_args
        )

        self.assertEqual(
            call_args.kwargs["headers"][
                "X-Refund-Idempotency"
            ],
            str(self.order.refund_idempotency_key)
        )

    @patch("shop.views.get_razorpay_client")
    def test_retry_reuses_same_key_and_payload(
        self, mock_get_client
    ):
        mock_get_client.return_value = self.client_mock

        self.client_mock.payment.refund.side_effect = [
            TimeoutError("Simulated network timeout"),
            self.refund_response()
        ]

        first_success, first_message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()
        original_key = self.order.refund_idempotency_key

        self.assertFalse(first_success)
        self.assertIsNotNone(original_key)
        self.assertEqual(
            self.order.refund_status,
            Order.REFUND_INITIATING
        )

        second_success, second_message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertTrue(second_success)
        self.assertEqual(
            self.order.refund_idempotency_key,
            original_key
        )

        refund_calls = (
            self.client_mock.payment.refund.call_args_list
        )

        self.assertEqual(len(refund_calls), 2)

        first_call = refund_calls[0]
        second_call = refund_calls[1]

        self.assertEqual(
            first_call.args[1],
            second_call.args[1]
        )

        self.assertEqual(
            first_call.kwargs["headers"][
                "X-Refund-Idempotency"
            ],
            second_call.kwargs["headers"][
                "X-Refund-Idempotency"
            ]
        )

    @patch("shop.views.get_razorpay_client")
    def test_existing_refund_is_reused_without_creating_another(
        self, mock_get_client
    ):
        mock_get_client.return_value = self.client_mock

        self.order.refund_idempotency_key = (
            __import__("uuid").uuid4()
        )
        self.order.refund_status = Order.REFUND_INITIATING
        self.order.save(update_fields=[
            "refund_idempotency_key",
            "refund_status"
        ])

        self.client_mock.payment.fetch_multiple_refund.return_value = {
            "items": [self.refund_response("processed")]
        }

        success, message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertTrue(success)
        self.assertEqual(
            self.order.razorpay_refund_id,
            "rfnd_test123"
        )
        self.assertEqual(
            self.order.refund_status,
            Order.REFUND_PROCESSED
        )

        self.client_mock.payment.refund.assert_not_called()

    @patch("shop.views.get_razorpay_client")
    def test_timeout_preserves_initiating_status_and_key(
        self, mock_get_client
    ):
        mock_get_client.return_value = self.client_mock

        self.client_mock.payment.refund.side_effect = (
            TimeoutError("Simulated timeout")
        )

        success, message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertFalse(success)
        self.assertEqual(
            self.order.refund_status,
            Order.REFUND_INITIATING
        )
        self.assertIsNotNone(
            self.order.refund_idempotency_key
        )
        self.assertFalse(
            self.order.razorpay_refund_id
        )

    @patch("shop.views.get_razorpay_client")
    def test_provider_failed_status_is_saved(
        self, mock_get_client
    ):
        mock_get_client.return_value = self.client_mock

        self.client_mock.payment.refund.return_value = (
            self.refund_response("failed")
        )

        success, message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertFalse(success)
        self.assertEqual(
            self.order.refund_status,
            Order.REFUND_FAILED
        )
        self.assertEqual(
            self.order.razorpay_refund_id,
            "rfnd_test123"
        )

    @patch("shop.views.get_razorpay_client")
    def test_wrong_payment_id_refund_response_is_rejected(
        self, mock_get_client
    ):
        mock_get_client.return_value = self.client_mock

        invalid_response = self.refund_response()
        invalid_response["payment_id"] = "pay_wrong123"

        self.client_mock.payment.refund.return_value = (
            invalid_response
        )

        success, message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertFalse(success)
        self.assertIsNone(self.order.razorpay_refund_id)
        self.assertNotEqual(
            self.order.refund_status,
            Order.REFUND_PENDING
        )

    @patch("shop.views.get_razorpay_client")
    def test_wrong_refund_amount_is_rejected(
        self, mock_get_client
    ):
        mock_get_client.return_value = self.client_mock

        invalid_response = self.refund_response()
        invalid_response["amount"] = 10000

        self.client_mock.payment.refund.return_value = (
            invalid_response
        )

        success, message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertFalse(success)
        self.assertIsNone(self.order.razorpay_refund_id)
        self.assertNotEqual(
            self.order.refund_status,
            Order.REFUND_PENDING
        )

    @patch("shop.views.get_razorpay_client")
    def test_wrong_refund_receipt_is_rejected(
        self, mock_get_client
    ):
        mock_get_client.return_value = self.client_mock

        invalid_response = self.refund_response()
        invalid_response["receipt"] = "cancel-order-99999"

        self.client_mock.payment.refund.return_value = (
            invalid_response
        )

        success, message = initiate_full_refund(
            self.order.order_id
        )

        self.order.refresh_from_db()

        self.assertFalse(success)
        self.assertIsNone(self.order.razorpay_refund_id)
        self.assertNotEqual(
            self.order.refund_status,
            Order.REFUND_PENDING
        )


class RazorpayPaymentVerificationTests(TestCase):

    def setUp(self):
        self.customer = User.objects.create_user(
            username="payment_customer",
            password="TestPassword123!"
        )

        self.order = Order.objects.create(
            user=self.customer,
            items_json="{}",
            amount=500,
            name="Payment Test Customer",
            email="payment@example.com",
            address="Test Address",
            city="Sambalpur",
            state="Odisha",
            zip_code="768004",
            payment_status="Pending",
            paid=False,
            payment_method=Order.PAYMENT_RAZORPAY,
            razorpay_order_id="order_test123"
        )

        self.client.login(
            username="payment_customer",
            password="TestPassword123!"
        )

    @override_settings(
        RAZORPAY_KEY_ID="test_key",
        RAZORPAY_KEY_SECRET="test_secret"
    )
    @patch("shop.views.get_razorpay_client")
    def test_invalid_signature_is_rejected(
        self, mock_get_client
    ):
        client_mock = Mock()

        client_mock.utility.verify_payment_signature.side_effect = (
            razorpay.errors.SignatureVerificationError(
                "Invalid signature"
            )
        )

        mock_get_client.return_value = client_mock

        response = self.client.post(
            reverse("payment_success"),
            {
                "razorpay_payment_id": "pay_test123",
                "razorpay_order_id": "order_test123",
                "razorpay_signature": "invalid_signature"
            }
        )

        self.order.refresh_from_db()

        self.assertEqual(response.status_code, 400)

        self.assertFalse(self.order.paid)
        self.assertEqual(
            self.order.payment_status,
            "Pending"
        )
        self.assertIsNone(self.order.razorpay_payment_id)

        client_mock.payment.fetch.assert_not_called()

    @override_settings(
        RAZORPAY_KEY_ID="test_key",
        RAZORPAY_KEY_SECRET="test_secret"
    )
    @patch("shop.views.get_razorpay_client")
    def test_duplicate_payment_callback_does_not_deduct_stock_twice(
        self, mock_get_client
    ):
        product = Product.objects.create(
            product_name="Razorpay Test Product",
            price=250,
            desc="Product for payment testing",
            pub_date=timezone.now(),
            stock_quantity=10
        )

        self.order.items_json = json.dumps({
            f"pr{product.id}": {
                "qty": 2,
                "name": product.product_name,
                "price": 250
            }
        })

        self.order.save(update_fields=["items_json"])

        client_mock = Mock()

        client_mock.payment.fetch.return_value = {
            "id": "pay_test123",
            "status": "captured",
            "order_id": "order_test123",
            "amount": 50000,
            "currency": "INR"
        }

        mock_get_client.return_value = client_mock

        payment_data = {
            "razorpay_payment_id": "pay_test123",
            "razorpay_order_id": "order_test123",
            "razorpay_signature": "valid_test_signature"
        }

        # First payment callback.
        first_response = self.client.post(
            reverse("payment_success"),
            payment_data
        )

        self.order.refresh_from_db()
        product.refresh_from_db()

        self.assertEqual(first_response.status_code, 200)
        self.assertTrue(self.order.paid)
        self.assertTrue(self.order.inventory_deducted)
        self.assertEqual(product.stock_quantity, 8)

        # Submit the same payment callback again.
        second_response = self.client.post(
            reverse("payment_success"),
            payment_data
        )

        self.order.refresh_from_db()
        product.refresh_from_db()

        self.assertEqual(second_response.status_code, 200)
        self.assertTrue(self.order.paid)
        self.assertTrue(self.order.inventory_deducted)
        self.assertEqual(product.stock_quantity, 8)
