# Telegram Wallet Service Bot — Prototype

Persian Telegram bot for service-request intake and administrator review.

**Important:** This is not an official Telegram/Telegram Wallet bot. It cannot activate, unlock, or guarantee access to Telegram Wallet. Use official Telegram-supported flows only. Never request login codes, passwords, recovery/seed phrases, private keys, or account access.

## Setup
1. Create a bot with BotFather.
2. Copy .env.example to .env and fill in the required settings.
3. Install: pip install -r requirements.txt
4. Run: python bot.py

A persistent host and persistent storage are required for the SQLite database. Never commit .env or customer data.

Payment instructions stay disabled unless PAYMENT_AMOUNT, CARD_NUMBER, and CARDHOLDER_NAME are all configured. Do not enable payments until the service, legal requirements, pricing, and privacy notice have been verified with a responsible adult.

The bot stores Telegram ID, username, display name, shared phone number, and order records. Access is admin-only. Users can run /delete_my_data to remove their stored profile and orders. Define a retention period and secure the host before real use.
