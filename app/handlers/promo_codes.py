from __future__ import annotations

from sqlalchemy.orm import Session

from generated.models import PromoCodeCreate
from app.exceptions import ApiError
from app.mappers import to_promo_response
from app.models import PromoCode, Role, DiscountType
from app.security import AuthUser


def create_promo_code(body: PromoCodeCreate, current_user: AuthUser, db: Session):
    if current_user.role not in {Role.SELLER.value, Role.ADMIN.value}:
        raise ApiError("ACCESS_DENIED", "Access denied", status_code=403)

    existing = db.query(PromoCode).filter(PromoCode.code == body.code).first()
    if existing:
        raise ApiError(
            "VALIDATION_ERROR",
            "Promo code already exists",
            status_code=400,
            details={"field": "code", "message": "already exists"},
        )

    promo = PromoCode(
        code=body.code,
        discount_type=DiscountType(body.discount_type.value),
        discount_value=body.discount_value,
        min_order_amount=body.min_order_amount,
        max_uses=body.max_uses,
        valid_from=body.valid_from,
        valid_until=body.valid_until,
        active=True if body.active is None else body.active,
    )
    db.add(promo)
    db.commit()
    db.refresh(promo)
    return to_promo_response(promo)
