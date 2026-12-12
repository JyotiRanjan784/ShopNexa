from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from shop.models import Product, Order, OrderUpdate
from .serializers import (
    ProductSerializer,
    OrderSerializer,
    OrderUpdateSerializer,
    RegisterSerializer
)

class ProductViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer
    permission_classes = [AllowAny]


class OrderViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Order.objects.filter(user=self.request.user)

class OrderUpdateViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = OrderUpdate.objects.all()
    serializer_class = OrderUpdateSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return OrderUpdate.objects.filter(
            order_id__in=Order.objects.filter(
                user=self.request.user
            ).values_list('order_id', flat=True)
        )


@extend_schema(
    request=RegisterSerializer,
    responses={
        201: {
            "type": "object",
            "properties": {
                "message": {"type": "string"}
            }
        },
        400: RegisterSerializer,
    }
)
class RegisterView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)

        if serializer.is_valid():
            serializer.save()

            return Response(
                {"message": "User registered successfully"},
                status=status.HTTP_201_CREATED
            )

        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST
        )
