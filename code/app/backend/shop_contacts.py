from decimal import Decimal
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg import sql
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from auth import require_origin
from db import pool
from fulfillment import PinCode
from shop_profile import profile_user


router = APIRouter(prefix="/api/profile")
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Power = Annotated[Decimal, Field(ge=-40, le=40, decimal_places=2)]
Distance = Annotated[Decimal, Field(gt=0, le=100, decimal_places=2)]
INDIAN_REGIONS = {
    name.casefold(): name for name in (
        "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar",
        "Chandigarh", "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi",
        "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand",
        "Karnataka", "Kerala", "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra",
        "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry",
        "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura",
        "Uttar Pradesh", "Uttarakhand", "West Bengal",
    )
}
INDIAN_REGIONS.update({
    "nct of delhi": "Delhi", "new delhi": "Delhi", "nct delhi": "Delhi",
    "orissa": "Odisha", "pondicherry": "Puducherry", "uttaranchal": "Uttarakhand",
})


def indian_region(value):
    name = " ".join(value.casefold().replace("&", " and ").split())
    if name not in INDIAN_REGIONS:
        raise ValueError("Enter an Indian state or union territory.")
    return INDIAN_REGIONS[name]


IndianRegion = Annotated[ShortText, AfterValidator(indian_region)]


class PrivateDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Address(PrivateDetails):
    label: ShortText
    recipient: ShortText
    phone: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9][0-9 ()-]{7,17}$")]
    line1: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
    line2: Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)] = ""
    city: ShortText
    state: IndianRegion
    pin_code: PinCode

    @model_validator(mode="after")
    def complete_phone(self):
        if not 8 <= sum(digit.isascii() and digit.isdigit() for digit in self.phone) <= 15:
            raise ValueError("Enter a phone number with 8 to 15 digits.")
        return self


class Eye(PrivateDetails):
    sphere: Power
    cylinder: Power | None = None
    axis: int | None = Field(None, ge=0, le=180)
    add: Power | None = None

    @model_validator(mode="after")
    def complete_cylinder(self):
        if self.cylinder and self.axis is None:
            raise ValueError("Enter the axis shown on your prescription when cylinder is nonzero.")
        return self


class Prescription(PrivateDetails):
    name: ShortText
    right: Eye
    left: Eye
    pd: Distance | None = None
    right_pd: Distance | None = None
    left_pd: Distance | None = None

    @model_validator(mode="after")
    def complete_pd(self):
        if (self.left_pd is None) != (self.right_pd is None):
            raise ValueError("Enter both per-eye PD values or use total PD.")
        if self.pd is not None and self.right_pd is not None:
            raise ValueError("Choose either total PD or per-eye PD.")
        return self


def contact_row(row):
    return {"id": str(row["id"]), **row["details"]}


def list_contacts(connection, table, user_id):
    return [contact_row(row) for row in connection.execute(
        sql.SQL("SELECT id, details FROM {} WHERE user_id = %s ORDER BY created_at, id").format(sql.Identifier(table)),
        (user_id,),
    ).fetchall()]


def get_contact(connection, table, user_id, record_id, *, lock=False):
    query = sql.SQL("SELECT id, details FROM {} WHERE id = %s AND user_id = %s").format(sql.Identifier(table))
    if lock:
        query += sql.SQL(" FOR SHARE")
    row = connection.execute(query, (record_id, user_id)).fetchone()
    return contact_row(row) if row else None


def contacts(request, table):
    with pool.connection() as connection:
        return list_contacts(connection, table, profile_user(connection, request)["id"])


def save_contact(request, table, details, record_id=None):
    require_origin(request)
    with pool.connection() as connection:
        user_id = profile_user(connection, request)["id"]
        return write_contact(connection, table, user_id, details, record_id)


def write_contact(connection, table, user_id, details, record_id=None):
    document = Jsonb(details.model_dump(mode="json"))
    if record_id is None:
        statement = sql.SQL("INSERT INTO {} (details, id, user_id) VALUES (%s, %s, %s) RETURNING id, details")
        record_id = uuid4()
    else:
        statement = sql.SQL("UPDATE {} SET details = %s WHERE id = %s AND user_id = %s RETURNING id, details")
    row = connection.execute(statement.format(sql.Identifier(table)), (document, record_id, user_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Saved record not found.")
    return contact_row(row)


def delete_contact(request, table, record_id):
    require_origin(request)
    with pool.connection() as connection:
        user_id = profile_user(connection, request)["id"]
        result = connection.execute(
            sql.SQL("DELETE FROM {} WHERE id = %s AND user_id = %s").format(sql.Identifier(table)),
            (record_id, user_id),
        )
        if not result.rowcount:
            raise HTTPException(404, "Saved record not found.")
    return Response(status_code=204)


@router.get("/addresses")
def addresses(request: Request):
    return contacts(request, "saved_addresses")


@router.post("/addresses", status_code=201)
def add_address(request: Request, details: Address):
    return save_contact(request, "saved_addresses", details)


@router.put("/addresses/{record_id}")
def edit_address(request: Request, record_id: UUID, details: Address):
    return save_contact(request, "saved_addresses", details, record_id)


@router.delete("/addresses/{record_id}", status_code=204)
def delete_address(request: Request, record_id: UUID):
    return delete_contact(request, "saved_addresses", record_id)


@router.get("/prescriptions")
def prescriptions(request: Request):
    return contacts(request, "prescription_profiles")


@router.post("/prescriptions", status_code=201)
def add_prescription(request: Request, details: Prescription):
    return save_contact(request, "prescription_profiles", details)


@router.put("/prescriptions/{record_id}")
def edit_prescription(request: Request, record_id: UUID, details: Prescription):
    return save_contact(request, "prescription_profiles", details, record_id)


@router.delete("/prescriptions/{record_id}", status_code=204)
def delete_prescription(request: Request, record_id: UUID):
    return delete_contact(request, "prescription_profiles", record_id)
