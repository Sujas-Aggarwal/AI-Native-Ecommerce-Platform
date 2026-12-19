from datetime import date, datetime, timedelta
import os
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


PinCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[1-9][0-9]{5}$")]
LensCode = Literal["standard", "blue_cut", "light_adaptive", "ultra"]
LENSES = {
    "standard": {"name": "Standard", "credits": 0, "days": 1, "description": "The standard lens option."},
    "blue_cut": {"name": "Blue Cut", "credits": 650, "days": 2, "description": "Lenses with a blue-light filter."},
    "light_adaptive": {"name": "Light-Adaptive", "credits": 1600, "days": 3, "description": "Photochromic lenses that darken in sunlight."},
    "ultra": {"name": "Ultra", "credits": 2400, "days": 3, "description": "Lenses with a premium anti-reflective coating."},
}


class DeliveryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pin_code: PinCode
    lens_code: LensCode = "standard"
    prescription: bool = False


def lens_options():
    return [{"code": code, "name": lens["name"], "credits": lens["credits"], "description": lens["description"]}
            for code, lens in LENSES.items()]


def business_days(start, count):
    while count:
        start += timedelta(days=1)
        if start.weekday() < 5:
            count -= 1
    return start


def estimate_delivery(pin_code: str, preparation_days: int, today: date | None = None):
    origin = os.getenv("STORE_DISPATCH_PIN", "560001")
    today = today or datetime.now(ZoneInfo("Asia/Kolkata")).date()
    if pin_code[:3] == origin[:3]:
        low, high = 1, 2
    elif pin_code[:2] == origin[:2]:
        low, high = 2, 4
    elif pin_code[:1] == origin[:1]:
        low, high = 3, 5
    else:
        low, high = 4, 7
    return {
        "earliest": business_days(today, preparation_days + low).isoformat(),
        "latest": business_days(today, preparation_days + high).isoformat(),
        "basis": "pin_code_business_days",
    }


def get_delivery_estimate(_connection, args, _user):
    days = LENSES[args.lens_code]["days"] + int(args.prescription)
    return estimate_delivery(args.pin_code, days)
