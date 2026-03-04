from __future__ import annotations

from typing import List

from generated.models import (
    DiscountType,
    OrderItemResponse,
    OrderResponse,
    OrderStatus,
    ProductPageResponse,
    ProductResponse,
    ProductStatus,
    PromoCodeResponse,
)
from app import models


def to_product_response(product: models.Product) -> ProductResponse:
    return ProductResponse(
        id=product.id,
        name=product.name,
        description=product.description,
        price=product.price,
        stock=product.stock,
        category=product.category,
        status=ProductStatus(product.status.value),
        seller_id=product.seller_id,
        created_at=product.created_at,
        updated_at=product.updated_at,
    )


def to_product_page(items: List[models.Product], total: int, page: int, size: int) -> ProductPageResponse:
    return ProductPageResponse(
        items=[to_product_response(p) for p in items],
        totalElements=total,
        page=page,
        size=size,
    )


def to_order_item_response(item: models.OrderItem) -> OrderItemResponse:
    return OrderItemResponse(
        product_id=item.product_id,
        quantity=item.quantity,
        price_at_order=item.price_at_order,
    )


def to_order_response(order: models.Order) -> OrderResponse:
    return OrderResponse(
        id=order.id,
        user_id=order.user_id,
        status=OrderStatus(order.status.value),
        promo_code=order.promo_code.code if order.promo_code else None,
        total_amount=order.total_amount,
        discount_amount=order.discount_amount,
        items=[to_order_item_response(i) for i in order.items],
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


def to_promo_response(promo: models.PromoCode) -> PromoCodeResponse:
    return PromoCodeResponse(
        id=promo.id,
        code=promo.code,
        discount_type=DiscountType(promo.discount_type.value),
        discount_value=promo.discount_value,
        min_order_amount=promo.min_order_amount,
        max_uses=promo.max_uses,
        current_uses=promo.current_uses,
        valid_from=promo.valid_from,
        valid_until=promo.valid_until,
        active=promo.active,
    )
