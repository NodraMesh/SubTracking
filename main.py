import hashlib
import hmac
import os
import time
from urllib.parse import parse_qsl

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from db import Base, SessionLocal, engine
from models import Subscription, User

app = FastAPI(title="SubTrack API", version="0.1.0")


@app.on_event("startup")
def initialize_database():
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def verify_telegram_init_data(init_data: str) -> dict:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise HTTPException(status_code=503, detail="Telegram authentication is not configured")

    values = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = values.pop("hash", None)
    if not received_hash:
        raise HTTPException(status_code=401, detail="Invalid Telegram initData")

    auth_date = values.get("auth_date")
    try:
        if not auth_date or abs(time.time() - int(auth_date)) > 86400:
            raise HTTPException(status_code=401, detail="Telegram initData has expired")
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid Telegram auth_date")

    data_check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret_key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(expected_hash, received_hash):
        raise HTTPException(status_code=401, detail="Telegram signature verification failed")

    import json
    try:
        user_data = json.loads(values["user"])
        telegram_id = int(user_data["id"])
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Telegram user data is invalid")

    return {"telegram_id": telegram_id}


def current_user(
    x_telegram_init_data: str = Header(default="", alias="X-Telegram-Init-Data"),
    db: Session = Depends(get_db),
) -> User:
    identity = verify_telegram_init_data(x_telegram_init_data)
    user = db.query(User).filter(User.telegram_id == identity["telegram_id"]).first()
    if user is None:
        user = User(telegram_id=identity["telegram_id"])
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


class SubscriptionCreate(BaseModel):
    service_name: str = Field(min_length=1, max_length=100)
    price: float = Field(gt=0, le=1_000_000)
    currency: str = Field(default="USD", pattern="^(USD|EUR|RUB)$")
    renewal_date: str


@app.get("/")
def root():
    return FileResponse("public/index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/subscriptions")
def list_subscriptions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    items = db.query(Subscription).filter(Subscription.user_id == user.id).order_by(Subscription.renewal_date).all()
    return [
        {
            "id": item.id,
            "service_name": item.service_name,
            "price": float(item.price),
            "currency": item.currency,
            "renewal_date": item.renewal_date.isoformat(),
            "status": item.status,
        }
        for item in items
    ]


@app.post("/subscriptions", status_code=201)
def create_subscription(
    payload: SubscriptionCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    from datetime import date

    try:
        renewal_date = date.fromisoformat(payload.renewal_date)
    except ValueError:
        raise HTTPException(status_code=422, detail="renewal_date must use YYYY-MM-DD")

    item = Subscription(
        user_id=user.id,
        service_name=payload.service_name.strip(),
        price=payload.price,
        currency=payload.currency,
        renewal_date=renewal_date,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"id": item.id, "status": "created"}


@app.delete("/subscriptions/{subscription_id}", status_code=204)
def delete_subscription(
    subscription_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    item = db.query(Subscription).filter(
        Subscription.id == subscription_id,
        Subscription.user_id == user.id,
    ).first()
    if item is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    db.delete(item)
    db.commit()
    return None
