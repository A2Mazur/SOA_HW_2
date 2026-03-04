from __future__ import annotations

from sqlalchemy.orm import Session

from generated.models import ProductCreate, ProductStatus, ProductUpdate
from app.exceptions import ApiError
from app.mappers import to_product_page, to_product_response
from app.models import Product, Role, User, ProductStatus as DbProductStatus
from app.security import AuthUser


def _deny_regular_user(current_user: AuthUser) -> None:
    if current_user.role == Role.USER.value:
        raise ApiError("ACCESS_DENIED", "Access denied", status_code=403)


def _require_product(db: Session, product_id: int) -> Product:
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise ApiError("PRODUCT_NOT_FOUND", "Product not found", status_code=404)
    return product


def _ensure_seller_exists(db: Session, seller_id: int) -> None:
    seller = db.query(User).filter(User.id == seller_id).first()
    if not seller:
        raise ApiError("VALIDATION_ERROR", "Seller not found", status_code=400, details={"seller_id": seller_id})


def _ensure_can_manage(product: Product, current_user: AuthUser) -> None:
    _deny_regular_user(current_user)
    if current_user.role == Role.SELLER.value and product.seller_id != current_user.id:
        raise ApiError("ACCESS_DENIED", "Access denied", status_code=403)


def _resolve_seller_id(body_seller_id: int | None, current_user: AuthUser, db: Session) -> int:
    if current_user.role == Role.SELLER.value:
        if body_seller_id is not None and body_seller_id != current_user.id:
            raise ApiError("ACCESS_DENIED", "Access denied", status_code=403)
        seller_id = current_user.id
    else:
        seller_id = body_seller_id or current_user.id

    _ensure_seller_exists(db, seller_id)
    return seller_id


def create_product(body: ProductCreate, current_user: AuthUser, db: Session):
    _deny_regular_user(current_user)
    seller_id = _resolve_seller_id(body.seller_id, current_user, db)

    product = Product(
        name=body.name,
        description=body.description,
        price=body.price,
        stock=body.stock,
        category=body.category,
        status=DbProductStatus(body.status.value),
        seller_id=seller_id,
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return to_product_response(product)


def list_products(
    page: int,
    size: int,
    status: ProductStatus | None,
    category: str | None,
    current_user: AuthUser,
    db: Session,
):
    query = db.query(Product)
    if status:
        query = query.filter(Product.status == DbProductStatus(status.value))
    if category:
        query = query.filter(Product.category == category)

    total = query.count()
    items = query.offset(page * size).limit(size).all()
    return to_product_page(items, total, page, size)


def get_product(product_id: int, current_user: AuthUser, db: Session):
    product = _require_product(db, product_id)
    return to_product_response(product)


def update_product(product_id: int, body: ProductUpdate, current_user: AuthUser, db: Session):
    product = _require_product(db, product_id)
    _ensure_can_manage(product, current_user)

    if current_user.role == Role.SELLER.value:
        if body.seller_id is not None and body.seller_id != current_user.id:
            raise ApiError("ACCESS_DENIED", "Access denied", status_code=403)
        product.seller_id = current_user.id
    elif body.seller_id is not None:
        _ensure_seller_exists(db, body.seller_id)
        product.seller_id = body.seller_id

    product.name = body.name
    product.description = body.description
    product.price = body.price
    product.stock = body.stock
    product.category = body.category
    product.status = DbProductStatus(body.status.value)

    db.commit()
    db.refresh(product)
    return to_product_response(product)


def delete_product(product_id: int, current_user: AuthUser, db: Session) -> None:
    product = _require_product(db, product_id)
    _ensure_can_manage(product, current_user)

    product.status = DbProductStatus.ARCHIVED
    db.commit()
