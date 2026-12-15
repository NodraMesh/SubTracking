# SubTrack

Telegram Mini App for tracking recurring subscriptions.

Part of the NodraTech ecosystem.

## Stack

- FastAPI
- SQLAlchemy 2
- PostgreSQL
- Aiogram 3
- Vercel (FastAPI API and static frontend)

## Local setup

1. Create a virtual environment.
2. Install dependencies: `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and fill in local values.
4. Run the API: `uvicorn main:app --reload`
5. Run the bot locally: `python bot.py`

## Environment variables

See `.env.example`. Never commit `.env`, bot tokens, database URLs, or webhook secrets.

## Deployment

Vercel detects the root `index.py` FastAPI entrypoint. Static files in `public/` are served from Vercel's CDN.

Configure environment variables in Vercel before deploying. Provision a managed PostgreSQL database separately and store its connection URL as `DATABASE_URL`.

## Telegram authentication

Mini App requests must include the raw `Telegram.WebApp.initData` in `X-Telegram-Init-Data`. The backend verifies Telegram's signature before associating data with an account. Do not use `initDataUnsafe` for authentication.

## Bot deployment

The polling-based bot is for local development only. A production webhook endpoint and webhook registration must be configured before the bot is enabled in production.
