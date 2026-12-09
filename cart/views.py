from rest_framework.views import APIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework import status

from products.models import Product

from .cart import Cart
from .serializers import (
    AddToCartSerializer,
    UpdateCartItemSerializer,
    CartItemSerializer,
)


class CartView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):

        cart = Cart(request)

        items = list(cart)

        serializer = CartItemSerializer(
            items,
            many=True
        )

        return Response({
            "items": serializer.data,
            "total_items": sum(item["quantity"] for item in items),
            "total_original_price": cart.total_original_price(),
            "total_discount": cart.total_discount(),
            "total_price": cart.total(),
        })


class CartAddItemView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):

        serializer = AddToCartSerializer(
            data=request.data
        )

        serializer.is_valid(
            raise_exception=True
        )

        product = serializer.validated_data["product"]

        color = serializer.validated_data["color"]

        quantity = serializer.validated_data["quantity"]

        if product.stock < quantity:

            return Response(
                {
                    "detail": "موجودی محصول کافی نیست."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        cart = Cart(request)

        try:

            cart.add(
                product=product,
                color=color,
                quantity=quantity
            )

        except ValueError as error:

            return Response(
                {
                    "detail": str(error)
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            {
                "message": "محصول با موفقیت به سبد خرید اضافه شد."
            },
            status=status.HTTP_201_CREATED
        )


class CartUpdateItemView(APIView):
    permission_classes = [AllowAny]

    def patch(self, request, product_id):

        serializer = UpdateCartItemSerializer(
            data=request.data
        )

        serializer.is_valid(
            raise_exception=True
        )

        quantity = serializer.validated_data[
            "quantity"
        ]
        color_id = serializer.validated_data["color_id"]

        cart = Cart(request)

        try:

            cart.update(
                product_id=product_id,
                color_id=color_id,
                quantity=quantity
            )

        except KeyError:

            return Response(
                {
                    "detail": "محصول در سبد خرید وجود ندارد."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        except ValueError as error:

            return Response(
                {
                    "detail": str(error)
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            {
                "message": "تعداد محصول تغییر کرد."
            }
        )


class CartDeleteItemView(APIView):
    permission_classes = [AllowAny]

    def delete(self, request, product_id):

        cart = Cart(request)

        try:
            color_id = int(request.query_params.get("color_id", ""))
            if color_id < 1:
                raise ValueError
        except (TypeError, ValueError):
            return Response({"color_id": ["شناسه رنگ معتبر لازم است."]}, status=status.HTTP_400_BAD_REQUEST)

        if cart._get_key(product_id, color_id) not in cart.cart:

            return Response(
                {
                    "detail": "محصول در سبد خرید وجود ندارد."
                },
                status=status.HTTP_404_NOT_FOUND
            )

        cart.delete(product_id, color_id)

        return Response(
            {
                "message": "محصول از سبد خرید حذف شد."
            }
        )


class CartClearView(APIView):
    permission_classes = [AllowAny]

    def delete(self, request):

        cart = Cart(request)

        cart.clear()

        return Response(
            {
                "message": "سبد خرید خالی شد."
            }
        )


