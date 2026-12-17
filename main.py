import hashlib
import json
import hmac
import os
import time

import aiohttp
from urllib.parse import parse_qsl

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, Update,
    WebAppInfo, MenuButtonWebApp, ReplyKeyboardRemove,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from db import Base, SessionLocal, engine
from models import BotPreference, Subscription, User
from widget import WIDGET_HTML, build_widget_state

app = FastAPI(title="SubTracking API", version="0.1.0")
telegram_dispatcher = Dispatcher()


@app.on_event("startup")
def create_database_tables():
    Base.metadata.create_all(bind=engine)


def is_russian(language_code: str | None) -> bool:
    return bool(language_code and language_code.lower().startswith("ru"))


def webapp_link(view: str) -> str:
    base = os.getenv("WEBAPP_URL", "").rstrip("/")
    separator = "&" if "?" in base else "?"
    return f"{base}{separator}view={view}"


def bot_home_keyboard(russian: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(
        text="Открыть SubTracking" if russian else "Open SubTracking",
        web_app=WebAppInfo(url=webapp_link("dashboard")),
    ))
    builder.row(InlineKeyboardButton(
        text="Мои подписки" if russian else "My subscriptions",
        web_app=WebAppInfo(url=webapp_link("list")),
    ))
    return builder.as_markup()


def language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Русский", callback_data="st:language:ru"),
        InlineKeyboardButton(text="English", callback_data="st:language:en"),
    ]])


def get_preferred_language(db: Session, telegram_id: int, fallback: bool = False) -> bool:
    preference = db.query(BotPreference).filter(
        BotPreference.telegram_id == telegram_id
    ).first()
    return preference.language == "ru" if preference else fallback


def set_preferred_language(db: Session, telegram_id: int, language: str) -> None:
    preference = db.query(BotPreference).filter(
        BotPreference.telegram_id == telegram_id
    ).first()
    if preference is None:
        preference = BotPreference(telegram_id=telegram_id, language=language)
        db.add(preference)
    else:
        preference.language = language
    db.commit()


def start_message(russian: bool) -> str:
    if russian:
        return (
            "SubTracking\n\n"
            "Интерактивный виджет приложения Telegram находится в разработке. "
            "Пока вы можете пользоваться SubTracking через Mini App.\n\n"
            "Выберите нужный раздел:"
        )
    return (
        "SubTracking\n\n"
        "The Telegram app widget is currently in development. "
        "In the meantime, you can use SubTracking through the Mini App.\n\n"
        "Choose where to go:"
    )


def bot_subscriptions_keyboard(items: list[Subscription], russian: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for item in items:
        builder.row(
            InlineKeyboardButton(text=f"✓ Оплачено · {item.service_name[:14]}" if russian else f"✓ Paid · {item.service_name[:18]}", callback_data=f"st:paid:{item.id}"),
            InlineKeyboardButton(text="Изменить" if russian else "Edit", web_app=WebAppInfo(url=f"{webapp_link('edit')}&edit={item.id}")),
        )
        builder.row(InlineKeyboardButton(text="Удалить" if russian else "Delete", callback_data=f"st:delete:{item.id}"))
    builder.row(InlineKeyboardButton(text="＋ Добавить подписку" if russian else "＋ Add subscription", web_app=WebAppInfo(url=webapp_link("add"))))
    builder.row(InlineKeyboardButton(text="← Главное меню" if russian else "← Main menu", callback_data="st:home"))
    return builder.as_markup()


def subscriptions_message(items: list[Subscription], russian: bool = False) -> str:
    if not items:
        return ("Ваши подписки\n\nПока здесь пусто. Добавьте первую подписку." if russian
                else "Your subscriptions\n\nNothing here yet. Add your first subscription.")
    lines = ["Ваши подписки" if russian else "Your subscriptions", ""]
    for item in items:
        lines.append(f"{item.service_name} — {item.price:.2f} {item.currency}")
        label = "Следующее списание" if russian else "Next charge"
        date_format = "%d.%m.%Y" if russian else "%d %b %Y"
        lines.append(f"{label}: {item.renewal_date.strftime(date_format)}")
        lines.append("")
    return "\n".join(lines).strip()


async def telegram_api(bot_token: str, method: str, payload: dict):
    url = f"https://api.telegram.org/bot{bot_token}/{method}"
    timeout = aiohttp.ClientTimeout(total=12)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(url, json=payload) as response:
            result = await response.json(content_type=None)
            if not response.ok or not result.get("ok"):
                raise RuntimeError(f"Telegram {method} failed: {result.get('description', response.status)}")
            return result.get("result")


async def send_subscription_widget(bot, chat_id: int, telegram_id: int, russian: bool):
    db = SessionLocal()
    try:
        user = get_bot_user(db, telegram_id)
        items = db.query(Subscription).filter(
            Subscription.user_id == user.id
        ).order_by(Subscription.renewal_date).all()
        state = build_widget_state(items, russian)
        keyboard = {
            "inline_keyboard": [
                [{"text": "Открыть SubTracking" if russian else "Open SubTracking",
                  "web_app": {"url": webapp_link("dashboard")}}],
                [
                    {"text": "Мои подписки" if russian else "My subscriptions",
                     "web_app": {"url": webapp_link("list")}},
                    {"text": "＋ Добавить" if russian else "＋ Add",
                     "web_app": {"url": webapp_link("add")}},
                ],
            ]
        }
        token = os.getenv("BOT_TOKEN")
        caption = "Ваши подписки · SubTracking" if russian else "Your subscriptions · SubTracking"
        return await telegram_api(token, "sendWidget", {
            "chat_id": chat_id,
            "html": WIDGET_HTML,
            "chat_data": state,
            "allow_queries": True,
            "caption": caption,
            "reply_markup": keyboard,
        })
    finally:
        db.close()


async def handle_widget_query(bot_token: str, query: dict):
    from datetime import date, timedelta

    query_id = query.get("id")
    sender = query.get("from") or {}
    chat = query.get("chat") or {}
    message_id = query.get("message_id")
    data = (query.get("data") or "").strip()
    russian = False
    response_text = "Done"

    if not query_id or not sender.get("id") or not chat.get("id") or not message_id:
        if query_id:
            await telegram_api(bot_token, "answerWidgetQuery", {
                "widget_query_id": query_id,
                "data": "Invalid widget context",
            })
        return

    try:
        action, raw_id, *language = data.split(":")
        subscription_id = int(raw_id)
        russian = bool(language and language[-1] == "ru")
        response_text = "Готово" if russian else "Done"
        if action not in {"paid", "delete"}:
            raise ValueError("Unsupported action")
    except (ValueError, TypeError):
        await telegram_api(bot_token, "answerWidgetQuery", {
            "widget_query_id": query_id,
            "data": "Invalid action",
        })
        return

    db = SessionLocal()
    try:
        user = get_bot_user(db, int(sender["id"]))
        item = db.query(Subscription).filter(
            Subscription.id == subscription_id,
            Subscription.user_id == user.id,
        ).first()
        if item is None:
            response_text = "Подписка не найдена" if russian else "Subscription not found"
        else:
            if action == "paid":
                item.renewal_date = max(item.renewal_date, date.today()) + timedelta(days=30)
                response_text = "Период продлён на 30 дней" if russian else "Renewed by 30 days"
            else:
                db.delete(item)
                response_text = "Подписка удалена" if russian else "Subscription deleted"
            db.commit()

        items = db.query(Subscription).filter(
            Subscription.user_id == user.id
        ).order_by(Subscription.renewal_date).all()
        state = build_widget_state(items, russian)
        await telegram_api(bot_token, "editMessageWidgetData", {
            "chat_id": chat["id"],
            "message_id": message_id,
            "chat_data": state,
        })
        await telegram_api(bot_token, "answerWidgetQuery", {
            "widget_query_id": query_id,
            "data": json.dumps({"message": response_text}, ensure_ascii=False),
        })
    except Exception:
        db.rollback()
        try:
            await telegram_api(bot_token, "answerWidgetQuery", {
                "widget_query_id": query_id,
                "data": json.dumps({"message": "Не удалось обновить" if russian else "Update failed"}, ensure_ascii=False),
            })
        except Exception:
            pass
        raise
    finally:
        db.close()


def get_bot_user(db: Session, telegram_id: int) -> User:
    user = db.query(User).filter(User.telegram_id == telegram_id).first()
    if user is None:
        user = User(telegram_id=telegram_id)
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


async def show_subscriptions(target: Message | CallbackQuery, telegram_id: int):
    db = SessionLocal()
    try:
        russian = get_preferred_language(
            db, telegram_id,
            is_russian(target.from_user.language_code),
        )
        user = get_bot_user(db, telegram_id)
        items = db.query(Subscription).filter(
            Subscription.user_id == user.id
        ).order_by(Subscription.renewal_date).all()
        text = subscriptions_message(items, russian)
    finally:
        db.close()

    if isinstance(target, CallbackQuery):
        if target.message:
            await target.message.answer(text, reply_markup=bot_home_keyboard(russian))
        await target.answer()
    else:
        await target.answer(text, reply_markup=bot_home_keyboard(russian))


@telegram_dispatcher.message(CommandStart())
async def start_handler(message: Message):
    webapp_url = os.getenv("WEBAPP_URL")
    if not webapp_url:
        await message.answer("SubTracking is temporarily unavailable.")
        return

    await message.bot.set_chat_menu_button(
        chat_id=message.chat.id,
        menu_button=MenuButtonWebApp(
            text="SubTracking",
            web_app=WebAppInfo(url=webapp_url),
        ),
    )
    await message.answer(
        "Выберите язык / Choose your language:",
        reply_markup=language_keyboard(),
    )


@telegram_dispatcher.callback_query(F.data.startswith("st:language:"))
async def language_callback(callback: CallbackQuery):
    language = callback.data.rsplit(":", 1)[1]
    if language not in {"ru", "en"}:
        return

    db = SessionLocal()
    try:
        set_preferred_language(db, callback.from_user.id, language)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    russian = language == "ru"
    if callback.message:
        await callback.message.edit_text(
            start_message(russian),
            reply_markup=bot_home_keyboard(russian),
        )


@telegram_dispatcher.message(Command("subscriptions"))
async def subscriptions_command(message: Message):
    await show_subscriptions(message, message.from_user.id)


@telegram_dispatcher.callback_query(F.data == "st:list")
async def subscriptions_callback(callback: CallbackQuery):
    await show_subscriptions(callback, callback.from_user.id)


@telegram_dispatcher.callback_query(F.data == "st:home")
async def home_callback(callback: CallbackQuery):
    db = SessionLocal()
    try:
        user = get_bot_user(db, callback.from_user.id)
        count = db.query(Subscription).filter(Subscription.user_id == user.id).count()
        items = db.query(Subscription).filter(
            Subscription.user_id == user.id
        ).order_by(Subscription.renewal_date).limit(3).all()
        russian = get_preferred_language(
            db, callback.from_user.id,
            is_russian(callback.from_user.language_code),
        )
        lines = ["SubTracking", "", f"Активных подписок: {count}." if russian else f"You have {count} active subscription(s)."]
        if items:
            lines.extend(["", "Ближайшие списания:" if russian else "Upcoming charges:"])
            lines.extend(f"• {item.service_name} — {item.renewal_date.strftime('%d.%m') if russian else item.renewal_date.strftime('%d %b')}" for item in items)
        if callback.message:
            await callback.message.edit_text("\n".join(lines), reply_markup=bot_home_keyboard(russian))
        await callback.answer()
    finally:
        db.close()


@telegram_dispatcher.callback_query(F.data.startswith("st:paid:"))
async def paid_callback(callback: CallbackQuery):
    subscription_id = int(callback.data.rsplit(":", 1)[1])
    from datetime import date, timedelta
    db = SessionLocal()
    try:
        user = get_bot_user(db, callback.from_user.id)
        item = db.query(Subscription).filter(
            Subscription.id == subscription_id,
            Subscription.user_id == user.id,
        ).first()
        if item is None:
            await callback.answer("Subscription not found.", show_alert=True)
            return
        item.renewal_date = max(item.renewal_date, date.today()) + timedelta(days=30)
        db.commit()
    finally:
        db.close()
    await show_subscriptions(callback, callback.from_user.id)


@telegram_dispatcher.callback_query(F.data.startswith("st:delete:"))
async def delete_prompt_callback(callback: CallbackQuery):
    subscription_id = int(callback.data.rsplit(":", 1)[1])
    builder = InlineKeyboardBuilder()
    russian = is_russian(callback.from_user.language_code)
    builder.row(
        InlineKeyboardButton(text="Подтвердить удаление" if russian else "Confirm delete", callback_data=f"st:confirm:{subscription_id}"),
        InlineKeyboardButton(text="Отмена" if russian else "Cancel", callback_data="st:list"),
    )
    if callback.message:
        await callback.message.edit_text(
            "Удалить подписку? Это действие нельзя отменить." if russian else "Delete this subscription? This action cannot be undone.",
            reply_markup=builder.as_markup(),
        )
    await callback.answer()


@telegram_dispatcher.callback_query(F.data.startswith("st:confirm:"))
async def delete_confirm_callback(callback: CallbackQuery):
    subscription_id = int(callback.data.rsplit(":", 1)[1])
    db = SessionLocal()
    try:
        user = get_bot_user(db, callback.from_user.id)
        item = db.query(Subscription).filter(
            Subscription.id == subscription_id,
            Subscription.user_id == user.id,
        ).first()
        if item is not None:
            db.delete(item)
            db.commit()
    finally:
        db.close()
    await show_subscriptions(callback, callback.from_user.id)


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


class SubscriptionUpdate(BaseModel):
    service_name: str = Field(min_length=1, max_length=100)
    price: float = Field(gt=0, le=1_000_000)
    currency: str = Field(pattern="^(USD|EUR|RUB)$")
    renewal_date: str


@app.get("/")
def root():
    return FileResponse("public/index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.middleware("http")
async def prevent_api_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/subscriptions"):
        response.headers["Cache-Control"] = "no-store"
    return response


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
    db.flush()
    item_id = item.id
    db.commit()
    return {"id": item_id, "status": "created"}


@app.patch("/subscriptions/{subscription_id}")
def update_subscription(
    subscription_id: int,
    payload: SubscriptionUpdate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    from datetime import date

    try:
        renewal_date = date.fromisoformat(payload.renewal_date)
    except ValueError:
        raise HTTPException(status_code=422, detail="renewal_date must use YYYY-MM-DD")

    item = db.query(Subscription).filter(
        Subscription.id == subscription_id,
        Subscription.user_id == user.id,
    ).first()
    if item is None:
        raise HTTPException(status_code=404, detail="Subscription not found")

    item.service_name = payload.service_name.strip()
    item.price = payload.price
    item.currency = payload.currency
    item.renewal_date = renewal_date
    db.commit()
    db.refresh(item)
    return {
        "id": item.id,
        "service_name": item.service_name,
        "price": float(item.price),
        "currency": item.currency,
        "renewal_date": item.renewal_date.isoformat(),
        "status": item.status,
    }


@app.post("/subscriptions/{subscription_id}/paid")
def mark_subscription_paid(
    subscription_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    from datetime import date, timedelta

    item = db.query(Subscription).filter(
        Subscription.id == subscription_id,
        Subscription.user_id == user.id,
    ).first()
    if item is None:
        raise HTTPException(status_code=404, detail="Subscription not found")

    base_date = max(item.renewal_date, date.today())
    item.renewal_date = base_date + timedelta(days=30)
    db.commit()
    db.refresh(item)
    return {"id": item.id, "renewal_date": item.renewal_date.isoformat()}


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



@app.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str = Header(default="", alias="X-Telegram-Bot-Api-Secret-Token"),
):
    bot_token = os.getenv("BOT_TOKEN")
    webhook_secret = os.getenv("TELEGRAM_WEBHOOK_SECRET")

    if not bot_token or not webhook_secret:
        raise HTTPException(status_code=503, detail="Telegram webhook is not configured")

    if not hmac.compare_digest(x_telegram_bot_api_secret_token, webhook_secret):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    bot = Bot(token=bot_token)
    try:
        payload = await request.json()
        if isinstance(payload, dict) and isinstance(payload.get("widget_query"), dict):
            await handle_widget_query(bot_token, payload["widget_query"])
        else:
            callback_query = payload.get("callback_query") if isinstance(payload, dict) else None
            if (
                isinstance(callback_query, dict)
                and str(callback_query.get("data", "")).startswith("st:language:")
                and callback_query.get("id")
            ):
                try:
                    await bot.answer_callback_query(callback_query_id=callback_query["id"])
                except TelegramBadRequest as exc:
                    error_text = str(exc).lower()
                    if "query is too old" not in error_text and "query id is invalid" not in error_text:
                        raise

            update = Update.model_validate(payload, context={"bot": bot})
            await telegram_dispatcher.feed_update(bot, update)
    finally:
        await bot.session.close()

    return {"ok": True}
