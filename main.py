import os
import time
import json
import logging
import smtplib
import hashlib
import requests
import xml.etree.ElementTree as ET
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

# ── Config from environment variables ────────────────────────────────────────
EMAIL_FROM     = os.environ["EMAIL_FROM"]       # your Gmail address
EMAIL_PASSWORD = os.environ["EMAIL_PASSWORD"]   # Gmail App Password (not login pw)
EMAIL_TO       = os.environ["EMAIL_TO"]         # where to send alerts (can be same)
POLL_INTERVAL  = int(os.environ.get("POLL_INTERVAL", "90"))  # seconds

# ── Search parameters ─────────────────────────────────────────────────────────
MIN_PRICE = 0
MAX_PRICE = 2500
BEDROOMS  = 1   # 1 = 1BR on Craigslist

# Craigslist RSS feeds for Queens 1BR apartments
# min_bedrooms=1&max_bedrooms=1 filters to 1BR
CRAIGSLIST_FEEDS = [
    f"https://newyork.craigslist.org/search/que/apa?format=rss&min_price={MIN_PRICE}&max_price={MAX_PRICE}&min_bedrooms={BEDROOMS}&max_bedrooms={BEDROOMS}",
    f"https://newyork.craigslist.org/search/brk/apa?format=rss&min_price={MIN_PRICE}&max_price={MAX_PRICE}&min_bedrooms={BEDROOMS}&max_bedrooms={BEDROOMS}",  # Nearby Brooklyn optional
]

# StreetEasy search URL for Queens 1BR under $2500
STREETEASY_URL = "https://streeteasy.com/for-rent/queens?price=-2500&beds=1"

SEEN_FILE = "seen_listings.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}

# ── Persistence ───────────────────────────────────────────────────────────────
def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE) as f:
            return set(json.load(f))
    return set()

def save_seen(seen):
    with open(SEEN_FILE, "w") as f:
        json.dump(list(seen), f)

# ── Email ─────────────────────────────────────────────────────────────────────
def send_email(listings):
    if not listings:
        return
    subject = f"🏠 {len(listings)} New NYC Apt{'s' if len(listings) > 1 else ''} — Queens 1BR under $2,500"
    rows = ""
    for l in listings:
        rows += f"""
        <tr>
          <td style="padding:12px;border-bottom:1px solid #eee;">
            <a href="{l['url']}" style="font-weight:bold;color:#1a73e8;text-decoration:none;font-size:15px;">{l['title']}</a><br>
            <span style="color:#2e7d32;font-weight:bold;font-size:14px;">{l['price']}</span>
            {'<span style="color:#666;font-size:13px;margin-left:8px;">· ' + l['location'] + '</span>' if l.get('location') else ''}
            <br><span style="color:#999;font-size:12px;">{l['source']} · {l['posted']}</span>
          </td>
        </tr>"""

    html = f"""
    <html><body style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px;">
      <h2 style="color:#333;border-bottom:2px solid #1a73e8;padding-bottom:8px;">
        🏠 New Queens 1BR Apartments
      </h2>
      <p style="color:#666;">Found <strong>{len(listings)}</strong> new listing{'s' if len(listings) > 1 else ''} matching your search:</p>
      <table style="width:100%;border-collapse:collapse;">{rows}</table>
      <p style="color:#aaa;font-size:11px;margin-top:20px;">
        Sent by your NYC Apartment Alert bot · Polling every {POLL_INTERVAL}s
      </p>
    </body></html>"""

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = EMAIL_FROM
    msg["To"]      = EMAIL_TO
    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(EMAIL_FROM, EMAIL_PASSWORD)
            server.sendmail(EMAIL_FROM, EMAIL_TO, msg.as_string())
        log.info(f"✉️  Email sent: {len(listings)} new listing(s)")
    except Exception as e:
        log.error(f"Email failed: {e}")

# ── Craigslist ────────────────────────────────────────────────────────────────
def fetch_craigslist(seen):
    new_listings = []
    for feed_url in CRAIGSLIST_FEEDS:
        try:
            log.info(f"   Fetching Craigslist: {feed_url}")
            r = requests.get(feed_url, headers=HEADERS, timeout=15)
            log.info(f"   Craigslist response: HTTP {r.status_code}, {len(r.text)} bytes")
            r.raise_for_status()
            root = ET.fromstring(r.text)
            channel = root.find("channel")
            if channel is None:
                log.warning("   Craigslist: no <channel> found in RSS")
                continue
            items = channel.findall("item")
            log.info(f"   Craigslist: found {len(items)} items in feed")
            for item in items:
                link  = item.findtext("link", "").strip()
                title = item.findtext("title", "No title").strip()
                price_el = item.find("{http://www.craigslist.org/about/cl-bulk-update-0.1}price")
                price = price_el.text.strip() if price_el is not None else "?"
                pubdate = item.findtext("pubDate", "")[:16]
                uid = hashlib.md5(link.encode()).hexdigest()
                if uid not in seen:
                    seen.add(uid)
                    new_listings.append({
                        "title": title, "price": price,
                        "url": link, "source": "Craigslist",
                        "posted": pubdate, "location": ""
                    })
        except ET.ParseError as e:
            log.warning(f"   Craigslist XML parse error: {e} — response was: {r.text[:300]}")
        except Exception as e:
            log.warning(f"   Craigslist feed error ({feed_url}): {e}")
    return new_listings

# ── StreetEasy ────────────────────────────────────────────────────────────────
def fetch_streeteasy(seen):
    new_listings = []
    try:
        log.info(f"   Fetching StreetEasy: {STREETEASY_URL}")
        r = requests.get(STREETEASY_URL, headers=HEADERS, timeout=20)
        log.info(f"   StreetEasy response: HTTP {r.status_code}, {len(r.text)} bytes")
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        cards = soup.select("li[data-gtm-listing-id]") or soup.select("article.ListingCard")
        log.info(f"   StreetEasy: found {len(cards)} listing cards")
        if not cards:
            # fallback: look for any anchor with /rental/ in href
            cards = soup.select("a[href*='/rental/']")
            log.info(f"   StreetEasy fallback: found {len(cards)} rental links")
        for card in cards[:30]:
            if card.name == "a":
                link  = "https://streeteasy.com" + card["href"] if card["href"].startswith("/") else card["href"]
                title = card.get_text(strip=True)[:80]
                price = ""
                location = ""
            else:
                a = card.select_one("a[href*='/rental/']") or card.select_one("a")
                if not a:
                    continue
                href  = a.get("href", "")
                link  = "https://streeteasy.com" + href if href.startswith("/") else href
                title_el = card.select_one("[class*='title'], [class*='address'], h2, h3")
                title = title_el.get_text(strip=True)[:80] if title_el else a.get_text(strip=True)[:80]
                price_el = card.select_one("[class*='price'], [class*='Price']")
                price = price_el.get_text(strip=True) if price_el else "?"
                neigh_el = card.select_one("[class*='neighborhood'], [class*='Neighborhood']")
                location = neigh_el.get_text(strip=True) if neigh_el else ""

            if not link or "/rental/" not in link:
                continue
            uid = hashlib.md5(link.encode()).hexdigest()
            if uid not in seen:
                seen.add(uid)
                new_listings.append({
                    "title": title or "StreetEasy Listing",
                    "price": price,
                    "url": link,
                    "source": "StreetEasy",
                    "posted": datetime.now().strftime("%b %d %H:%M"),
                    "location": location
                })
    except Exception as e:
        log.warning(f"   StreetEasy error: {e}")
    return new_listings

# ── Main loop ─────────────────────────────────────────────────────────────────
def main():
    log.info("🚀 NYC Apartment Alert bot starting...")
    log.info(f"   Searching: Queens · 1BR · up to ${MAX_PRICE}/mo")
    log.info(f"   Polling every {POLL_INTERVAL} seconds")
    log.info(f"   Sending alerts to: {EMAIL_TO}")

    seen = load_seen()
    first_run = len(seen) == 0

    while True:
        log.info("🔍 Checking for new listings...")
        new = []
        new += fetch_craigslist(seen)
        new += fetch_streeteasy(seen)

        if first_run:
            log.info(f"   First run: indexed {len(seen)} existing listings (no email sent)")
            first_run = False
        elif new:
            log.info(f"   Found {len(new)} new listing(s)!")
            send_email(new)
        else:
            log.info("   No new listings.")

        save_seen(seen)
        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    main()
