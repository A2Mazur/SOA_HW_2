from __future__ import annotations

import os
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Dict, List, Tuple

from sqlalchemy.orm import Session

from generated.models import OrderCreate, OrderUpdate
from app.exceptions import ApiError
from app.mappers import to_order_response
from app.models import (
    DiscountType,
    OperationType,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    ProductStatus,
    PromoCode,
    Role,
    UserOperation,
)
from app.security import AuthUser

RATE_LIMIT_MINUTES = int(os.getenv("ORDER_RATE_LIMIT_MINUTES", "5"))


def _now() -> datetime:
    return datetime.utcnow()


def _check_rate_limit(db: Session, user_id: int, op_type: OperationType) -> None:
    last_op = (
        db.query(UserOperation)
        .filter(UserOperation.user_id == user_id, UserOperation.operation_type == op_type)
        .order_by(UserOperation.created_at.desc())
        .first()
    )
    if last_op:
        if _now() - last_op.created_at < timedelta(minutes=RATE_LIMIT_MINUTES):
            raise ApiError("ORDER_LIMIT_EXCEEDED", "Order limit exceeded", status_code=429)


def _check_active_order(db: Session, user_id: int) -> None:
    active = (
        db.query(Order)
        .filter(Order.user_id == user_id, Order.status.in_([OrderStatus.CREATED, OrderStatus.PAYMENT_PENDING]))
        .first()
    )
    if active:
        raise ApiError("ORDER_HAS_ACTIVE", "User has active order", status_code=409)


def _load_products_for_items(db: Session, items) -> Dict[int, Product]:
    ids = [item.product_id for item in items]
    products = (
        db.query(Product)
        .filter(Product.id.in_(ids))
        .with_for_update()
        .all()
    )
    product_map = {p.id: p for p in products}
    missing = [pid for pid in ids if pid not in product_map]
    if missing:
        raise ApiError("PRODUCT_NOT_FOUND", "Product not found", status_code=404, details={"ids": missing})
    return product_map


def _ensure_products_active(product_map: Dict[int, Product]) -> None:
    for product in product_map.values():
        if product.status != ProductStatus.ACTIVE:
            raise ApiError("PRODUCT_INACTIVE", "Product inactive", status_code=409)


def _check_stock(product_map: Dict[int, Product], items) -> None:
    insufficient = []
    for item in items:
        product = product_map[item.product_id]
        if product.stock < item.quantity:
            insufficient.append(
                {
                    "product_id": product.id,
                    "requested": item.quantity,
                    "available": product.stock,
                }
            )
    if insufficient:
        raise ApiError(
            "INSUFFICIENT_STOCK",
            "Insufficient stock",
            status_code=409,
            details={"items": insufficient},
        )


def _reserve_stock(product_map: Dict[int, Product], items) -> None:
    for item in items:
        product = product_map[item.product_id]
        product.stock -= item.quantity


def _return_stock(product_map: Dict[int, Product], items) -> None:
    for item in items:
        product = product_map[item.product_id]
        product.stock += item.quantity


def _calc_total(product_map: Dict[int, Product], items) -> Decimal:
    total = Decimal("0")
    for item in items:
        product = product_map[item.product_id]
        total += Decimal(product.price) * Decimal(item.quantity)
    return total


def _apply_promo(
    db: Session,
    code: str,
    total_amount: Decimal,
    increment_use: bool,
) -> Tuple[PromoCode, Decimal, Decimal]:
    promo = db.query(PromoCode).filter(PromoCode.code == code).with_for_update().first()
    now = _now()
    if not promo or not promo.active:
        raise ApiError("PROMO_CODE_INVALID", "Promo code invalid", status_code=422)
    if promo.current_uses >= promo.max_uses and increment_use:
        raise ApiError("PROMO_CODE_INVALID", "Promo code invalid", status_code=422)
    if now < promo.valid_from or now > promo.valid_until:
        raise ApiError("PROMO_CODE_INVALID", "Promo code invalid", status_code=422)
    if total_amount < promo.min_order_amount:
        raise ApiError("PROMO_CODE_MIN_AMOUNT", "Order amount ниже минимума", status_code=422)

    if promo.discount_type == DiscountType.PERCENTAGE:
        discount = (total_amount * Decimal(promo.discount_value) / Decimal("100"))
        max_discount = total_amount * Decimal("0.70")
        if discount > max_discount:
            discount = max_discount
    else:
        discount = min(Decimal(promo.discount_value), total_amount)

    if increment_use:
        promo.current_uses += 1

    total_after = total_amount - discount
    return promo, discount, total_after


def create_order(body: OrderCreate, current_user: AuthUser, db: Session):
    if current_user.role == Role.SELLER.value:
        raise ApiError("ACCESS_DENIED", "Access denied", status_code=403)

    with db.begin():
        _check_rate_limit(db, current_user.id, OperationType.CREATE_ORDER)
        _check_active_order(db, current_user.id)

        product_map = _load_products_for_items(db, body.items)
        _ensure_products_active(product_map)
        _check_stock(product_map, body.items)
        _reserve_stock(product_map, body.items)

        total = _calc_total(product_map, body.items)
        discount = Decimal("0")
        promo = None

        if body.promo_code:
            promo, discount, total = _apply_promo(db, body.promo_code, total, increment_use=True)

        order = Order(
            user_id=current_user.id,
            status=OrderStatus.CREATED,
            promo_code=promo,
            total_amount=total,
            discount_amount=discount,
        )
        db.add(order)
        db.flush()

        for item in body.items:
            product = product_map[item.product_id]
            order_item = OrderItem(
                order=order,
                product_id=product.id,
                quantity=item.quantity,
                price_at_order=product.price,
            )
            order.items.append(order_item)

        db.add(UserOperation(user_id=current_user.id, operation_type=OperationType.CREATE_ORDER))
        db.flush()

    db.refresh(order)
    return to_order_response(order)


def get_order(order_id: int, current_user: AuthUser, db: Session):
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise ApiError("ORDER_NOT_FOUND", "Order not found", status_code=404)

    if current_user.role == Role.SELLER.value:
        raise ApiError("ACCESS_DENIED", "Access denied", status_code=403)
    if current_user.role != Role.ADMIN.value and order.user_id != current_user.id:
        raise ApiError("ORDER_OWNERSHIP_VIOLATION", "Order ownership violation", status_code=403)

    return to_order_response(order)


def update_order(order_id: int, body: OrderUpdate, current_user: AuthUser, db: Session):
    if current_user.role == Role.SELLER.value:
        raise ApiError("ACCESS_DENIED", "Access denied", status_code=403)

    with db.begin():
        order = db.query(Order).filter(Order.id == order_id).with_for_update().first()
        if not order:
            raise ApiError("ORDER_NOT_FOUND", "Order not found", status_code=404)
        if current_user.role != Role.ADMIN.value and order.user_id != current_user.id:
            raise ApiError("ORDER_OWNERSHIP_VIOLATION", "Order ownership violation", status_code=403)
        if order.status != OrderStatus.CREATED:
            raise ApiError("INVALID_STATE_TRANSITION", "Invalid state transition", status_code=409)

        _check_rate_limit(db, current_user.id, OperationType.UPDATE_ORDER)

        old_items = list(order.items)
        if old_items:
            old_product_map = _load_products_for_items(db, old_items)
            _return_stock(old_product_map, old_items)

        order.items.clear()

        new_product_map = _load_products_for_items(db, body.items)
        _ensure_products_active(new_product_map)
        _check_stock(new_product_map, body.items)
        _reserve_stock(new_product_map, body.items)

        total = _calc_total(new_product_map, body.items)
        discount = Decimal("0")
        promo = order.promo_code

        if promo:
            now = _now()
            if now < promo.valid_from or now > promo.valid_until or not promo.active:
                raise ApiError("PROMO_CODE_INVALID", "Promo code invalid", status_code=422)
            if total < promo.min_order_amount:
                promo.current_uses = max(promo.current_uses - 1, 0)
                promo = None
            else:
                if promo.discount_type == DiscountType.PERCENTAGE:
                    discount = (total * Decimal(promo.discount_value) / Decimal("100"))
                    max_discount = total * Decimal("0.70")
                    if discount > max_discount:
                        discount = max_discount
                else:
                    discount = min(Decimal(promo.discount_value), total)
        else:
            promo = None

        order.total_amount = total - discount
        order.discount_amount = discount
        order.promo_code = promo

        for item in body.items:
            product = new_product_map[item.product_id]
            order_item = OrderItem(
                order=order,
                product_id=product.id,
                quantity=item.quantity,
                price_at_order=product.price,
            )
            order.items.append(order_item)

        db.add(UserOperation(user_id=current_user.id, operation_type=OperationType.UPDATE_ORDER))
        db.flush()

    db.refresh(order)
    return to_order_response(order)


def cancel_order(order_id: int, current_user: AuthUser, db: Session):
    if current_user.role == Role.SELLER.value:
        raise ApiError("ACCESS_DENIED", "Access denied", status_code=403)

    with db.begin():
        order = db.query(Order).filter(Order.id == order_id).with_for_update().first()
        if not order:
            raise ApiError("ORDER_NOT_FOUND", "Order not found", status_code=404)
        if current_user.role != Role.ADMIN.value and order.user_id != current_user.id:
            raise ApiError("ORDER_OWNERSHIP_VIOLATION", "Order ownership violation", status_code=403)
        if order.status not in {OrderStatus.CREATED, OrderStatus.PAYMENT_PENDING}:
            raise ApiError("INVALID_STATE_TRANSITION", "Invalid state transition", status_code=409)

        items = list(order.items)
        if items:
            product_map = _load_products_for_items(db, items)
            _return_stock(product_map, items)

        if order.promo_code:
            order.promo_code.current_uses = max(order.promo_code.current_uses - 1, 0)

        order.status = OrderStatus.CANCELED
        db.flush()

    db.refresh(order)
    return to_order_response(order)
