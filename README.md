# NYC Apartment Alert Bot 🏠
Polls Craigslist + StreetEasy every 90 seconds and emails you the moment a new Queens 1BR under $2,500 appears.

---

## Setup: Gmail App Password (required)

Gmail won't let scripts use your regular password. You need an **App Password**:

1. Go to **myaccount.google.com/security**
2. Make sure **2-Step Verification** is ON
3. Search for **"App Passwords"** (or go to myaccount.google.com/apppasswords)
4. Click **Create** → name it "Apt Alert Bot" → copy the 16-character password

---

## Deploy to Railway (free, always-on)

### Step 1 — Push code to GitHub
1. Create a new repo at github.com (name it `apt-alerts`)
2. In this folder, run:
```bash
git init
git add .
git commit -m "Initial commit"
git remote add origin https://github.com/YOUR_USERNAME/apt-alerts.git
git push -u origin main
```

### Step 2 — Deploy on Railway
1. Go to **railway.app** and sign up (free)
2. Click **New Project → Deploy from GitHub repo**
3. Select your `apt-alerts` repo
4. Railway will auto-detect Python and deploy ✅

### Step 3 — Set environment variables
In Railway dashboard → your project → **Variables** tab, add:

| Variable | Value |
|---|---|
| `EMAIL_FROM` | your Gmail address (e.g. you@gmail.com) |
| `EMAIL_PASSWORD` | your 16-char Gmail App Password |
| `EMAIL_TO` | where to send alerts (can be same email) |
| `POLL_INTERVAL` | `90` (seconds between checks) |

Click **Deploy** after adding variables.

---

## What happens on first run
The bot **indexes all current listings without emailing you** — so you won't get spammed with 200 existing listings. After that, every new listing triggers an instant email.

---

## Customizing your search

Edit `main.py` to adjust:
```python
MIN_PRICE = 0        # minimum rent
MAX_PRICE = 2500     # maximum rent  
BEDROOMS  = 1        # 1 = 1BR
```

To add more neighborhoods, add more Craigslist RSS feeds to `CRAIGSLIST_FEEDS`:
- Queens: `que`
- Brooklyn: `brk`
- Manhattan: `mnh`
- Bronx: `brx`

---

## Monitoring
In Railway dashboard → your project → **Logs** tab, you'll see:
```
2025-01-15 10:30:00 INFO 🔍 Checking for new listings...
2025-01-15 10:30:04 INFO    No new listings.
2025-01-15 10:31:34 INFO 🔍 Checking for new listings...
2025-01-15 10:31:37 INFO    Found 2 new listing(s)!
2025-01-15 10:31:38 INFO ✉️  Email sent: 2 new listing(s)
```

---

## Cost
- **Railway**: Free tier includes 500 hours/month. A $5/month Hobby plan gives unlimited hours (recommended for 24/7 running).
- **Gmail SMTP**: Free
