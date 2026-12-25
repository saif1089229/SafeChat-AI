# SafeChat AI

SafeChat AI is a chat app for university students. It checks messages, links and images before they are sent. The app warns about risky content and blocks serious cases. Admins can see what was flagged and change the rules.

Capstone B, Group 14, Abu Dhabi University. Supervisor: Dr. Zakaria Khiati.

## What it does

- Students register with a university email and student ID. An admin approves each account.
- Students chat in the general channel, in course channels and in direct chats with friends.
- The app warns about shared passwords, offensive text, unsafe links and unsafe images.
- After a warning, the student can edit the message, use Safe Rewrite or send it anyway. A blocked message is not saved.
- If a link or image cannot be checked, the app asks the student first and tells the admins.
- Students can block other users and report messages.
- Admins review reports and flagged content, change the limits and add courses. The audit log records every admin action.
- Messages are stored encrypted. Admins must use two-factor authentication (2FA). Students can turn it on.
- The app works in English and Arabic, in a browser and on Android.

## Team

| Member | Part | Folders |
|---|---|---|
| Rashed Salem Alhantoobi | Database and Docker | `database`, `docker-compose.yml` |
| Sultan Yousif Alzaabi | Backend and language model | `backend`, `ml`, `pentest` |
| Saif Khaled Alshehhi | Web and Android app | `frontend`, `testing` |

## Start with Docker

1. Copy `.env.example` to `.env` and fill in `POSTGRES_PASSWORD` and `MESSAGE_ENCRYPTION_KEY`. The file shows how to create the key.
2. Start the app:

   ```
   docker compose up --build
   ```

3. The first time, set the passwords of the team accounts in a second terminal:

   ```
   docker compose exec backend python set_member_passwords.py
   ```

4. Open http://127.0.0.1:5173.

`docker compose down` stops the app. `docker compose down -v` also deletes all data.

## Start without Docker

You need PostgreSQL, Python 3.10 or newer and Node.js 22. The commands are for Windows and start in the main folder.

1. Create a database with the name `safechat_ai`. Run the files in `database` in this order:

   `schema`, `seed`, `profiles_friends`, `direct_messages_moderation`, `images_reports_admin`, `security_features`, `university_features`, `messaging_polish`, `member_accounts`, `security_corrections`

2. Copy `.env.example` to `.env`. Fill in `DATABASE_URL` and `MESSAGE_ENCRYPTION_KEY`.
3. Install the backend, set the team passwords once and start it:

   ```
   python -m venv backend/.venv
   backend/.venv/Scripts/pip install -r backend/safechat/requirements.txt
   backend/.venv/Scripts/dotenv run -- backend/.venv/Scripts/python backend/safechat/set_member_passwords.py
   backend/.venv/Scripts/python -m uvicorn main:app --app-dir backend/safechat --port 8014 --env-file .env
   ```

4. Start the web app in a second terminal:

   ```
   cd frontend/safechat
   npm install
   npm run dev -- --host 127.0.0.1
   ```

5. Open http://127.0.0.1:5173. Use this address and not `localhost`, or the sign-in will not work.

## Android app

1. Start the backend with `--host 0.0.0.0`, so that the phone can reach it.
2. Build the app and open it in Android Studio. It needs Java 21.

   ```
   cd frontend/safechat
   npm run mobile:sync
   npm run mobile:android
   ```

3. In the app, open **Server settings** and enter `http://10.0.2.2:8014` for the emulator. For a real phone, enter the network address of the computer.

`testing/run_android_test.bat` does the whole Android test by itself. It downloads the Android tools, starts an emulator and saves the results in `testing/android`.

## Settings in `.env`

| Name | What it is for |
|---|---|
| `POSTGRES_PASSWORD` | Database password for Docker |
| `DATABASE_URL` | Database address, only needed without Docker |
| `MESSAGE_ENCRYPTION_KEY` | Key for stored messages and 2FA secrets. The backend does not start without it. |
| `ALLOWED_EMAIL_DOMAINS` | Email domains that can register |
| `OPENAI_API_KEY` | Text and image checks and Safe Rewrite. The app also works without it. |
| `OPENAI_REWRITE_MODEL` | OpenAI model for Safe Rewrite |
| `SAFE_BROWSING_API_KEY` | Link checks with Google Safe Browsing. The app also works without it. |

Never put the `.env` file on GitHub.

## Change the encryption key

Stop the backend and back up the database first. Put the new key in `.env` and add the old one as `PREVIOUS_ENCRYPTION_KEY`. Then run:

```
backend/.venv/Scripts/dotenv run -- backend/.venv/Scripts/python backend/safechat/migrate_encryption.py
backend/.venv/Scripts/dotenv run -- backend/.venv/Scripts/python backend/safechat/migrate_encryption.py --apply
```

The first command only counts the rows. The second one changes them. If one row cannot be read, nothing is changed. Very old rows that start with `enc:v1:` need the old text key as `OLD_V1_KEY`.

## Admin lost the 2FA app

Run this on the server. The admin then signs in with the password and sets up 2FA again.

```
backend/.venv/Scripts/dotenv run -- backend/.venv/Scripts/python backend/safechat/reset_admin_2fa.py admin@students.adu.ac.ae
```

## Tests

```
backend/.venv/Scripts/pip install pytest
backend/.venv/Scripts/python -m pytest backend/tests
```

PostgreSQL must be running. The tests use their own database, `safechat_test`. They do not call OpenAI or Google.

`backend/safechat/verify_all.py` checks the running app in 10 steps. The app allows 10 sign-ins in 5 minutes, so wait before you run it again.

## Limits

- The app is set up for one computer. Real use needs HTTPS.
- The English model learned from tweets. It misses many offensive messages and sometimes warns about harmless ones. The Arabic check is a word list.
- New messages appear after a few seconds. There are no push notifications.
