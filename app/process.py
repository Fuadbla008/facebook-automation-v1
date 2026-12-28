"""
process.py
----------
Facebook phone verification multi-step flow with robust targeting.

TARGETING STRATEGY (order matters — cheapest+most-reliable first):

  For "Continue":
    1) role=button[name=Continue]   (ARIA button — most reliable)
    2) text="Continue" (regex, ci)
    3) div:has-text("Continue")
    4) span:has-text("Continue")
    5) iframe scan
    6) force=True click (hidden but present in DOM)
    7) OCR (canvas / cross-origin iframe — last resort, slow)

  For "Get code via SMS":
    Same 7-step ladder, but ALSO:
      - explicit wait_for(state="visible", timeout=...)  ← KEY FIX
      - page settle (networkidle + short wait) after previous click
      - new-tab switch if opened
      - case-insensitive fuzzy match ("Get code via SMS" vs "Get code via text")
"""
import io
import re
import time

from playwright.sync_api import sync_playwright
# ============================================================
# CAPTCHA — download + OCR + solve
# ============================================================
import base64
import io
from PIL import Image, ImageOps, ImageFilter

# ============================================================
# NO-ACCOUNT-FOUND CHECK
# ============================================================

def _check_no_account_error(page, timeout_ms: int = 2500):
    """
    After Continue#1 click, check whether Facebook showed the
    'No account found' error span.

    Wait up to `timeout_ms` for React to render the error message.
    Looks inside <span> tags first (as user described), then falls
    back to any element with the text.

    Returns (found: bool, message: str|None).
    """
    pattern = re.compile(
        r"(No account found|We couldn't find your account"
        r"|Your Meta Account doesn't have a Facebook profile)",
        re.IGNORECASE)
    deadline = time.time() + (timeout_ms / 1000.0)

    while time.time() < deadline:
        # ---- primary: spans ----
        try:
            spans = page.locator("span").filter(has_text=pattern)
            n = spans.count()
            for i in range(n):
                try:
                    el = spans.nth(i)
                    if el.is_visible():
                        txt = el.inner_text().strip()
                        if "no account found" in txt.lower():
                            return True, txt
                except Exception:
                    continue
        except Exception:
            pass

        # ---- fallback: any element ----
        try:
            alt = page.get_by_text(pattern)
            m = min(alt.count(), 5)
            for i in range(m):
                try:
                    el = alt.nth(i)
                    if el.is_visible():
                        txt = el.inner_text().strip()
                        if "no account found" in txt.lower():
                            return True, txt
                except Exception:
                    continue
        except Exception:
            pass

        # pump events + short wait
        try:
            page.wait_for_timeout(200)
        except Exception:
            break

    return False, None

def _download_captcha_via_fetch(page, img_locator, log, worker_id, number):
    """
    ব্রাউজারের ভেতর fetch() চালিয়ে CAPTCHA ইমেজের raw bytes আনে।
    Browser-এর session cookie/Referer auto-attach হয়, তাই 403 হয় না।

    Returns: bytes (image) or None
    """
    try:
        b64 = img_locator.evaluate("""async (img) => {
            const resp = await fetch(img.src, { credentials: 'include' });
            const buf = await resp.arrayBuffer();
            const bytes = new Uint8Array(buf);
            let bin = '';
            for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
            return btoa(bin);
        }""")
        img_bytes = base64.b64decode(b64)
        log(f"[W{worker_id}] {number} → CAPTCHA fetched ({len(img_bytes)}B)")
        return img_bytes
    except Exception as e:
        log(f"[W{worker_id}] {number} → fetch err: {str(e)[:60]}")
        return None


def _download_captcha_via_screenshot(img_locator):
    """Fallback — element-এর screenshot নেয় (fetch fail হলে)।"""
    try:
        return img_locator.screenshot()
    except Exception:
        return None


def _ocr_captcha(img_bytes, log, worker_id, number):
    """
    দুই স্তরের OCR:
      ১) ddddocr  — CAPTCHA-এর জন্য বিশেষ, ~75% সাকসেস
      ২) Tesseract + preprocessing — fallback, ~30% সাকসেস

    Returns: extracted text (str) or None
    """
    # ---------- স্তর ১: ddddocr ----------
    try:
        import ddddocr
        ocr = ddddocr.DdddOcr(show_ad=False)
        text = ocr.classification(img_bytes)
        if text and len(text) >= 3:
            log(f"[W{worker_id}] {number} → OCR [ddddocr]: '{text}'")
            return text
    except ImportError:
        log(f"[W{worker_id}] {number} → ddddocr not installed, using Tesseract")
    except Exception as e:
        log(f"[W{worker_id}] {number} → ddddocr err: {str(e)[:50]}")

    # ---------- স্তর ২: Tesseract ----------
    try:
        img = Image.open(io.BytesIO(img_bytes)).convert("L")
        w, h = img.size
        img = img.resize((w * 2, h * 2), Image.LANCZOS)
        img = ImageOps.autocontrast(img)
        img = img.filter(ImageFilter.SHARPEN)

        candidates = []
        for psm in (7, 8, 13):
            try:
                txt = pytesseract.image_to_string(
                    img,
                    config=(f"--psm {psm} "
                            f"-c tessedit_char_whitelist="
                            f"ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                            f"abcdefghijklmnopqrstuvwxyz0123456789")
                ).strip()
                if txt:
                    candidates.append(txt)
            except Exception:
                continue

        if candidates:
            best = max(candidates, key=len)
            log(f"[W{worker_id}] {number} → OCR [tesseract]: '{best}'")
            return best
    except Exception as e:
        log(f"[W{worker_id}] {number} → tesseract err: {str(e)[:50]}")

    return None


def _detect_and_solve_captcha(page, config, log, worker_id, number,
                              max_retries=3):
    """
    CAPTCHA পেজ ডিটেক্ট → ইমেজ নামাও → OCR → ইনপুটে বসাও → Continue।

    প্রতিটা retry-তে নতুন CAPTCHA লোড হয় (Facebook ভুল হলে নতুন দেয়)।

    Returns: True (সফল) | False (ব্যর্থ, caller error mark করবে)
    """
    img = page.locator('img[src*="captcha"]').first
    inp = page.locator('input[aria-label*="letters and numbers" i]').first

    for attempt in range(1, max_retries + 1):
        log(f"[W{worker_id}] {number} → CAPTCHA attempt {attempt}/{max_retries}")

        # ---- ধাপ ১: ইমেজ নামাও ----
        img_bytes = _download_captcha_via_fetch(page, img, log, worker_id, number)
        if img_bytes is None:
            img_bytes = _download_captcha_via_screenshot(img)
        if not img_bytes:
            log(f"[W{worker_id}] {number} → no CAPTCHA image")
            return False

        # ---- ধাপ ২: OCR ----
        text = _ocr_captcha(img_bytes, log, worker_id, number)
        if not text:
            log(f"[W{worker_id}] {number} → OCR empty, refreshing CAPTCHA")
            try:
                page.reload(wait_until="domcontentloaded", timeout=15000)
                page.wait_for_timeout(1500)
            except Exception:
                pass
            continue

        # ---- ধাপ ৩: ইনপুটে বসাও ----
        try:
            inp.fill(text, timeout=5000)
            log(f"[W{worker_id}] {number} → filled: '{text}'")
        except Exception as e:
            log(f"[W{worker_id}] {number} → fill err: {str(e)[:50]}")
            return False

        # ---- ধাপ ৪: Continue ক্লিক ----
        ok = _click_button_robust(
            page, "Continue", timeout_ms=5000,
            log=log, worker_id=worker_id, number=number,
            label="captcha-continue")
        if not ok:
            log(f"[W{worker_id}] {number} → continue click failed")
            return False

        # ---- ধাপ ৫: সফল হয়েছে? (CAPTCHA এখনো আছে?) ----
        page.wait_for_timeout(1500)
        still_captcha = page.locator('img[src*="captcha"]').count() > 0
        if not still_captcha:
            log(f"[W{worker_id}] {number} → CAPTCHA solved ✔")
            return True

        log(f"[W{worker_id}] {number} → still CAPTCHA (wrong OCR), retry")
        # নতুন CAPTCHA লোড হতে পারে — পরের attempt নতুন OCR করবে

    log(f"[W{worker_id}] {number} → CAPTCHA failed ({max_retries} tries)")
    return False

# ============================================================
# ROBUST INPUT FINDER (desktop + mobile)
# ============================================================
def _find_input_robust(page, sel, timeout_ms, log, worker_id, number):
    """
    Find the phone number input using multiple strategies.
    Handles both desktop (`#_r_2_`) and mobile Facebook layouts
    (`input[type=tel]`, `aria-label` etc.).

    Returns the locator (visible + editable) or None.
    Retries until timeout_ms because mobile page can load slower.
    """
    strategies = []

    # 1. Configured selectors (desktop — still try first)
    if sel.get("target_id"):
        strategies.append(("config.target_id", sel["target_id"]))
    if sel.get("target_input"):
        strategies.append(("config.target_input", sel["target_input"]))

    # 2. Mobile-friendly fallbacks (order matters — most specific first)
    strategies.extend([
        ("type=tel",          'input[type="tel"]'),
        ("name=phone_number", 'input[name="phone_number"]'),
        ("name=email",        'input[name="email"]'),
        ("aria-label phone",  'input[aria-label*="phone" i]'),
        ("aria-label number", 'input[aria-label*="number" i]'),
        ("aria-label mobile", 'input[aria-label*="mobile" i]'),
        ("placeholder phone", 'input[placeholder*="phone" i]'),
        ("placeholder number",'input[placeholder*="number" i]'),
        ("placeholder mobile",'input[placeholder*="mobile" i]'),
        ("aria-invalid any",  'input[aria-invalid]'),
        ("type=text",         'input[type="text"]'),
        ("type=email",        'input[type="email"]'),
    ])

    # dedupe (keep first occurrence)
    seen, unique = set(), []
    for label, s in strategies:
        if s not in seen:
            seen.add(s)
            unique.append((label, s))
    strategies = unique

    deadline = time.time() + (timeout_ms / 1000.0)
    attempt = 0

    while time.time() < deadline:
        attempt += 1
        for label, selector in strategies:
            try:
                loc = page.locator(selector)
                n = loc.count()
                if n == 0:
                    continue
                for i in range(min(n, 5)):
                    try:
                        el = loc.nth(i)
                        # must be visible
                        if not el.is_visible():
                            continue
                        # must be enabled (skip disabled inputs)
                        try:
                            if not el.is_enabled():
                                continue
                        except Exception:
                            pass
                        # must not be readonly
                        try:
                            if el.get_attribute("readonly") is not None:
                                continue
                        except Exception:
                            pass

                        log(f"[W{worker_id}] {number} → "
                            f"input found: {label} ({selector}) "
                            f"#{i}/{n} · attempt {attempt}")
                        return el
                    except Exception:
                        continue
            except Exception:
                continue

        # wait before next round (mobile pages can be slow)
        try:
            page.wait_for_timeout(500)
        except Exception:
            break

    log(f"[W{worker_id}] {number} → "
        f"✘ no input found after {attempt} attempts "
        f"({len(strategies)} strategies tried)")
    return None

# ============================================================
# DEVICE EMULATION helper
# ============================================================
def _get_device_kwargs(playwright_obj, config: dict) -> dict:
    """
    Returns kwargs dict for context creation based on browser_mode.
    Empty dict = desktop (default).
    """
    if config.get("browser_mode") != "mobile":
        return {}
    dev_name = config.get("mobile_device", "Pixel 5")
    try:
        devices = playwright_obj.devices
        if dev_name in devices:
            return dict(devices[dev_name])
    except Exception:
        pass
    return {}

# ============================================================
# SMS OPTION CLICK (multi-variant, visible-first)
# ============================================================
def _click_sms_option(page, log, worker_id, number, timeout_ms=4000):
    """
    Click SMS option by finding the closest radio/label ancestor
    and clicking THAT (not just the text node).
    Handles mobile Facebook where options are radio-style cards.
    """
    variants = [
        "Get code or link via SMS",     # ← NEW — most specific first
        "Get code via SMS",
        "Get a code via number",
        "Send code via SMS",
        "Get code via number",
        "Send code via number",
    ]

    # JS: walk up DOM from text node, click closest radio/label ancestor
    JS_CLICK_ANCESTOR = """(node) => {
        let cur = node;
        for (let i = 0; i < 10; i++) {
            if (!cur) return null;
            const role = cur.getAttribute && cur.getAttribute('role');
            const tag = cur.tagName && cur.tagName.toLowerCase();
            const type = cur.type && String(cur.type).toLowerCase();
            if (role === 'radio' || role === 'button' || tag === 'label' || type === 'radio') {
                cur.scrollIntoView({block: 'center'});
                cur.click();
                return tag + ':' + (role || type || 'label');
            }
            cur = cur.parentElement;
        }
        // fallback: click node itself
        node.scrollIntoView({block: 'center'});
        node.click();
        return 'node';
    }"""

    deadline = time.time() + (timeout_ms / 1000.0)

    while time.time() < deadline:
        for text in variants:
            pat = re.compile(re.escape(text), re.IGNORECASE)
            try:
                loc = page.get_by_text(pat)
                n = loc.count()
            except Exception:
                continue

            for i in range(min(n, 5)):
                try:
                    el = loc.nth(i)
                    if not el.is_visible():
                        continue

                    # ---- Strategy A: JS ancestor click (radio/label) ----
                    try:
                        clicked_tag = el.evaluate(JS_CLICK_ANCESTOR)
                        if clicked_tag:
                            log(f"[W{worker_id}] {number} → "
                                f"SMS radio clicked via JS ({clicked_tag}) "
                                f"text='{text}'")
                            return True
                    except Exception as e:
                        log(f"[W{worker_id}] {number} → JS click err: "
                            f"{str(e)[:50]}")

                    # ---- Strategy B: Playwright click on text ----
                    try:
                        el.click(timeout=1500)
                        log(f"[W{worker_id}] {number} → "
                            f"SMS clicked (text) '{text}'")
                        return True
                    except Exception:
                        pass

                    # ---- Strategy C: click parent ----
                    try:
                        parent = el.locator('xpath=..')
                        if parent.is_visible():
                            parent.click(timeout=1500)
                            log(f"[W{worker_id}] {number} → "
                                f"SMS clicked (parent) '{text}'")
                            return True
                    except Exception:
                        pass
                except Exception:
                    continue

        # ---- Exact "SMS" (short mobile form) ----
        try:
            pat_exact = re.compile(r"^SMS$", re.IGNORECASE)
            loc = page.get_by_text(pat_exact)
            for i in range(min(loc.count(), 5)):
                el = loc.nth(i)
                if not el.is_visible():
                    continue

                try:
                    clicked_tag = el.evaluate(JS_CLICK_ANCESTOR)
                    if clicked_tag:
                        log(f"[W{worker_id}] {number} → "
                            f"SMS radio clicked via JS (exact 'SMS', "
                            f"{clicked_tag})")
                        return True
                except Exception:
                    pass

                try:
                    el.click(timeout=1500)
                    log(f"[W{worker_id}] {number} → "
                        f"SMS clicked (exact 'SMS')")
                    return True
                except Exception:
                    pass
        except Exception:
            pass

        try:
            page.wait_for_timeout(300)
        except Exception:
            break

    log(f"[W{worker_id}] {number} → SMS option not clickable")
    return False

# ============================================================
# COOKIE CONSENT
# ============================================================
def _handle_cookie_consent(page, log, worker_id, number, timeout_ms=3000):
    """
    Click "Allow all cookies" if the consent popup is visible.
    Non-blocking: returns False silently if not found.
    Should be called RIGHT AFTER page.goto() + after_goto delay,
    BEFORE number paste.
    """
    pat = re.compile(r"Allow all cookies", re.IGNORECASE)
    deadline = time.time() + (timeout_ms / 1000.0)

    strategies = [
        ("role=button",
         lambda: page.get_by_role("button", name=pat)),
        ("get_by_text",
         lambda: page.get_by_text(pat)),
        ("div:has-text",
         lambda: page.locator('div:has-text("Allow all cookies")')),
        ("div:has-text (alt case)",
         lambda: page.locator('div:has-text("allow all cookies")')),
    ]

    while time.time() < deadline:
        for desc, factory in strategies:
            try:
                loc = factory()
                n = loc.count()
                for i in range(min(n, 3)):
                    try:
                        el = loc.nth(i)
                        if el.is_visible():
                            el.click(timeout=2500)
                            log(f"[W{worker_id}] {number} → "
                                f"cookies accepted via {desc}")
                            return True
                    except Exception:
                        # try force
                        try:
                            el.click(force=True, timeout=2000)
                            log(f"[W{worker_id}] {number} → "
                                f"cookies accepted (force) via {desc}")
                            return True
                        except Exception:
                            continue
            except Exception:
                continue
        try:
            page.wait_for_timeout(200)
        except Exception:
            break
    return False


# ============================================================
# ROBUST BUTTON CLICK (for Continue after SMS)
# ============================================================
def _click_button_robust(page, text, timeout_ms, log, worker_id, number, label):
    """
    Robust click for dynamically-appearing buttons.
    - Filters by is_visible() AND is_enabled()
    - Reverse iteration (last visible = primary action)
    - Scroll + force fallback per element
    - CSS div[role=button] fallback
    - ENTER key last resort
    """
    pat_exact = re.compile(f"^{re.escape(text)}$", re.IGNORECASE)
    deadline = time.time() + (timeout_ms / 1000.0)

    while time.time() < deadline:
        # ---- strategy 1: role=button (reverse) ----
        try:
            loc = page.get_by_role("button", name=pat_exact)
            n = loc.count()
            for i in range(n - 1, -1, -1):
                el = loc.nth(i)
                if not el.is_visible():
                    continue
                try:
                    if not el.is_enabled():
                        continue
                except Exception:
                    pass
                try:
                    el.click(timeout=2000)
                    log(f"[W{worker_id}] {number} → {label} ✔ "
                        f"(role=button #{i}/{n})")
                    return True
                except Exception:
                    try:
                        el.scroll_into_view_if_needed(timeout=1000)
                        el.click(force=True, timeout=2000)
                        log(f"[W{worker_id}] {number} → {label} ✔ "
                            f"(role=button force #{i}/{n})")
                        return True
                    except Exception:
                        continue
        except Exception:
            pass

        # ---- strategy 2: text exact (reverse) ----
        try:
            loc = page.get_by_text(pat_exact)
            n = loc.count()
            for i in range(n - 1, -1, -1):
                el = loc.nth(i)
                if not el.is_visible():
                    continue
                try:
                    el.click(timeout=2000)
                    log(f"[W{worker_id}] {number} → {label} ✔ "
                        f"(text #{i}/{n})")
                    return True
                except Exception:
                    try:
                        el.scroll_into_view_if_needed(timeout=1000)
                        el.click(force=True, timeout=2000)
                        log(f"[W{worker_id}] {number} → {label} ✔ "
                            f"(text force #{i}/{n})")
                        return True
                    except Exception:
                        continue
        except Exception:
            pass

        # ---- strategy 3: CSS div[role=button] ----
        try:
            loc = page.locator(f'div[role="button"]:has-text("{text}")')
            n = loc.count()
            for i in range(n - 1, -1, -1):
                el = loc.nth(i)
                if not el.is_visible():
                    continue
                try:
                    el.click(timeout=2000)
                    log(f"[W{worker_id}] {number} → {label} ✔ "
                        f"(css #{i}/{n})")
                    return True
                except Exception:
                    continue
        except Exception:
            pass

        try:
            page.wait_for_timeout(400)
        except Exception:
            break

    # ---- last resort: ENTER ----
    try:
        page.keyboard.press("Enter")
        log(f"[W{worker_id}] {number} → {label} ✔ (ENTER)")
        return True
    except Exception:
        pass

    log(f"[W{worker_id}] {number} → {label} ✘ all strategies failed")
    return False

# ============================================================
# TEXT VISIBILITY helpers
# ============================================================
def _has_text_visible(page, text, timeout_ms=2000):
    """Partial text match, case-insensitive. Returns True if visible."""
    pat = re.compile(re.escape(text), re.IGNORECASE)
    deadline = time.time() + (timeout_ms / 1000.0)
    while time.time() < deadline:
        try:
            loc = page.get_by_text(pat)
            for i in range(min(loc.count(), 5)):
                try:
                    if loc.nth(i).is_visible():
                        return True
                except Exception:
                    continue
        except Exception:
            pass
        try:
            page.wait_for_timeout(150)
        except Exception:
            break
    return False


def _has_exact_text_visible(page, text, timeout_ms=2000):
    """Exact text match (avoids 'Continue' matching 'Continue without SMS')."""
    pat = re.compile(f"^{re.escape(text)}$", re.IGNORECASE)
    deadline = time.time() + (timeout_ms / 1000.0)
    while time.time() < deadline:
        try:
            loc = page.get_by_text(pat)
            for i in range(min(loc.count(), 5)):
                try:
                    if loc.nth(i).is_visible():
                        return True
                except Exception:
                    continue
        except Exception:
            pass
        try:
            page.wait_for_timeout(150)
        except Exception:
            break
    return False


# ============================================================
# META ACCOUNTS MATCH — select one + continue
# ============================================================
def _select_meta_account(page, log, worker_id, number):
    """
    Select any one selectable account from the Meta accounts list.
    Tries radio-style elements first (Facebook typical), then fallback.
    """
    strategies = [
        ("div[role=radio]",       lambda: page.locator('div[role="radio"]')),
        ("div[aria-checked=false]", lambda: page.locator('div[aria-checked="false"]')),
        ("input[type=radio]",     lambda: page.locator('input[type="radio"]')),
        ("div[role=button]",      lambda: page.locator('div[role="button"]')),
    ]
    for desc, factory in strategies:
        try:
            loc = factory()
            n = loc.count()
            if n == 0:
                continue
            for i in range(min(n, 6)):
                try:
                    el = loc.nth(i)
                    if el.is_visible():
                        el.click(timeout=3000)
                        log(f"[W{worker_id}] {number} → "
                            f"account selected via {desc}")
                        return True
                except Exception:
                    continue
        except Exception:
            continue
    log(f"[W{worker_id}] {number} → could not select meta account")
    return False


# ============================================================
# FLOW STATE DETECTOR
# ============================================================
_OTP_INDICATORS = [
    "Enter the code",
    "We sent a code",
    "Enter confirmation code",
    "Enter your verification code",
    "Enter the 6-digit code",
]


def _has_otp_page(page, timeout_ms: int = 400) -> bool:
    # Specific OTP entry indicators (substring)
    for ind in _OTP_INDICATORS:
        if _has_text_visible(page, ind, timeout_ms=min(timeout_ms, 200)):
            return True
    # "Confirm your account" must be EXACT — avoids matching
    # "Choose a way to confirm your account" (SMS selection page)
    if _has_exact_text_visible(page, "Confirm your account",
                               timeout_ms=min(timeout_ms, 200)):
        return True
    return False


# ============================================================
# FLAG-BASED FLOW DETECTION (replaces old _detect_flow_state)
# ============================================================
def _detect_flow_flags(page, timeout_ms: int = 400) -> dict:
    """
    Independent visibility flags — no priority ordering.
    """
    return {
        "has_no_account_error": (
            _has_text_visible(page, "No account found", timeout_ms=timeout_ms)
            or _has_text_visible(page, "We couldn't find your account",
                                 timeout_ms=timeout_ms)
            or _has_text_visible(
                page, "Your Meta Account doesn't have a Facebook profile",
                timeout_ms=timeout_ms)
        ),
        # ⭐ NEW: SMS not available → fatal, close tab
        "has_sms_unavailable": (
            _has_text_visible(page, "We can't send SMS right now",
                              timeout_ms=timeout_ms)
            or _has_text_visible(page, "We can't send SMS",
                                 timeout_ms=timeout_ms)
            or _has_text_visible(page, "Couldn't send SMS",
                                 timeout_ms=timeout_ms)
            or _has_text_visible(page, "Unable to send SMS",
                                 timeout_ms=timeout_ms)
        ),
        "has_meta_accounts": _has_text_visible(
            page, "These Meta Accounts match", timeout_ms=timeout_ms),
        "has_try_another_way": _has_text_visible(
            page, "Try another way", timeout_ms=timeout_ms),
        "has_sms_option": (
            _has_text_visible(page, "Get code or link via SMS", timeout_ms=timeout_ms)
            or _has_text_visible(page, "Get code via SMS", timeout_ms=timeout_ms)
            or _has_text_visible(page, "Get a code via number", timeout_ms=timeout_ms)
            or _has_text_visible(page, "Send code via SMS", timeout_ms=timeout_ms)
            or _has_text_visible(page, "Get code via number", timeout_ms=timeout_ms)
            or _has_exact_text_visible(page, "SMS", timeout_ms=timeout_ms)
            or _has_text_visible(page, "SMS", timeout_ms=timeout_ms)
        ),
        "has_continue": _has_exact_text_visible(
            page, "Continue", timeout_ms=timeout_ms),
        "has_otp_page": _has_otp_page(page, timeout_ms=timeout_ms),
        "has_captcha": (
            page.locator('img[src*="captcha"]').count() > 0
            and page.locator('input[aria-label*="letters and numbers" i]').count() > 0
        ),
    }

# ============================================================
# STEP 0 — helpers
# ============================================================
def _checkpoint(pause_event, stop_events):
    """STOP/pause check. Returns True to continue, False to stop."""
    if any(e.is_set() for e in stop_events):
        return False
    while not pause_event.is_set():
        if any(e.is_set() for e in stop_events):
            return False
        time.sleep(0.2)
    return True

# ============================================================
# STRATEGY A — one attempt, returns (ok, strategy_name)
# ============================================================
def _try_click_strategy(page, locator_factory, desc, timeout_ms,
                        log, worker_id, number, label,
                        force_click: bool = False):
    """Returns True on success. Logs each attempt with #number."""
    try:
        loc = locator_factory()
    except Exception as e:
        log(f"[W{worker_id}] {number} | {label} | ✗ {desc} | "
            f"build error: {str(e)[:50]}")
        return False

    try:
        loc.first.wait_for(state="visible", timeout=timeout_ms)
    except Exception as e:
        log(f"[W{worker_id}] {number} | {label} | ✗ {desc} | "
            f"not visible ({str(e)[:50]})")
        return False

    try:
        loc.first.click(timeout=5000, force=force_click)
        log(f"[W{worker_id}] {number} | {label} | ✔ {desc} | click ok"
            + (" [force]" if force_click else ""))
        return True
    except Exception as e:
        log(f"[W{worker_id}] {number} | {label} | ✗ {desc} | "
            f"click error: {str(e)[:50]}")
        return False


# ============================================================
# STRATEGY B — iframe scan (numbered #5)
# ============================================================
def _try_click_iframe(page, text, timeout_ms, log, worker_id, number, label):
    pat = re.compile(re.escape(text), re.IGNORECASE)
    frames = list(page.frames)
    if not frames:
        return False
    for idx, frame in enumerate(frames):
        try:
            loc = frame.get_by_text(pat)
            if loc.count() > 0:
                loc.first.wait_for(state="visible", timeout=2000)
                loc.first.click(timeout=5000)
                log(f"[W{worker_id}] {number} | {label} | ✔ "
                    f"#5 iframe#{idx} | click ok")
                return True
        except Exception:
            continue
    log(f"[W{worker_id}] {number} | {label} | ✗ "
        f"#5 iframe scan | no match in {len(frames)} frame(s)")
    return False


# ============================================================
# STRATEGY C — OCR (numbered #7, last resort)
# ============================================================
def _try_click_ocr(page, text, log, worker_id, number, label):
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        log(f"[W{worker_id}] {number} | {label} | ✗ #7 OCR | "
            f"libs not installed (pip install pytesseract pillow)")
        return False

    pytesseract.pytesseract.tesseract_cmd = (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe")

    try:
        png = page.screenshot()
        img = Image.open(io.BytesIO(png))
        data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)

        pat = re.compile(re.escape(text), re.IGNORECASE)
        for i, txt in enumerate(data["text"]):
            if pat.search(txt):
                x = data["left"][i] + data["width"][i] // 2
                y = data["top"][i] + data["height"][i] // 2
                page.mouse.click(x, y)
                log(f"[W{worker_id}] {number} | {label} | ✔ #7 OCR | "
                    f"clicked @({x},{y}) text='{txt}'")
                return True
        log(f"[W{worker_id}] {number} | {label} | ✗ #7 OCR | text not found")
    except Exception as e:
        log(f"[W{worker_id}] {number} | {label} | ✗ #7 OCR | "
            f"error: {str(e)[:50]}")
    return False


# ============================================================
# MASTER click-by-text — numbered strategy ladder
# ============================================================
def _click_text(page, text, timeout_ms, log, worker_id, number,
                label, prefer_last: bool = True, text_first: bool = False):
    """
    Numbered strategy ladder.
      text_first=False (default, for Continue): role → text → div → span
      text_first=True  (for SMS option):        text → div → span → role
    """
    if not text:
        return False

    log(f"[W{worker_id}] {number} | {label} | === START targeting '{text}' ===")

    exact_pat = re.compile(f"^{re.escape(text)}$", re.IGNORECASE)
    any_pat = re.compile(re.escape(text), re.IGNORECASE)

    if text_first:
        dom_strategies = [
            ("#2 text exact(ci)", lambda: page.get_by_text(exact_pat)),
            ("#3 div:has-text",   lambda: page.locator(f'div:has-text("{text}")')),
            ("#4 span:has-text",  lambda: page.locator(f'span:has-text("{text}")')),
            ("#1 role=button",    lambda: page.get_by_role("button", name=exact_pat)),
        ]
    else:
        dom_strategies = [
            ("#1 role=button",    lambda: page.get_by_role("button", name=exact_pat)),
            ("#2 text exact(ci)", lambda: page.get_by_text(exact_pat)),
            ("#3 div:has-text",   lambda: page.locator(f'div:has-text("{text}")')),
            ("#4 span:has-text",  lambda: page.locator(f'span:has-text("{text}")')),
        ]

    for desc, factory in dom_strategies:
        if _try_click_strategy(page, factory, desc, timeout_ms,
                               log, worker_id, number, label):
            log(f"[W{worker_id}] {number} | {label} | ⭐⭐⭐ WINNER: {desc}")
            return True

    if _try_click_iframe(page, text, timeout_ms, log, worker_id, number, label):
        log(f"[W{worker_id}] {number} | {label} | ⭐⭐⭐ WINNER: #5 iframe")
        return True

    try:
        loc = page.get_by_text(any_pat)
        n = loc.count()
        if n > 0:
            loc.last.click(force=True, timeout=5000)
            log(f"[W{worker_id}] {number} | {label} | "
                f"⭐⭐⭐ WINNER: #6 force=True (of {n} matches)")
            return True
        else:
            log(f"[W{worker_id}] {number} | {label} | ✗ #6 force=True | no DOM match")
    except Exception as e:
        log(f"[W{worker_id}] {number} | {label} | ✗ #6 force=True | "
            f"error: {str(e)[:50]}")

    if _try_click_ocr(page, text, log, worker_id, number, label):
        log(f"[W{worker_id}] {number} | {label} | ⭐⭐⭐ WINNER: #7 OCR")
        return True

    log(f"[W{worker_id}] {number} | {label} | ❌ ALL 7 STRATEGIES FAILED — '{text}'")
    return False


# ============================================================
# Page settle — wait for SPA to finish loading
# (solves: "page ta load hoy nai kintu state change hoye option ase")
# ============================================================
def _settle_page(page, context, timeout_ms, log, worker_id, number):
    """
    After a click that triggers navigation/re-render:
      1. pump events briefly
      2. switch to newest tab if opened
      3. wait for networkidle (bounded — FB never fully idle)
    Returns the (possibly switched) page.
    """
    # short pump — new tab registers
    try:
        page.wait_for_timeout(500)
    except Exception:
        pass

    # new tab check
    try:
        if len(context.pages) > 1:
            page = context.pages[-1]
            log(f"[W{worker_id}] {number} → switched to new tab")
    except Exception:
        pass

    # networkidle — bounded (SPA background requests continue)
    try:
        page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 8000))
    except Exception:
        # timeout is expected on FB; carry on
        pass

    return page


# ============================================================
# Manual close — event-pumping poll
# ============================================================
def _wait_manual_close(page, context, browser, stop_events,
                       log, worker_id, number):
    closed = {"flag": False}

    def _on_close(*_a, **_kw):
        closed["flag"] = True

    try: page.on("close", _on_close)
    except Exception: pass
    try: context.on("close", _on_close)
    except Exception: pass
    if browser is not None:
        try: browser.on("disconnected", _on_close)
        except Exception: pass

    log(f"[W{worker_id}] {number} → waiting for manual close...")

    while not closed["flag"]:
        if any(e.is_set() for e in stop_events):
            log(f"[W{worker_id}] {number} → STOP during manual wait")
            return False
        # ⭐ pump events — time.sleep() blocks Playwright event loop
        try:
            page.wait_for_timeout(300)
        except Exception:
            closed["flag"] = True
            break
        try:
            if page.is_closed():
                closed["flag"] = True
                break
        except Exception:
            closed["flag"] = True
            break
        if browser is not None:
            try:
                if not browser.is_connected():
                    closed["flag"] = True
                    break
            except Exception:
                closed["flag"] = True
                break
        try:
            if len(context.pages) == 0:
                closed["flag"] = True
                break
        except Exception:
            closed["flag"] = True
            break

    log(f"[W{worker_id}] {number} → manual close detected ✔")
    return True


# ============================================================
# MAIN PROCESS
# ============================================================
def process_number(config, number, log, worker_id, pause_event, stop_events):
    """
    Full flow:
      launch → goto → fill → continue#1
      → settle → sms-option → settle → continue#2
      → close (auto/manual)
    """
    browser = None
    context = None

    try:
        with sync_playwright() as p:
            # ---- launch options ----
            launch_kwargs = {"headless": config.get("headless", False)}
            chromium_dir = config.get("chromium_directory", "").strip()
            if chromium_dir:
                launch_kwargs["executable_path"] = chromium_dir

            # ---------- STEP 2: session mode + device emulation ----------
            device_kwargs = _get_device_kwargs(p, config)

            session_mode = config.get("session_mode", "fresh")
            if session_mode == "continue":
                user_dir = config.get("user_data_dir", "./user_data")
                context = p.chromium.launch_persistent_context(
                    user_data_dir=user_dir,
                    **launch_kwargs,
                    **device_kwargs)
                browser = None
            else:
                browser = p.chromium.launch(**launch_kwargs)
                context = browser.new_context(**device_kwargs)

            if config.get("browser_mode") == "mobile":
                log(f"[W{worker_id}] {number} → mode=mobile "
                    f"({config.get('mobile_device','Pixel 5')})")
            else:
                log(f"[W{worker_id}] {number} → mode=desktop")

            if not _checkpoint(pause_event, stop_events):
                return False, "stopped"

            page = context.new_page()

            timeout = config.get("timeout_ms", 30000)
            delays = config.get("delays", {})
            after_goto = delays.get("after_goto", 0)
            after_fill = delays.get("after_fill", 0)
            after_click = delays.get("after_click", 0)

            # ---- navigate ----
            page.goto(config.get("target_url", ""), timeout=timeout)
            log(f"[W{worker_id}] {number} → navigated")
            if after_goto:
                time.sleep(after_goto / 1000)
                
            # ⭐ Cookie consent (non-blocking)
            try:
                _handle_cookie_consent(page, log, worker_id, number,
                                       timeout_ms=3000)
            except Exception:
                pass
            
            if not _checkpoint(pause_event, stop_events):
                return False, "stopped"

            # ---------- STEP 5: find input (robust) ----------
            sel = config.get("selectors", {})
            target = _find_input_robust(page, sel, timeout, log,
                                        worker_id, number)
            if target is None:
                return False, "input not found"

            # ---- fill ----
            target.fill(number, timeout=timeout)
            log(f"[W{worker_id}] {number} → filled")
            if after_fill:
                time.sleep(after_fill / 1000)
            if not _checkpoint(pause_event, stop_events):
                return False, "stopped"

            # ================================================
            # STEP 1 — Continue #1 (phone submit)
            # ================================================
            continue_text = sel.get("submit_button_text", "").strip() or "Continue"
            if not _click_text(page, continue_text, timeout,
                               log, worker_id, number,
                               label="continue#1"):
                return False, "continue#1 not found"

            # ---- settle: SPA navigation + new-tab switch ----
            page = _settle_page(page, context, timeout,
                                log, worker_id, number)
            if after_click:
                time.sleep(after_click / 1000)
            if not _checkpoint(pause_event, stop_events):
                return False, "stopped"
            
            # ⭐ NEW: "No account found" check
            has_err, err_txt = _check_no_account_error(page, timeout_ms=2500)
            if has_err:
                log(f"[W{worker_id}] {number} → "
                    f"⚠ No account found — closing tab")
                return False, "No account found"

            # ================================================
            # STEP 2 — "Get code via SMS"
            # (this is where earlier code failed — now uses
            #  explicit wait + regex + iframe + force + OCR)
            # ================================================
            sms_text = sel.get("sms_option_text", "").strip() or "Get code via SMS"
            if not _click_text(page, sms_text, timeout,
                               log, worker_id, number,
                               label="sms-option", text_first=True):
                return False, f"'{sms_text}' not found"

            # ---- settle again ----
            page = _settle_page(page, context, timeout,
                                log, worker_id, number)
            if after_click:
                time.sleep(after_click / 1000)
            if not _checkpoint(pause_event, stop_events):
                return False, "stopped"

            # ================================================
            # STEP 3 — Continue #2 (final submit)
            # ================================================
            if not _click_text(page, continue_text, timeout,
                               log, worker_id, number,
                               label="continue#2"):
                return False, "continue#2 not found"

            if after_click:
                time.sleep(after_click / 1000)

            # ================================================
            # STEP 4 — Wait before close (default 30s)
            # ⭐ এখানে browser খোলা থাকবে, user দেখতে পারবে
            #    কী হচ্ছে — SMS code আসার সুযোগও থাকবে।
            # ================================================
            wait_after = delays.get("wait_after_submit", 30000)
            if wait_after and wait_after > 0:
                log(f"[W{worker_id}] {number} → waiting "
                    f"{wait_after/1000:.0f}s before close...")

                # ⭐ page.wait_for_timeout() use korchi (time.sleep na)
                #    — Playwright events pump hobe; page bondho hole
                #    wait break hobe.
                try:
                    page.wait_for_timeout(wait_after)
                    log(f"[W{worker_id}] {number} → wait done")
                except Exception as e:
                    # page/user close korle ekhane exception ashe
                    log(f"[W{worker_id}] {number} → wait interrupted "
                        f"(page closed): {str(e)[:50]}")
                    # manual close hoye geche — treat as success
                    return True, None

            # ================================================
            # STEP 5 — close mode
            # ================================================
            if config.get("close_mode", "auto") == "manual":
                if not _wait_manual_close(
                    page, context, browser,
                    stop_events, log, worker_id, number):
                    return False, "stopped"
            else:
                log(f"[W{worker_id}] {number} → auto close")
                
            return True, None

    except Exception as e:
        return False, str(e)

    finally:
        try:
            if context: context.close()
        except Exception: pass
        try:
            if browser: browser.close()
        except Exception: pass