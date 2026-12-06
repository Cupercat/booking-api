from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, model_validator


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- auth / users ----------
class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=1, max_length=255)


class UserOut(ORM):
    id: int
    email: EmailStr
    full_name: str
    is_admin: bool
    created_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ---------- rooms ----------
class RoomBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = ""
    address: str = Field(min_length=1, max_length=500)
    capacity: int = Field(gt=0)
    price_per_hour: Decimal = Field(ge=0, max_digits=10, decimal_places=2)


class RoomCreate(RoomBase):
    pass


class RoomUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    address: str | None = Field(default=None, min_length=1, max_length=500)
    capacity: int | None = Field(default=None, gt=0)
    price_per_hour: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    is_active: bool | None = None


class RoomOut(ORM, RoomBase):
    id: int
    is_active: bool


class BusySlot(ORM):
    start_time: datetime
    end_time: datetime


# ---------- services ----------
class ServiceBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = ""
    price: Decimal = Field(ge=0, max_digits=10, decimal_places=2)


class ServiceCreate(ServiceBase):
    pass


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    price: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    is_active: bool | None = None


class ServiceOut(ORM, ServiceBase):
    id: int
    is_active: bool


# ---------- bookings ----------
class ServiceItemIn(BaseModel):
    service_id: int
    quantity: int = Field(default=1, ge=1, le=1000)


class BookingCreate(BaseModel):
    room_id: int
    start_time: AwareDatetime
    end_time: AwareDatetime
    services: list[ServiceItemIn] = []

    @model_validator(mode="after")
    def check_times(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time должен быть позже start_time")
        return self


class BookingServicesAdd(BaseModel):
    services: list[ServiceItemIn] = Field(min_length=1)


class BookingServiceOut(ORM):
    service_id: int
    name: str
    quantity: int
    unit_price: Decimal


class BookingOut(ORM):
    id: int
    user_id: int
    room_id: int
    room_name: str
    start_time: datetime
    end_time: datetime
    status: Literal["active", "cancelled"]
    rental_price: Decimal
    services_price: Decimal
    total_price: Decimal
    services: list[BookingServiceOut]
    created_at: datetime


class NotificationOut(ORM):
    id: int
    booking_id: int | None
    type: str
    message: str
    created_at: datetime
