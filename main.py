import os
import time
import json
import logging
import smtplib
import hashlib
import requests
import math
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

# ── Config from environment variables ────────────────────────────────────────
EMAIL_FROM     = os.environ["EMAIL_FROM"]
EMAIL_PASSWORD = os.environ["EMAIL_PASSWORD"]
EMAIL_TO       = os.environ["EMAIL_TO"]
POLL_INTERVAL  = int(os.environ.get("POLL_INTERVAL", "90"))

# ── Search parameters ─────────────────────────────────────────────────────────
MIN_PRICE            = 1800
MAX_PRICE_LAUNDRY    = 2600
MAX_PRICE_NO_LAUNDRY = 2100
BEDROOMS             = 1

# Hoyt Ave & 31st St N/W stop coords
SUBWAY_LAT  = 40.7737
SUBWAY_LNG  = -73.9307

SEEN_FILE = "seen_listings.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ApartmentBot/1.0)",
    "Accept": "application/json, text/html",
}

# ── Helpers ───────────────────────────────────────────────────────────────────
def haversine_miles(lat1, lng1, lat2, lng2):
    R = 3958.8
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng/2)**2
    return R * 2 * math.asin(math.sqrt(a))

def has_laundry(text):
    t = (text or "").lower()
    return any(w in t for w in [
        "laundry in building", "laundry in unit", "w/d in unit",
        "washer/dryer", "washer dryer", "in-unit laundry",
        "laundry room", "shared laundry", "on-site laundry", "laundry on"
    ])

def parse_price(price):
    try:
        return int(str(price).replace("$","").replace(",","").replace("/mo","").strip())
    except:
        return None

def price_ok(price, laundry):
    p = parse_price(price)
    if p is None:
        return True  # can't parse, let it through
    cap = MAX_PRICE_LAUNDRY if laundry else MAX_PRICE_NO_LAUNDRY
    return MIN_PRICE <= p <= cap

def format_price(price):
    p = parse_price(price)
    return f"${p:,}/mo" if p else str(price)

def enrich(listing):
    desc = (listing.get("description", "") + " " + listing.get("title", "")).lower()
    listing["laundry"] = has_laundry(desc)
    lat = listing.get("lat")
    lng = listing.get("lng")
    if lat and lng:
        try:
            miles = haversine_miles(float(lat), float(lng), SUBWAY_LAT, SUBWAY_LNG)
            mins  = round(miles / 0.05)
            listing["distance"] = f"{mins} min walk to N/W"
        except:
            pass
    return listing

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
    subject = f"🏠 {len(listings)} New Astoria 1BR Alert{'s' if len(listings) > 1 else ''}"
    rows = ""
    for l in listings:
        laundry_badge = '<span style="background:#e8f5e9;color:#2e7d32;padding:2px 7px;border-radius:4px;font-size:11px;margin-left:6px;">🧺 Laundry</span>' if l.get("laundry") else ""
        dist_badge    = f'<span style="background:#e3f2fd;color:#1565c0;padding:2px 7px;border-radius:4px;font-size:11px;margin-left:4px;">🚶 {l["distance"]}</span>' if l.get("distance") else ""
        rows += f"""
        <tr>
          <td style="padding:14px;border-bottom:1px solid #eee;">
            <a href="{l['url']}" style="font-weight:bold;color:#1a73e8;text-decoration:none;font-size:15px;">{l['title']}</a><br>
            <div style="margin-top:5px;">
              <span style="color:#2e7d32;font-weight:bold;font-size:15px;">{l['price']}</span>
              {laundry_badge}{dist_badge}
            </div>
            <div style="color:#999;font-size:12px;margin-top:4px;">{l['source']} · {l['posted']}</div>
          </td>
        </tr>"""

    html = f"""
    <html><body style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px;">
      <h2 style="color:#333;border-bottom:2px solid #1a73e8;padding-bottom:8px;">🏠 New Astoria 1BR Listings</h2>
      <p style="color:#888;font-size:12px;">
        1BR · Astoria · $1,800–$2,600 w/ laundry · $1,800–$2,100 no laundry · near Hoyt Ave & 31st St N/W
      </p>
      <table style="width:100%;border-collapse:collapse;">{rows}</table>
      <p style="color:#ccc;font-size:11px;margin-top:20px;">Polling every {POLL_INTERVAL}s</p>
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

# ── RentHop ───────────────────────────────────────────────────────────────────
def fetch_renthop(seen):
    new_listings = []
    url = (f"https://www.renthop.com/api/v1/listings/search/"
           f"?min_price={MIN_PRICE}&max_price={MAX_PRICE_LAUNDRY}"
           f"&bedrooms={BEDROOMS}&neighborhood=astoria&limit=50")
    try:
        log.info("   Fetching RentHop...")
        r = requests.get(url, headers=HEADERS, timeout=20)
        log.info(f"   RentHop: HTTP {r.status_code}, {len(r.text)} bytes")
        r.raise_for_status()
        items = r.json().get("listings", [])
        log.info(f"   RentHop: {len(items)} listings")
        for apt in items:
            lid = str(apt.get("id") or apt.get("listing_id", ""))
            if not lid:
                continue
            uid = hashlib.md5(f"renthop_{lid}".encode()).hexdigest()
            if uid in seen:
                continue
            price = apt.get("price") or apt.get("rent", "?")
            l = enrich({
                "title":       apt.get("address") or apt.get("street_address", "Astoria"),
                "price":       format_price(price),
                "url":         apt.get("url") or f"https://www.renthop.com/listings/{lid}",
                "source":      "RentHop",
                "posted":      datetime.now().strftime("%b %d %H:%M"),
                "location":    apt.get("neighborhood", ""),
                "description": apt.get("description", ""),
                "lat":         apt.get("latitude") or apt.get("lat"),
                "lng":         apt.get("longitude") or apt.get("lng"),
            })
            if not price_ok(price, l["laundry"]):
                continue
            seen.add(uid)
            new_listings.append(l)
    except Exception as e:
        log.warning(f"   RentHop error: {e}")
    return new_listings

# ── Craigslist JSON ───────────────────────────────────────────────────────────
def fetch_craigslist(seen):
    new_listings = []
    url = (f"https://newyork.craigslist.org/search/que/apa"
           f"?format=json&min_price={MIN_PRICE}&max_price={MAX_PRICE_LAUNDRY}"
           f"&min_bedrooms={BEDROOMS}&max_bedrooms={BEDROOMS}&query=astoria")
    try:
        log.info("   Fetching Craigslist JSON...")
        r = requests.get(url, headers=HEADERS, timeout=20)
        log.info(f"   Craigslist: HTTP {r.status_code}, {len(r.text)} bytes")
        r.raise_for_status()
        data = r.json()
        items = data.get("items", data if isinstance(data, list) else [])
        log.info(f"   Craigslist: {len(items)} items")
        for item in items:
            iid = str(item.get("id", ""))
            if not iid:
                continue
            uid = hashlib.md5(f"cl_{iid}".encode()).hexdigest()
            if uid in seen:
                continue
            price = item.get("price", "?")
            l = enrich({
                "title":       item.get("title", "Craigslist Listing"),
                "price":       format_price(price),
                "url":         item.get("url") or f"https://newyork.craigslist.org/que/apa/{iid}.html",
                "source":      "Craigslist",
                "posted":      datetime.now().strftime("%b %d %H:%M"),
                "location":    item.get("neighborhood", "Queens"),
                "description": item.get("body", ""),
                "lat":         item.get("latitude") or item.get("lat"),
                "lng":         item.get("longitude") or item.get("lng"),
            })
            if not price_ok(price, l["laundry"]):
                continue
            seen.add(uid)
            new_listings.append(l)
    except Exception as e:
        log.warning(f"   Craigslist error: {e}")
    return new_listings

# ── Zumper ────────────────────────────────────────────────────────────────────
def fetch_zumper(seen):
    new_listings = []
    # Astoria bounding box
    url = (f"https://zumper.com/api/t/v1/listings"
           f"?min_price={MIN_PRICE}&max_price={MAX_PRICE_LAUNDRY}"
           f"&beds[]={BEDROOMS}"
           f"&box=-73.91,40.76,-73.94,40.79"
           f"&order_by=listed_on&order=desc&limit=50")
    try:
        log.info("   Fetching Zumper...")
        r = requests.get(url, headers=HEADERS, timeout=20)
        log.info(f"   Zumper: HTTP {r.status_code}, {len(r.text)} bytes")
        r.raise_for_status()
        data = r.json()
        listings = data.get("listings", data if isinstance(data, list) else [])
        log.info(f"   Zumper: {len(listings)} listings")
        for apt in listings:
            lid = str(apt.get("id", ""))
            if not lid:
                continue
            uid = hashlib.md5(f"zumper_{lid}".encode()).hexdigest()
            if uid in seen:
                continue
            price = apt.get("price", "?")
            slug  = apt.get("slug", lid)
            l = enrich({
                "title":       apt.get("address") or apt.get("street", "Astoria"),
                "price":       format_price(price),
                "url":         f"https://zumper.com/apartments-for-rent/p{slug}",
                "source":      "Zumper",
                "posted":      datetime.now().strftime("%b %d %H:%M"),
                "location":    apt.get("neighborhood", "Astoria"),
                "description": apt.get("description", ""),
                "lat":         apt.get("latitude") or apt.get("lat"),
                "lng":         apt.get("longitude") or apt.get("lng"),
            })
            if not price_ok(price, l["laundry"]):
                continue
            seen.add(uid)
            new_listings.append(l)
    except Exception as e:
        log.warning(f"   Zumper error: {e}")
    return new_listings

# ── Main loop ─────────────────────────────────────────────────────────────────
def main():
    log.info("🚀 NYC Apartment Alert bot starting...")
    log.info(f"   Searching: Astoria · 1BR")
    log.info(f"   Price: $1,800–$2,600 (w/ laundry) / $1,800–$2,100 (no laundry)")
    log.info(f"   Near: Hoyt Ave & 31st St N/W stop")
    log.info(f"   Polling every {POLL_INTERVAL}s · Alerts → {EMAIL_TO}")

    seen = load_seen()
    first_run = len(seen) == 0

    while True:
        log.info("🔍 Checking for new listings...")
        new = []
        new += fetch_renthop(seen)
        new += fetch_craigslist(seen)
        new += fetch_zumper(seen)

        if first_run:
            log.info(f"   First run: indexed {len(seen)} existing listings (no email sent)")
            first_run = False
        elif new:
            log.info(f"   ✅ Found {len(new)} new listing(s)!")
            send_email(new)
        else:
            log.info("   No new listings.")

        save_seen(seen)
        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    main()
