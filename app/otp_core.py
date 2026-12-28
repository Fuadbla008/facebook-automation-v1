"""
otp_core.py
-----------
OTP Account automation bot.

Restart-safe: each start() creates a fresh stop_event; workers capture
their run's event explicitly, so old (still-running) workers never
interfere with a new run.

Max active inherits from config["max_concurrent"] (browser settings).
"""
import threading
import time

from playwright.sync_api import sync_playwright

from .api_client import ScarFaceClient
from .process import (_click_text, _settle_page, _check_no_account_error,
                      _has_text_visible, _has_exact_text_visible,
                      _detect_flow_flags, _select_meta_account,
                      _handle_cookie_consent, _click_button_robust,
                      _click_sms_option, _has_otp_page,
                      _get_device_kwargs, _find_input_robust,
                      _detect_and_solve_captcha)      # ← NEW


class OTPBot:
    def __init__(self, log, db, config_mgr):
        self.log = log
        self.db = db
        self.config_mgr = config_mgr

        api_cfg = config_mgr.get().get("scarface_api", {})
        self.api = ScarFaceClient(
            api_cfg.get("api_key", ""), api_cfg.get("base_url"))

        self.stop_event = threading.Event()
        self.running = False
        self.current_range = None
        self.top_ranges = []          # [{"range":str,"sid":str,"hits":int}]
        self.lock = threading.Lock()
        self._worker_seq = 0

    # ============================================================
    def start(self):
        with self.lock:
            if self.running:
                self.log("[OTP] Already running")
                return
            fresh = threading.Event()     # ⭐ fresh event per run
            self.stop_event = fresh
            self.running = True
            self._worker_seq = 0
            self.top_ranges = []

        api_cfg = self.config_mgr.get().get("scarface_api", {})
        self.api.api_key = api_cfg.get("api_key", "")
        self.api.headers["X-API-Key"] = self.api.api_key

        if not self.api.api_key:
            self.log("[OTP] ERROR: API key not set")
            self.running = False
            return

        ping = self.api.ping()
        if not ping.get("authenticated"):
            self.log(f"[OTP] Auth failed: {ping}")
            self.running = False
            return

        self.log(f"[OTP] Bot STARTED (mode={api_cfg.get('range_mode','auto')})")
        self.log(f"[OTP] user={ping.get('user_id','?')[:12]}")

        threading.Thread(target=self._console_loop,
                         args=(fresh,), daemon=True).start()
        threading.Thread(target=self._allocator_loop,
                         args=(fresh,), daemon=True).start()

    def stop(self):
        self.log("[OTP] STOP requested")
        self.stop_event.set()
        self.running = False

    def is_running(self):
        return self.running

    def set_manual_range(self, range_str):
        with self.lock:
            self.current_range = range_str
        api_cfg = self.config_mgr.get().get("scarface_api", {})
        api_cfg["range_mode"] = "manual"
        api_cfg["manual_range"] = range_str
        self.config_mgr.update(scarface_api=api_cfg)
        self.log(f"[OTP] Manual range set: {range_str}")

    def get_snapshot(self):
        c = self.db.otp_get_counts()
        return {
            "active": c.get("allocated", 0) + c.get("processing", 0),
            "processing": c.get("processing", 0),
            "allocated": c.get("allocated", 0),
            "otp_received": c.get("otp_received", 0),
            "error": c.get("error", 0),
            "total": sum(c.values()),
            "range": self.current_range or "-",
        }

    def get_top_ranges(self):
        with self.lock:
            return list(self.top_ranges)

    # ============================================================
    # CONSOLE POLLER
    # ============================================================
    def _console_loop(self, stop_ev):
        while not stop_ev.is_set():
            try:
                self._refresh_range()
            except Exception as e:
                self.log(f"[OTP] console err: {e}")

            api_cfg = self.config_mgr.get().get("scarface_api", {})
            if api_cfg.get("range_mode") == "manual":
                stop_ev.wait(5)
            else:
                stop_ev.wait(int(api_cfg.get("console_refresh_sec", 15)))

    def _refresh_range(self):
        api_cfg = self.config_mgr.get().get("scarface_api", {})

        if api_cfg.get("range_mode") == "manual":
            manual = api_cfg.get("manual_range", "").strip()
            if manual and manual != self.current_range:
                self.current_range = manual
                self.log(f"[OTP] Manual range: {manual}")
            self._refresh_top5(api_cfg)
            return

        target_sid = api_cfg.get("target_service", "Facebook")
        data = self.api.console(limit=100)
        if not isinstance(data, dict):
            return
        hits = data.get("data", {}).get("hits", [])
        fb_hits = [h for h in hits if h.get("sid") == target_sid]
        if not fb_hits:
            self.log(f"[OTP] No '{target_sid}' hits")
            return

        counts, sid_by_range = {}, {}
        for h in fb_hits[:50]:
            r = h.get("range", "")
            if r:
                counts[r] = counts.get(r, 0) + 1
                sid_by_range[r] = h.get("sid", target_sid)

        top5 = sorted(counts.items(), key=lambda x: -x[1])[:5]
        with self.lock:
            self.top_ranges = [
                {"range": r, "sid": sid_by_range.get(r, target_sid), "hits": c}
                for r, c in top5
            ]

        if top5 and top5[0][0] != self.current_range:
            self.current_range = top5[0][0]
            self.log(f"[OTP] ⭐ New top range: {top5[0][0]} "
                     f"(hits={top5[0][1]}/{len(fb_hits)})")

    def _refresh_top5(self, api_cfg):
        try:
            target_sid = api_cfg.get("target_service", "Facebook")
            data = self.api.console(limit=50)
            if not isinstance(data, dict):
                return
            hits = data.get("data", {}).get("hits", [])
            fb_hits = [h for h in hits if h.get("sid") == target_sid]
            counts, sid_by_range = {}, {}
            for h in fb_hits[:50]:
                r = h.get("range", "")
                if r:
                    counts[r] = counts.get(r, 0) + 1
                    sid_by_range[r] = h.get("sid", target_sid)
            top5 = sorted(counts.items(), key=lambda x: -x[1])[:5]
            with self.lock:
                self.top_ranges = [
                    {"range": r, "sid": sid_by_range.get(r, target_sid), "hits": c}
                    for r, c in top5
                ]
        except Exception:
            pass

    # ============================================================
    # ALLOCATOR
    # ============================================================
    def _allocator_loop(self, stop_ev):
        while not stop_ev.is_set():
            try:
                self._try_allocate(stop_ev)
            except Exception as e:
                self.log(f"[OTP] allocator err: {e}")
            stop_ev.wait(3)

    def _try_allocate(self, stop_ev):
        # ⭐ INHERIT max active from browser settings
        cfg = self.config_mgr.get()
        max_active = int(cfg.get("max_concurrent", 3))

        if self.db.otp_get_active_count() >= max_active:
            return
        if not self.current_range:
            return

        rid = self.current_range.replace("XXX", "").strip()
        if not rid:
            return

        resp = self.api.getnum(rid)
        data = resp.get("data") if isinstance(resp, dict) else None
        if not data:
            msg = resp.get("message", "?")[:50] if isinstance(resp, dict) else "?"
            self.log(f"[OTP] No stock rid={rid} ({msg})")
            return

        api_id = data.get("id", "")
        msisdn = data.get("full_number", "")
        if not api_id or not msisdn:
            return

        if not self.db.otp_add(api_id, msisdn, data.get("country", ""),
                               data.get("operator", ""), self.current_range):
            return

        self.log(f"[OTP] Allocated {msisdn} (id={api_id[:8]})")
        threading.Thread(target=self._worker,
                         args=(api_id, msisdn, stop_ev),
                         daemon=True).start()

    # ============================================================
    # WORKER
    # ============================================================
    def _worker(self, api_id, msisdn, stop_ev):
        with self.lock:
            self._worker_seq += 1
            wid = self._worker_seq

        tag = api_id[:8]
        self.log(f"[OTP-W{wid}] Starting {msisdn} (id={tag})")
        self.db.otp_update_status(api_id, "processing")

        browser = context = page = None
        try:
            cfg = self.config_mgr.get()
            with sync_playwright() as p:
                lk = {"headless": cfg.get("headless", False)}
                cd = cfg.get("chromium_directory", "").strip()
                if cd:
                    lk["executable_path"] = cd

                # ---- device emulation ----
                device_kwargs = _get_device_kwargs(p, cfg)

                browser = p.chromium.launch(**lk)
                context = browser.new_context(**device_kwargs)
                page = context.new_page()

                if cfg.get("browser_mode") == "mobile":
                    self.log(f"[OTP-W{wid}] {msisdn} → mobile mode "
                             f"({cfg.get('mobile_device','Pixel 5')})")
                else:
                    self.log(f"[OTP-W{wid}] {msisdn} → desktop mode")

                if stop_ev.is_set():
                    return

                timeout = cfg.get("timeout_ms", 30000)
                delays = cfg.get("delays", {})
                page.goto(cfg.get("target_url", ""), timeout=timeout)
                self.log(f"[OTP-W{wid}] {msisdn} → navigated")
                if delays.get("after_goto"):
                    time.sleep(delays["after_goto"] / 1000)
                    
                # ⭐ Cookie consent (non-blocking)
                try:
                    _handle_cookie_consent(page, self.log, wid, msisdn,
                                           timeout_ms=3000)
                except Exception as e:
                    self.log(f"[OTP-W{wid}] cookie handler err: {e}")

                if stop_ev.is_set():
                    return

                # ---- find input (robust — desktop + mobile) ----
                sel = cfg.get("selectors", {})
                target = _find_input_robust(page, sel, timeout,
                                            self.log, wid, msisdn)
                if target is None:
                    self.db.otp_update_status(api_id, "error",
                                              error="input not found")
                    self.log(f"[OTP-W{wid}] {msisdn} → "
                             f"✘ input not found")
                    return

                target.fill(msisdn.lstrip("+"), timeout=timeout)
                self.log(f"[OTP-W{wid}] {msisdn} → filled")
                if delays.get("after_fill"):
                    time.sleep(delays["after_fill"] / 1000)

                if stop_ev.is_set():
                    return

                if not _click_text(page,
                                   sel.get("submit_button_text", "Continue"),
                                   timeout, self.log, wid, msisdn, "continue#1"):
                    self.db.otp_update_status(api_id, "error",
                                              error="continue#1 failed")
                    return

                page = _settle_page(page, context, timeout, self.log, wid, msisdn)
                if delays.get("after_click"):
                    time.sleep(delays["after_click"] / 1000)
                if stop_ev.is_set():
                    return

                # ============================================
                # STATE-MACHINE LOOP (flag-based)
                # - Manual back nav resilient (cooldown re-detect)
                # - Both SMS + Continue visible → try Continue first
                # - Stall timer resets only on SUCCESSFUL action
                # ============================================
                STALL_LIMIT = 20
                COOLDOWN = 3
                last_progress = time.time()
                last_act: dict[str, float] = {}

                def can_act(name: str) -> bool:
                    t = last_act.get(name)
                    return t is None or (time.time() - t > COOLDOWN)

                def mark_act(name: str):
                    last_act[name] = time.time()
                    nonlocal last_progress
                    last_progress = time.time()

                reached_otp = False
                sms_clicked = False
                continue2_clicked = False

                for iteration in range(120):
                    if stop_ev.is_set():
                        return

                    # stall check
                    if time.time() - last_progress > STALL_LIMIT:
                        self.db.otp_update_status(
                            api_id, "error",
                            error=f"flow stuck {STALL_LIMIT}s")
                        self.log(f"[OTP-W{wid}] {msisdn} → "
                                 f"✘ STALLED {STALL_LIMIT}s")
                        return

                    # page closed check
                    try:
                        if page.is_closed():
                            self.db.otp_update_status(
                                api_id, "error",
                                error="page closed externally")
                            self.log(f"[OTP-W{wid}] {msisdn} → "
                                     f"page closed externally")
                            return
                    except Exception:
                        return

                    flags = _detect_flow_flags(page, timeout_ms=200)
                    
                    # ⭐⭐⭐ ---- 0. CAPTCHA challenge (highest priority) ----
                    if flags.get("has_captcha"):
                        if can_act("captcha"):
                            self.log(f"[OTP-W{wid}] {msisdn} → "
                                     f"CAPTCHA detected, solving")
                            solved = _detect_and_solve_captcha(
                                page, cfg, self.log, wid, msisdn,
                                max_retries=3)
                            if solved:
                                mark_act("captcha")
                                page = _settle_page(
                                    page, context, timeout,
                                    self.log, wid, msisdn)
                                # CAPTCHA শেষ → পরের iter-এ OTP page detect হবে
                                continue
                            else:
                                self.db.otp_update_status(
                                    api_id, "error",
                                    error="CAPTCHA could not be solved")
                                self.log(f"[OTP-W{wid}] {msisdn} → "
                                         f"✘ CAPTCHA failed")
                                return
                        else:
                            page.wait_for_timeout(400)
                            continue

                    # ---- 1. TERMINAL: OTP page ----
                    if flags["has_otp_page"]:
                        reached_otp = True
                        if _has_text_visible(page, "Confirm your account",
                                             timeout_ms=200):
                            self.log(f"[OTP-W{wid}] {msisdn} → "
                                     f"✓ 'Confirm your account' page reached")
                        else:
                            self.log(f"[OTP-W{wid}] {msisdn} → "
                                     f"✓ OTP page reached")
                        break

                    # ---- 2. FATAL: No account ----
                    if flags["has_no_account_error"]:
                        # Determine which variant for precise logging
                        if _has_text_visible(
                                page, "Your Meta Account doesn't have a Facebook profile",
                                timeout_ms=100):
                            err_msg = "Meta Account has no Facebook profile"
                        elif _has_text_visible(
                                page, "We couldn't find your account",
                                timeout_ms=100):
                            err_msg = "We couldn't find your account"
                        else:
                            err_msg = "No account found"
                        self.db.otp_update_status(
                            api_id, "error", error=err_msg)
                        self.log(f"[OTP-W{wid}] {msisdn} → ⚠ {err_msg}")
                        return
                    
                    # ---- 2.5 FATAL: SMS unavailable ----
                    # "We can't send SMS right now" — no point retrying,
                    # close tab + mark error immediately.
                    if flags.get("has_sms_unavailable"):
                        self.db.otp_update_status(
                            api_id, "error",
                            error="We can't send SMS right now")
                        self.log(f"[OTP-W{wid}] {msisdn} → "
                                 f"⚠ We can't send SMS right now "
                                 f"— closing tab")
                        return
                    
                    # ---- 2.5 Try another way (mobile intermediate) ----
                    # Appears in mobile after Continue#1. Clicking it
                    # reveals the SMS option page.
                    # Only click if SMS option is NOT yet visible (avoid
                    # re-clicking when already on SMS page).
                    if flags["has_try_another_way"] and not flags["has_sms_option"]:
                        if can_act("try_another"):
                            self.log(f"[OTP-W{wid}] {msisdn} → "
                                     f"'Try another way' button, clicking")
                            ok = _click_text(
                                page, "Try another way", timeout,
                                self.log, wid, msisdn,
                                "try-another-way", text_first=False)
                            if ok:
                                mark_act("try_another")
                                page = _settle_page(
                                    page, context, timeout,
                                    self.log, wid, msisdn)
                                if delays.get("after_click"):
                                    time.sleep(delays["after_click"] / 1000)
                                continue
                            else:
                                self.log(f"[OTP-W{wid}] {msisdn} → "
                                         f"'Try another way' click failed")
                        page.wait_for_timeout(400)
                        continue

                    # ---- 3. Meta accounts ----
                    if flags["has_meta_accounts"]:
                        if can_act("meta"):
                            self.log(f"[OTP-W{wid}] {msisdn} → "
                                     f"Meta accounts, selecting")
                            _select_meta_account(page, self.log, wid, msisdn)
                            mark_act("meta")
                            page.wait_for_timeout(400)

                        if flags["has_continue"] and can_act("meta_continue"):
                            ok = _click_button_robust(
                                page, "Continue", timeout_ms=4000,
                                log=self.log, worker_id=wid,
                                number=msisdn, label="continue-meta")
                            if ok:
                                mark_act("meta_continue")
                                page = _settle_page(
                                    page, context, timeout,
                                    self.log, wid, msisdn)
                                if delays.get("after_click"):
                                    time.sleep(delays["after_click"] / 1000)
                                # reset later phases (back nav)
                                sms_clicked = False
                                continue2_clicked = False
                                last_act.pop("sms", None)
                                last_act.pop("continue", None)
                                last_act.pop("try_another", None)
                        else:
                            page.wait_for_timeout(400)
                        continue

                    # ---- 4. SMS option (radio list) ----
                    if flags["has_sms_option"]:
                        # Phase 1: click SMS option FIRST (to select its radio)
                        if not sms_clicked and can_act("sms"):
                            self.log(f"[OTP-W{wid}] {msisdn} → "
                                     f"Clicking SMS option to select")
                            ok = _click_sms_option(
                                page, self.log, wid, msisdn, timeout_ms=4000)
                            if ok:
                                sms_clicked = True
                                mark_act("sms")
                                page = _settle_page(
                                    page, context, timeout,
                                    self.log, wid, msisdn)
                                if delays.get("after_click"):
                                    time.sleep(delays["after_click"] / 1000)
                                continue

                        # Phase 2: SMS selected → click Continue
                        if sms_clicked and not continue2_clicked:
                            if flags["has_continue"] and can_act("continue"):
                                self.log(f"[OTP-W{wid}] {msisdn} → "
                                         f"SMS selected, clicking Continue")
                                ok = _click_button_robust(
                                    page, "Continue", timeout_ms=4000,
                                    log=self.log, worker_id=wid,
                                    number=msisdn, label="continue#2")
                                if ok:
                                    continue2_clicked = True
                                    mark_act("continue")
                                    page = _settle_page(
                                        page, context, timeout,
                                        self.log, wid, msisdn)
                                    if delays.get("after_click"):
                                        time.sleep(delays["after_click"] / 1000)
                                    continue

                        # Phase 3: both clicked but page stuck → SMS radio
                        # didn't toggle → retry SMS click
                        if sms_clicked and continue2_clicked:
                            if can_act("sms_retry"):
                                self.log(f"[OTP-W{wid}] {msisdn} → "
                                         f"Page not advanced, retrying SMS radio")
                                if _click_sms_option(
                                        page, self.log, wid, msisdn,
                                        timeout_ms=3000):
                                    mark_act("sms_retry")
                                    # Reset continue flag → try again next iter
                                    continue2_clicked = False
                                    page = _settle_page(
                                        page, context, timeout,
                                        self.log, wid, msisdn)
                                    if delays.get("after_click"):
                                        time.sleep(delays["after_click"] / 1000)
                                    continue

                        page.wait_for_timeout(400)
                        continue

                    # ---- 5. Continue only (SMS text gone, post-SMS) ----
                    if flags["has_continue"] and can_act("continue"):
                        # ⭐ Guard: if we already clicked continue#2 but
                        # SMS was never clicked → SMS selection likely failed
                        if continue2_clicked and not sms_clicked:
                            self.log(f"[OTP-W{wid}] {msisdn} → "
                                     f"continue failed before, retrying SMS")
                            if _click_sms_option(page, self.log, wid, msisdn,
                                                 timeout_ms=3000):
                                sms_clicked = True
                                continue2_clicked = False
                                mark_act("sms")
                                page = _settle_page(
                                    page, context, timeout,
                                    self.log, wid, msisdn)
                                if delays.get("after_click"):
                                    time.sleep(delays["after_click"] / 1000)
                                continue
                            # SMS also not clickable — fall through anyway

                        self.log(f"[OTP-W{wid}] {msisdn} → "
                                 f"Continue visible (post-SMS)")
                        ok = _click_button_robust(
                            page, "Continue", timeout_ms=6000,
                            log=self.log, worker_id=wid,
                            number=msisdn, label="continue#2")
                        if ok:
                            continue2_clicked = True
                            mark_act("continue")
                            page = _settle_page(
                                page, context, timeout,
                                self.log, wid, msisdn)
                            if delays.get("after_click"):
                                time.sleep(delays["after_click"] / 1000)
                            continue

                    # ---- unknown — short wait ----
                    try:
                        page.wait_for_timeout(500)
                    except Exception:
                        return

                # ============================================
                # FINAL VALIDATION
                # ============================================
                if not reached_otp and not (sms_clicked or continue2_clicked):
                    self.db.otp_update_status(
                        api_id, "error",
                        error="flow incomplete — SMS/Continue not reached")
                    self.log(f"[OTP-W{wid}] {msisdn} → "
                             f"✘ flow incomplete")
                    return

                self.log(f"[OTP-W{wid}] {msisdn} → submitted, polling OTP...")
                api_cfg = cfg.get("scarface_api", {})
                poll_iv = int(api_cfg.get("otp_poll_sec", 4))
                otp_to = int(api_cfg.get("otp_timeout_sec", 300))
                start = time.time()
                otp_code = None

                while time.time() - start < otp_to:
                    if stop_ev.is_set():
                        return
                    try:
                        page.wait_for_timeout(500)
                    except Exception:
                        break

                    try:
                        resp = self.api.batch_otps([api_id])
                        m = resp.get("data", {}) if isinstance(resp, dict) else {}
                        otps = m.get(api_id, [])
                        if otps:
                            otp_code = otps[0].get("code", "")
                            break
                    except Exception as e:
                        self.log(f"[OTP-W{wid}] poll err: {e}")

                    t0 = time.time()
                    while time.time() - t0 < poll_iv:
                        if stop_ev.is_set():
                            return
                        try:
                            page.wait_for_timeout(300)
                        except Exception:
                            break

                if otp_code:
                    self.db.otp_update_status(api_id, "otp_received",
                                              otp_code=otp_code)
                    self.log(f"[OTP-W{wid}] {msisdn} → ✔ OTP: {otp_code}")
                else:
                    self.db.otp_update_status(api_id, "error",
                                              error="otp timeout")
                    self.log(f"[OTP-W{wid}] {msisdn} → ✘ OTP timeout")

        except Exception as e:
            self.log(f"[OTP-W{wid}] {msisdn} → crashed: {str(e)[:100]}")
            self.db.otp_update_status(api_id, "error", error=str(e)[:200])
        finally:
            try:
                if context: context.close()
            except Exception:
                pass
            try:
                if browser: browser.close()
            except Exception:
                pass
            self.log(f"[OTP-W{wid}] {msisdn} → closed")