import json
from rest_framework import serializers
from shop.models import Product, Order, OrderUpdate
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password

class ProductSerializer(serializers.ModelSerializer):

    class Meta:
        model = Product
        fields = [
            'id',
            'product_name',
            'category',
            'subcategory',
            'price',
            'desc',
            'pub_date',
            'image',
        ]


class OrderSerializer(serializers.ModelSerializer):

    class Meta:
        model = Order
        fields = [
            'order_id',
            'items_json',
            'amount',
            'created_at',
            'name',
            'email',
            'address',
            'city',
            'state',
            'zip_code',
            'phone',
            'payment_status',
            'paid',
        ]

        read_only_fields = [
            'order_id',
            'amount',
            'created_at',
            'payment_status',
            'paid',
        ]

    def validate_items_json(self, value):

        if not value.strip():
            raise serializers.ValidationError(
                "Order items cannot be empty."
            )

        try:
            cart = json.loads(value)

            if not isinstance(cart, dict) or not cart:
                raise serializers.ValidationError(
                    "Invalid cart data."
                )

            verified_items = {}
            total_amount = 0

            for cart_key, item in cart.items():

                if (
                    not isinstance(cart_key, str)
                    or not cart_key.startswith('pr')
                    or not cart_key[2:].isdigit()
                ):
                    raise serializers.ValidationError(
                        "Invalid product ID."
                    )

                if not isinstance(item, dict):
                    raise serializers.ValidationError(
                        "Invalid product details."
                    )

                product_id = int(cart_key[2:])
                quantity = item.get('qty')

                if (
                    type(quantity) is not int
                    or not 1 <= quantity <= 100
                ):
                    raise serializers.ValidationError(
                        "Invalid product quantity."
                    )

                product = Product.objects.get(id=product_id)

                if product.price <= 0:
                    raise serializers.ValidationError(
                        "Invalid product price."
                    )

                verified_items[cart_key] = {
                    'qty': quantity,
                    'name': product.product_name,
                    'price': product.price,
                }

                total_amount += quantity * product.price

            if total_amount <= 0:
                raise serializers.ValidationError(
                    "Invalid order amount."
                )

            self.verified_amount = total_amount

            return json.dumps(verified_items)

        except (ValueError, TypeError, json.JSONDecodeError):
            raise serializers.ValidationError(
                "Invalid cart data."
            )

        except Product.DoesNotExist:
            raise serializers.ValidationError(
                "One or more products do not exist."
            )

    def create(self, validated_data):

        user = self.context['request'].user

        validated_data['amount'] = self.verified_amount

        order = Order.objects.create(
            user=user,
            **validated_data
        )

        OrderUpdate.objects.create(
            order_id=order.order_id,
            update_desc='The order has been placed successfully'
        )

        return order


class OrderUpdateSerializer(serializers.ModelSerializer):

    class Meta:
        model = OrderUpdate
        fields = [
            'update_id',
            'order_id',
            'update_desc',
            'timestamp',
        ]


class RegisterSerializer(serializers.ModelSerializer):

    password = serializers.CharField(write_only=True)

    class Meta:
        model = User
        fields = [
            'username',
            'email',
            'password',
        ]

    def validate(self, attrs):
        user = User(
            username=attrs.get('username'),
            email=attrs.get('email', '')
        )

        validate_password(
            attrs['password'],
            user=user
        )

        return attrs

    def create(self, validated_data):

        user = User.objects.create_user(
            username=validated_data['username'],
            email=validated_data.get('email', ''),
            password=validated_data['password']
        )

        return user