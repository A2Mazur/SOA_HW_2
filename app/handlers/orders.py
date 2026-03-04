from __future__ import annotations

import os
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Dict, Iterable, Tuple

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

RATE_LIMIT = timedelta(minutes=int(os.getenv("ORDER_RATE_LIMIT_MINUTES", "5")))


def _utcnow() -> datetime:
    return datetime.utcnow()


def _deny_seller(current_user: AuthUser) -> None:
    if current_user.role == Role.SELLER.value:
        raise ApiError("ACCESS_DENIED", "Access denied", status_code=403)


def _enforce_rate_limit(db: Session, user_id: int, op_type: OperationType) -> None:
    last_op = (
        db.query(UserOperation)
        .filter(UserOperation.user_id == user_id, UserOperation.operation_type == op_type)
        .order_by(UserOperation.created_at.desc())
        .first()
    )
    if last_op and _utcnow() - last_op.created_at < RATE_LIMIT:
        raise ApiError("ORDER_LIMIT_EXCEEDED", "Order limit exceeded", status_code=429)


def _enforce_no_active_order(db: Session, user_id: int) -> None:
    active = (
        db.query(Order)
        .filter(Order.user_id == user_id, Order.status.in_([OrderStatus.CREATED, OrderStatus.PAYMENT_PENDING]))
        .first()
    )
    if active:
        raise ApiError("ORDER_HAS_ACTIVE", "User has active order", status_code=409)


def _load_products(db: Session, items) -> Dict[int, Product]:
    product_ids = [item.product_id for item in items]
    products = db.query(Product).filter(Product.id.in_(product_ids)).with_for_update().all()
    by_id = {p.id: p for p in products}

    missing = [pid for pid in product_ids if pid not in by_id]
    if missing:
        raise ApiError("PRODUCT_NOT_FOUND", "Product not found", status_code=404, details={"ids": missing})
    return by_id


def _assert_active_products(products_by_id: Dict[int, Product]) -> None:
    for product in products_by_id.values():
        if product.status != ProductStatus.ACTIVE:
            raise ApiError("PRODUCT_INACTIVE", "Product inactive", status_code=409)


def _assert_stock(products_by_id: Dict[int, Product], items) -> None:
    shortage = []
    for item in items:
        product = products_by_id[item.product_id]
        if product.stock < item.quantity:
            shortage.append(
                {
                    "product_id": product.id,
                    "requested": item.quantity,
                    "available": product.stock,
                }
            )
    if shortage:
        raise ApiError(
            "INSUFFICIENT_STOCK",
            "Insufficient stock",
            status_code=409,
            details={"items": shortage},
        )


def _reserve_stock(products_by_id: Dict[int, Product], items) -> None:
    for item in items:
        products_by_id[item.product_id].stock -= item.quantity


def _restore_stock(products_by_id: Dict[int, Product], items) -> None:
    for item in items:
        products_by_id[item.product_id].stock += item.quantity


def _total_amount(products_by_id: Dict[int, Product], items) -> Decimal:
    total = Decimal("0")
    for item in items:
        product = products_by_id[item.product_id]
        total += Decimal(product.price) * Decimal(item.quantity)
    return total


def _discount_for(promo: PromoCode, total: Decimal) -> Decimal:
    if promo.discount_type == DiscountType.PERCENTAGE:
        raw = total * Decimal(promo.discount_value) / Decimal("100")
        cap = total * Decimal("0.70")
        return min(raw, cap)
    return min(Decimal(promo.discount_value), total)


def _apply_promo_code(
    db: Session,
    code: str,
    total: Decimal,
    increment_use: bool,
) -> Tuple[PromoCode, Decimal, Decimal]:
    promo = db.query(PromoCode).filter(PromoCode.code == code).with_for_update().first()
    now = _utcnow()

    if not promo or not promo.active:
        raise ApiError("PROMO_CODE_INVALID", "Promo code invalid", status_code=422)
    if increment_use and promo.current_uses >= promo.max_uses:
        raise ApiError("PROMO_CODE_INVALID", "Promo code invalid", status_code=422)
    if now < promo.valid_from or now > promo.valid_until:
        raise ApiError("PROMO_CODE_INVALID", "Promo code invalid", status_code=422)
    if total < promo.min_order_amount:
        raise ApiError("PROMO_CODE_MIN_AMOUNT", "Order total below promo minimum", status_code=422)

    discount = _discount_for(promo, total)
    if increment_use:
        promo.current_uses += 1

    return promo, discount, total - discount


def create_order(body: OrderCreate, current_user: AuthUser, db: Session):
    _deny_seller(current_user)

    with db.begin():
        _enforce_rate_limit(db, current_user.id, OperationType.CREATE_ORDER)
        _enforce_no_active_order(db, current_user.id)

        products_by_id = _load_products(db, body.items)
        _assert_active_products(products_by_id)
        _assert_stock(products_by_id, body.items)
        _reserve_stock(products_by_id, body.items)

        total = _total_amount(products_by_id, body.items)
        discount = Decimal("0")
        promo = None

        if body.promo_code:
            promo, discount, total = _apply_promo_code(db, body.promo_code, total, increment_use=True)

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
            product = products_by_id[item.product_id]
            order.items.append(
                OrderItem(
                    order=order,
                    product_id=product.id,
                    quantity=item.quantity,
                    price_at_order=product.price,
                )
            )

        db.add(UserOperation(user_id=current_user.id, operation_type=OperationType.CREATE_ORDER))
        db.flush()

    db.refresh(order)
    return to_order_response(order)


def get_order(order_id: int, current_user: AuthUser, db: Session):
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise ApiError("ORDER_NOT_FOUND", "Order not found", status_code=404)

    _deny_seller(current_user)
    if current_user.role != Role.ADMIN.value and order.user_id != current_user.id:
        raise ApiError("ORDER_OWNERSHIP_VIOLATION", "Order ownership violation", status_code=403)

    return to_order_response(order)


def update_order(order_id: int, body: OrderUpdate, current_user: AuthUser, db: Session):
    _deny_seller(current_user)

    with db.begin():
        order = db.query(Order).filter(Order.id == order_id).with_for_update().first()
        if not order:
            raise ApiError("ORDER_NOT_FOUND", "Order not found", status_code=404)
        if current_user.role != Role.ADMIN.value and order.user_id != current_user.id:
            raise ApiError("ORDER_OWNERSHIP_VIOLATION", "Order ownership violation", status_code=403)
        if order.status != OrderStatus.CREATED:
            raise ApiError("INVALID_STATE_TRANSITION", "Invalid state transition", status_code=409)

        _enforce_rate_limit(db, current_user.id, OperationType.UPDATE_ORDER)

        old_items = list(order.items)
        if old_items:
            old_products = _load_products(db, old_items)
            _restore_stock(old_products, old_items)

        order.items.clear()

        new_products = _load_products(db, body.items)
        _assert_active_products(new_products)
        _assert_stock(new_products, body.items)
        _reserve_stock(new_products, body.items)

        total = _total_amount(new_products, body.items)
        discount = Decimal("0")
        promo = order.promo_code

        if promo:
            now = _utcnow()
            if not promo.active or now < promo.valid_from or now > promo.valid_until:
                raise ApiError("PROMO_CODE_INVALID", "Promo code invalid", status_code=422)
            if total < promo.min_order_amount:
                promo.current_uses = max(promo.current_uses - 1, 0)
                promo = None
            else:
                discount = _discount_for(promo, total)

        order.total_amount = total - discount
        order.discount_amount = discount
        order.promo_code = promo

        for item in body.items:
            product = new_products[item.product_id]
            order.items.append(
                OrderItem(
                    order=order,
                    product_id=product.id,
                    quantity=item.quantity,
                    price_at_order=product.price,
                )
            )

        db.add(UserOperation(user_id=current_user.id, operation_type=OperationType.UPDATE_ORDER))
        db.flush()

    db.refresh(order)
    return to_order_response(order)


def cancel_order(order_id: int, current_user: AuthUser, db: Session):
    _deny_seller(current_user)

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
            products_by_id = _load_products(db, items)
            _restore_stock(products_by_id, items)

        if order.promo_code:
            order.promo_code.current_uses = max(order.promo_code.current_uses - 1, 0)

        order.status = OrderStatus.CANCELED
        db.flush()

    db.refresh(order)
    return to_order_response(order)
