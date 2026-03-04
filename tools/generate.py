from __future__ import annotations

from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parents[1]
OPENAPI = ROOT / "openapi" / "openapi.yaml"
OUT_DIR = ROOT / "generated"

MODELS_TEMPLATE = '''# Generated from openapi/openapi.yaml. Do not edit manually.
# Spec SHA256: __SPEC_HASH__
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, condecimal, conint, conlist, constr


class ErrorResponse(BaseModel):
    error_code: str
    message: str
    details: Optional[Dict[str, Any]] = None


class Role(str, Enum):
    USER = "USER"
    SELLER = "SELLER"
    ADMIN = "ADMIN"


class ProductStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    ARCHIVED = "ARCHIVED"


class OrderStatus(str, Enum):
    CREATED = "CREATED"
    PAYMENT_PENDING = "PAYMENT_PENDING"
    PAID = "PAID"
    SHIPPED = "SHIPPED"
    COMPLETED = "COMPLETED"
    CANCELED = "CANCELED"


class DiscountType(str, Enum):
    PERCENTAGE = "PERCENTAGE"
    FIXED_AMOUNT = "FIXED_AMOUNT"


class ProductCreate(BaseModel):
    name: constr(min_length=1, max_length=255)
    description: Optional[constr(max_length=4000)] = None
    price: condecimal(ge=Decimal("0.01"), max_digits=12, decimal_places=2)
    stock: conint(ge=0)
    category: constr(min_length=1, max_length=100)
    status: ProductStatus
    seller_id: Optional[int] = None


class ProductUpdate(BaseModel):
    name: constr(min_length=1, max_length=255)
    description: Optional[constr(max_length=4000)] = None
    price: condecimal(ge=Decimal("0.01"), max_digits=12, decimal_places=2)
    stock: conint(ge=0)
    category: constr(min_length=1, max_length=100)
    status: ProductStatus
    seller_id: Optional[int] = None


class ProductResponse(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    price: Decimal
    stock: int
    category: str
    status: ProductStatus
    seller_id: int
    created_at: datetime
    updated_at: datetime


class ProductPageResponse(BaseModel):
    items: List[ProductResponse]
    totalElements: int
    page: int
    size: int


class OrderItemRequest(BaseModel):
    product_id: int
    quantity: conint(ge=1, le=999)


class OrderItemResponse(BaseModel):
    product_id: int
    quantity: int
    price_at_order: Decimal


class OrderCreate(BaseModel):
    items: conlist(OrderItemRequest, min_length=1, max_length=50)
    promo_code: Optional[constr(pattern=r"^[A-Z0-9_]{4,20}$")] = None


class OrderUpdate(BaseModel):
    items: conlist(OrderItemRequest, min_length=1, max_length=50)


class OrderResponse(BaseModel):
    id: int
    user_id: int
    status: OrderStatus
    promo_code: Optional[str] = None
    total_amount: Decimal
    discount_amount: Decimal
    items: List[OrderItemResponse]
    created_at: datetime
    updated_at: datetime


class PromoCodeCreate(BaseModel):
    code: constr(pattern=r"^[A-Z0-9_]{4,20}$")
    discount_type: DiscountType
    discount_value: condecimal(ge=Decimal("0.01"), max_digits=12, decimal_places=2)
    min_order_amount: condecimal(ge=Decimal("0.00"), max_digits=12, decimal_places=2)
    max_uses: conint(ge=1)
    valid_from: datetime
    valid_until: datetime
    active: Optional[bool] = None


class PromoCodeResponse(BaseModel):
    id: int
    code: str
    discount_type: DiscountType
    discount_value: Decimal
    min_order_amount: Decimal
    max_uses: int
    current_uses: int
    valid_from: datetime
    valid_until: datetime
    active: bool


class RegisterRequest(BaseModel):
    email: constr(pattern=r"^.+@.+\\..+$")
    password: constr(min_length=6, max_length=255)
    role: Optional[Role] = None


class LoginRequest(BaseModel):
    email: constr(pattern=r"^.+@.+\\..+$")
    password: constr(min_length=1)


class RefreshRequest(BaseModel):
    refresh_token: str


class AuthResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str
    expires_in: int
'''

API_TEMPLATE = '''# Generated from openapi/openapi.yaml. Do not edit manually.
# Spec SHA256: __SPEC_HASH__
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from generated.models import (
    AuthResponse,
    LoginRequest,
    OrderCreate,
    OrderResponse,
    OrderUpdate,
    ProductCreate,
    ProductPageResponse,
    ProductResponse,
    ProductStatus,
    ProductUpdate,
    PromoCodeCreate,
    PromoCodeResponse,
    RefreshRequest,
    RegisterRequest,
)
from app.db import get_db
from app.security import AuthUser, get_current_user
from app.handlers import auth as auth_handler
from app.handlers import products as products_handler
from app.handlers import orders as orders_handler
from app.handlers import promo_codes as promo_handler

router = APIRouter()


@router.post("/auth/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register_user(body: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    return auth_handler.register_user(body, db)


@router.post("/auth/login", response_model=AuthResponse)
def login_user(body: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    return auth_handler.login_user(body, db)


@router.post("/auth/refresh", response_model=AuthResponse)
def refresh_token(body: RefreshRequest, db: Session = Depends(get_db)) -> AuthResponse:
    return auth_handler.refresh_token(body, db)


@router.post("/products", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
def create_product(
    body: ProductCreate,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> ProductResponse:
    return products_handler.create_product(body, current_user, db)


@router.get("/products", response_model=ProductPageResponse)
def list_products(
    page: int = Query(0, ge=0),
    size: int = Query(20, ge=1),
    status: ProductStatus | None = None,
    category: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> ProductPageResponse:
    return products_handler.list_products(page, size, status, category, current_user, db)


@router.get("/products/{id}", response_model=ProductResponse)
def get_product(
    id: int,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> ProductResponse:
    return products_handler.get_product(id, current_user, db)


@router.put("/products/{id}", response_model=ProductResponse)
def update_product(
    id: int,
    body: ProductUpdate,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> ProductResponse:
    return products_handler.update_product(id, body, current_user, db)


@router.delete("/products/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(
    id: int,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> Response:
    products_handler.delete_product(id, current_user, db)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_order(
    body: OrderCreate,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> OrderResponse:
    return orders_handler.create_order(body, current_user, db)


@router.get("/orders/{id}", response_model=OrderResponse)
def get_order(
    id: int,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> OrderResponse:
    return orders_handler.get_order(id, current_user, db)


@router.put("/orders/{id}", response_model=OrderResponse)
def update_order(
    id: int,
    body: OrderUpdate,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> OrderResponse:
    return orders_handler.update_order(id, body, current_user, db)


@router.post("/orders/{id}/cancel", response_model=OrderResponse)
def cancel_order(
    id: int,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> OrderResponse:
    return orders_handler.cancel_order(id, current_user, db)


@router.post("/promo-codes", response_model=PromoCodeResponse, status_code=status.HTTP_201_CREATED)
def create_promo_code(
    body: PromoCodeCreate,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> PromoCodeResponse:
    return promo_handler.create_promo_code(body, current_user, db)
'''


def main() -> None:
    if not OPENAPI.exists():
        raise SystemExit(f"OpenAPI spec not found: {OPENAPI}")
    spec_text = OPENAPI.read_text(encoding="utf-8")
    spec_hash = hashlib.sha256(spec_text.encode("utf-8")).hexdigest()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "__init__.py").write_text("# Generated package\n", encoding="utf-8")
    models_text = MODELS_TEMPLATE.replace("__SPEC_HASH__", spec_hash)
    api_text = API_TEMPLATE.replace("__SPEC_HASH__", spec_hash)
    (OUT_DIR / "models.py").write_text(models_text, encoding="utf-8")
    (OUT_DIR / "api.py").write_text(api_text, encoding="utf-8")
    print("Generated code in", OUT_DIR)


if __name__ == "__main__":
    main()
