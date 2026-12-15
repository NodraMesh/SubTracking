# SubTrack

Telegram Mini App for tracking recurring subscriptions.

Part of the NodraTech ecosystem.

## Stack

- FastAPI
- SQLAlchemy 2
- PostgreSQL
- Aiogram 3
- Vercel (API and static frontend)

## Local setup

1. Create a virtual environment.
2. Install dependencies: `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and fill in local values.
4. Run the API: `uvicorn main:app --reload`
5. Run the bot separately: `python bot.py`

## Environment variables

See `.env.example`. Never commit `.env`, bot tokens, database URLs, or webhook secrets.

## Deployment

The Vercel project uses `api/index.py` as its Python entrypoint and serves the Mini App from `public/index.html`.

Configure environment variables in Vercel before deploying. A managed PostgreSQL database is provisioned separately and its connection URL is stored as `DATABASE_URL`.

## Important

- Telegram Mini App requests must include the raw `Telegram.WebApp.initData` in `X-Telegram-Init-Data`.
- The backend verifies Telegram's signature before associating data with a Telegram account.
- Do not use `initDataUnsafe` as an authentication source.
- The polling-based bot in `bot.py` is intended for local development. Production bot delivery will be configured separately.
