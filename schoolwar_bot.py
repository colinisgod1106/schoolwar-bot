#!/usr/bin/env python3
"""全台學校領土戰 — 本地測試自動遊玩腳本（Selenium）

流程：
  1. 自動開啟瀏覽器並前往 --url（預設 https://schoolwar.yunhaigames.com/）。
  2. 等待使用者手動通過 Cloudflare 驗證 / 頁面載入完成。
  3. 在選校頁選擇「台中一中」（地圖資料裡是「臺中一中」）。
  4. 若出現需要手動完成的 Turnstile 真人驗證（#humanBox），等待使用者手動完成。
  5. 開始自動遊玩：
       - 點擊「攻擊／補血」按鈕的間隔在 0.15～0.20 秒之間隨機。
       - 攻擊／補血目標預設鎖定 10 秒，避免盤面小幅變化造成頻繁換目標。
       - 自己判斷要補血或攻擊：自己的據點血量低於門檻 → 選最危險的點補血；
         否則選血最少的可攻擊據點（.node.can）開打。
       - 出現「動物點名」圖形驗證（#checkBox）→ 隨機點選項，失敗就再點，直到通過。

用法：
    python3 schoolwar_bot.py
    python3 schoolwar_bot.py --url http://localhost:8000/ --school 台中一中
    python3 schoolwar_bot.py --headless            # 無人介面（手動 Turnstile 驗證不適用）
    python3 schoolwar_bot.py --profile-dir ./bot-profile   # 保留瀏覽器設定檔（可沿用 cookie 與已選學校）
"""

from __future__ import annotations

import argparse
import os
import random
import shutil
import sys
import tempfile
import time
from typing import Any

import undetected_chromedriver as uc

try:
    from selenium import webdriver
    from selenium.common.exceptions import (
        ElementClickInterceptedException,
        ElementNotInteractableException,
        JavascriptException,
        NoSuchElementException,
        StaleElementReferenceException,
        TimeoutException,
        WebDriverException,
    )
    from selenium.webdriver.chrome.options import Options as ChromeOptions
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By
    from selenium.webdriver.firefox.firefox_profile import FirefoxProfile
    from selenium.webdriver.firefox.options import Options as FirefoxOptions
except ImportError:  # pragma: no cover
    sys.stderr.write("需要 selenium：pip install selenium\n")
    raise


# 已知學校名稱 → 地圖資料 (map.json) 的學校 id。找不到時仍會用文字比對。
from KNOWN_SCHOOL_IDS import *

# 一次取得頁面上所有需要判斷的狀態。
SNAP_JS = r"""
const __q = id => document.getElementById(id);
const __hide = el => !el || el.classList.contains('hide');
const __vis = el => {
  if (!el) return false;
  const cs = getComputedStyle(el);
  return cs.display !== 'none' && cs.visibility !== 'hidden' && el.getClientRects().length > 0;
};
const out = {app: false};
const jp = __q('joinPage'), map = __q('map'), act = __q('actBtn'), panel = __q('panel');
if (!jp || !map || !act || !panel) return out;
out.app = true;
out.joinVisible = !__hide(jp);
out.humanVisible = __vis(__q('humanBox'));
out.checkVisible = !__hide(__q('checkBox'));
out.checkQ = __q('checkQ') ? __q('checkQ').textContent.trim() : '';
out.checkOpts = out.checkVisible
  ? Array.from(document.querySelectorAll('#checkOpts button')).map(b => ({
      a: b.dataset.a || '',
      label: (b.textContent || '').trim().slice(0, 24),
    }))
  : [];
out.howVisible = !__hide(__q('howBox'));
out.dmVisible = !__hide(__q('dmBox'));
out.wbSplashVisible = !__hide(__q('wbSplash')) && __vis(__q('wbSpLater'));
out.wbBoxVisible = !__hide(__q('wbBox')) && __vis(__q('wbClose'));
out.wipeVisible = __q('wipe') ? __vis(__q('wipe')) : false;
out.connVisible = !__hide(__q('conn'));
out.connText = __q('conn') ? __q('conn').textContent.trim() : '';
out.meName = __q('meName') ? __q('meName').textContent.trim() : '';
out.actClass = (act.className || '').trim();
out.actText = (act.textContent || '').trim();
out.selName = __q('pName') ? __q('pName').textContent.trim() : '';
out.selOwner = __q('pOwner') ? __q('pOwner').textContent.trim() : '';
out.selHp = __q('pHpNum') ? __q('pHpNum').textContent.trim() : '';
out.hintText = __q('pHint') ? __q('pHint').textContent.trim() : '';

const vw = innerWidth, vh = innerHeight;
const topEl = __q('top');
const topB = topEl ? Math.max(0, topEl.getBoundingClientRect().bottom) : 0;
const panelT = Math.min(vh, panel.getBoundingClientRect().top);
let cx = Math.round(vw / 2), cy = Math.round((topB + panelT) / 2);
const safe = (x, y) => {
  const e = document.elementFromPoint(x, y);
  return !!(e && e.closest && e.closest('#mapWrap'));
};
if (!safe(cx, cy)) {
  outer:
  for (const fx of [0.5, 0.35, 0.65, 0.25, 0.75]) {
    for (const fy of [0.5, 0.35, 0.65]) {
      const x = Math.round(vw * fx), y = Math.round(topB + (panelT - topB) * fy);
      if (safe(x, y)) { cx = x; cy = y; break outer; }
    }
  }
}
out.cx = cx; out.cy = cy; out.vw = vw; out.vh = vh; out.topB = topB; out.panelT = panelT;

if (out.joinVisible) {
  out.joinSearch = __q('joinSearch') ? __q('joinSearch').value : '';
  out.joinBtnDisabled = __q('joinBtn') ? !!__q('joinBtn').disabled : true;
  out.joinBtnText = __q('joinBtn') ? __q('joinBtn').textContent.trim() : '';
  return out;
}

window.__swBotN = window.__swBotN || 0;
const nodes = Array.from(document.querySelectorAll('#map .node'));
const fracOf = el => {
  const d = el.querySelector('.dot');
  const fo = d ? parseFloat(d.style.fillOpacity) : NaN;
  return isFinite(fo) ? Math.max(0, Math.min(1, (fo - 0.45) / 0.55)) : null;
};
out.counts = {mine: 0, can: 0};
out.mine = [];      // [botId, 血量比例] 自己的點
out.can = [];       // [botId, 血量比例] 可攻擊的點
out.sel = null;
nodes.forEach(el => {
  if (!el.dataset.botId) el.dataset.botId = String(window.__swBotN++);
  const bid = el.dataset.botId;
  const cls = el.classList;
  const f = fracOf(el);
  if (cls.contains('mine')) { out.counts.mine++; out.mine.push([bid, f]); }
  else if (cls.contains('can')) { out.counts.can++; out.can.push([bid, f]); }
  if (cls.contains('sel')) {
    out.sel = {bid, mine: cls.contains('mine'), can: cls.contains('can'), frac: f};
  }
});
return out;
"""

# 取得某個節點（依 data-bot-id）在畫面上的位置與是否可直接點擊。
NODE_GEOM_JS = r"""
const bid = String(arguments[0]);
const el = document.querySelector('#map .node[data-bot-id="' + bid + '"]');
if (!el) return null;
const dot = el.querySelector('.dot');
if (!dot) return null;
const r = dot.getBoundingClientRect();
const x = r.left + r.width / 2, y = r.top + r.height / 2;
const vw = innerWidth, vh = innerHeight;
const topEl = document.getElementById('top');
const topB = topEl ? Math.max(0, topEl.getBoundingClientRect().bottom) : 0;
const panel = document.getElementById('panel');
const panelT = panel ? Math.min(vh, panel.getBoundingClientRect().top) : vh;
const hit = document.elementFromPoint(x, y);
const inMap = !!(hit && hit.closest && hit.closest('#mapWrap'));
const inRegion = x >= 6 && x <= vw - 6 && y >= topB + 6 && y <= panelT - 6;
let nearest = null, best = 1e9;
if (inMap) {
  for (const n of document.querySelectorAll('#map .node')) {
    const d = n.querySelector('.dot');
    if (!d) continue;
    const rr = d.getBoundingClientRect();
    const dist = Math.hypot(rr.left + rr.width / 2 - x, rr.top + rr.height / 2 - y);
    if (dist < best) { best = dist; nearest = n.dataset.botId; }
  }
}
return {
  x, y, vw, vh, topB, panelT, inMap, inRegion, nearest, nearestDist: best,
  sel: el.classList.contains('sel'), mine: el.classList.contains('mine'),
  can: el.classList.contains('can'),
};
"""

# 頁面是否已經真正載入遊戲（而不是 Cloudflare 的驗證頁或還在載入中的空殼）
APP_PROBE_JS = r"""
const jp = document.getElementById('joinPage'), map = document.getElementById('map');
const act = document.getElementById('actBtn'), panel = document.getElementById('panel');
if (!jp || !map || !act || !panel) return false;
if (!jp.classList.contains('hide')) return true;                      // 選校頁已出現
return document.querySelectorAll('#map .node').length > 0;           // 已有地圖資料
"""


def norm_school(name: str) -> str:
    """統一台/臺與空白，方便比對校名。"""
    return name.replace("臺", "台").replace(" ", "").strip()


def school_search_candidates(name: str) -> list[str]:
    name = name.strip()
    out: list[str] = []
    # 地圖資料的校名用「臺」居多，先試臺版寫法可少等一輪搜尋
    for cand in (name.replace("台", "臺"), name, name.replace("臺", "台")):
        if cand and cand not in out:
            out.append(cand)
    return out


class SchoolWarBot:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.url = args.url
        self.school = args.school
        self.school_norm = norm_school(args.school)
        self.school_id = KNOWN_SCHOOL_IDS.get(args.school) or KNOWN_SCHOOL_IDS.get(
            self.school_norm
        )
        self.min_delay = float(args.min_delay)
        self.max_delay = float(args.max_delay)
        self.heal_threshold = float(args.heal_threshold)
        self.captcha_retry_delay = float(args.captcha_retry_delay)
        self.target_lock_seconds = float(args.target_lock)

        self.driver: Any | None = None
        self.browser_name = ""
        self.temp_profile_dir: str | None = None
        self.map_wrap = None

        # 計數與節奏
        self.attack_clicks = 0
        self.heal_clicks = 0
        self.next_delay = random.uniform(self.min_delay, self.max_delay)
        self.last_act_click = 0.0
        self.last_click_gap: float | None = None
        self.gap_window: list[float] = []
        self.last_log_clicks = 0

        # 目標選擇狀態
        self.last_select: tuple[str, str, float] | None = (
            None  # (botId, kind, timestamp)
        )
        self.bad_targets: dict[str, float] = {}  # botId -> 到期時間
        self.target_lock: tuple[str, str, float] | None = (
            None  # (botId, kind, 到期時間；inf 表示直到目標失效)
        )
        self.school_joined = False
        self.school_warned = False
        self.select_logged = False
        self.select_warn_at = 0.0
        self.wait_log_at = 0.0

        # 圖形驗證狀態
        self.cap_active = False
        self.cap_sig: tuple | None = None
        self.cap_tried: set[str] = set()
        self.cap_last_click = 0.0
        self.cap_round_attempts = 0
        self.cap_total_attempts = 0

        self.human_waiting = False
        self.human_log_at = 0.0

    # ------------------------------------------------------------------ log
    @staticmethod
    def log(msg: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    def _log_wait(self, msg: str, every: float = 8.0) -> None:
        now = time.monotonic()
        if now - self.wait_log_at >= every:
            self.wait_log_at = now
            self.log(msg)

    # -------------------------------------------------------------- browser
    def _make_options(self, browser: str, enable_bidi: bool) -> tuple[Any, str | None]:
        args = self.args
        if browser == "firefox":
            opts = FirefoxOptions()
        else:
            opts = ChromeOptions()
        if args.headless:
            opts.add_argument("-headless" if browser == "firefox" else "--headless=new")
        if browser == "firefox":
            # Firefox 的設定；不把 Firefox 專用選項套到其他瀏覽器。
            opts.set_preference("dom.webdriver.enabled", False)
            opts.set_preference("useAutomationExtension", False)
            opts.set_preference("intl.accept_languages", "zh-TW,zh,en-US,en")
            opts.set_preference("media.volume_scale", "0.0")
        else:
            opts.add_argument("--lang=zh-TW")
            opts.add_argument("--mute-audio")
            opts.add_argument("--disable-blink-features=AutomationControlled")
        opts.page_load_strategy = "eager"
        if browser == "firefox" and enable_bidi:
            try:
                opts.enable_bidi = True
            except Exception:
                pass

        if args.profile_dir:
            profile_dir = os.path.abspath(os.path.expanduser(args.profile_dir))
            os.makedirs(profile_dir, exist_ok=True)
            if browser == "firefox":
                opts.profile = FirefoxProfile(profile_dir)
            else:
                opts.add_argument(f"--user-data-dir={profile_dir}")
            return opts, None
        # 每次都用乾淨的暫存設定檔：每次都會重新選校、重新走手動驗證流程
        self.temp_profile_dir = tempfile.mkdtemp(prefix="schoolwar-bot-profile-")
        if browser == "firefox":
            opts.profile = FirefoxProfile(self.temp_profile_dir)
        else:
            opts.add_argument(f"--user-data-dir={self.temp_profile_dir}")
        return opts, self.temp_profile_dir

    def build_driver(self) -> Any:
        args = self.args
        if args.profile_dir:
            self.log(
                f"使用既有瀏覽器設定檔：{os.path.abspath(os.path.expanduser(args.profile_dir))}"
            )

        requested = args.browser
        # Firefox 優先；若 Firefox 或 geckodriver 不可用，再回退到 Chrome。
        browsers = ["firefox", "chrome"] if requested == "auto" else [requested]
        driver = None
        errors = []
        for browser in browsers:
            for enable_bidi in [True, False] if browser == "firefox" else [False]:
                try:
                    opts, _ = self._make_options(browser, enable_bidi=enable_bidi)
                    driver = (
                        uc.Firefox(options=opts)
                        if browser == "firefox"
                        else uc.Chrome(options=opts)
                    )
                    self.browser_name = browser
                    break
                except Exception as e:
                    errors.append(f"{browser}: {type(e).__name__}")
                    if self.temp_profile_dir:
                        shutil.rmtree(self.temp_profile_dir, ignore_errors=True)
                        self.temp_profile_dir = None
            if driver is not None:
                break
        if driver is None:
            raise RuntimeError(
                "找不到可用的瀏覽器或 WebDriver（嘗試：" + ", ".join(errors) + "）"
            )

        if self.browser_name == "firefox" and enable_bidi:
            try:
                driver.script.pin(
                    "() => { try { Object.defineProperty(Navigator.prototype, 'webdriver', "
                    "{ get: () => undefined, configurable: true }); } catch (e) {} }"
                )
            except Exception as e:
                self.log(f"（無法隱藏 navigator.webdriver，略過：{type(e).__name__}）")

        try:
            w, h = args.window_size.lower().split("x")
            driver.set_window_size(int(w), int(h))
        except Exception:
            driver.set_window_size(1280, 900)
        try:
            driver.set_page_load_timeout(90)
            driver.set_script_timeout(10)
        except Exception:
            pass
        self.log(f"使用瀏覽器：{self.browser_name}")
        return driver

    def viewport(self) -> tuple[int, int]:
        return self.driver.execute_script("return [innerWidth, innerHeight];")

    def snap(self) -> dict[str, Any]:
        return self.driver.execute_script(SNAP_JS) or {"app": False}

    # ---------------------------------------------------------- page / login
    def open_and_wait_for_app(self) -> None:
        """開啟網址，等待 Cloudflare 驗證與頁面載入完成（由使用者手動通過）。"""
        self.log(f"開啟瀏覽器：{self.url}")
        try:
            self.driver.get(self.url)
        except TimeoutException:
            self.log("頁面載入超過 90 秒，繼續等待頁面就緒…")
        except WebDriverException as e:
            self.log(f"開啟頁面時發生問題：{str(e).splitlines()[0]}")

        self.log("等待 Cloudflare 驗證／頁面載入；若瀏覽器出現驗證畫面，請手動完成。")
        last_note = 0.0
        while True:
            try:
                if self.driver.execute_script(APP_PROBE_JS):
                    self.log("遊戲頁面已載入。")
                    return
                now = time.monotonic()
                if now - last_note >= 8:
                    last_note = now
                    try:
                        title = (self.driver.title or "").strip()[:50]
                        host = self.driver.current_url
                    except WebDriverException:
                        title, host = "（載入中）", "（載入中）"
                    self.log(
                        f"  目前頁面：{title!r} @ {host} — 等待 Cloudflare 驗證／載入…"
                    )
            except WebDriverException:
                pass
            time.sleep(0.5)

    def _school_matches_button(self, btn) -> bool:
        if self.school_id and btn.get_attribute("data-s") == self.school_id:
            return True
        txt = norm_school(btn.text or "")
        return bool(txt) and txt.startswith(self.school_norm)

    def _is_human_blocking(self) -> bool:
        """#humanBox 真人驗證是否正顯示並擋住畫面。"""
        try:
            return bool(
                self.driver.execute_script(
                    "const h=document.getElementById('humanBox');"
                    "return !!(h && getComputedStyle(h).display !== 'none' && h.getClientRects().length);"
                )
            )
        except WebDriverException:
            return False

    def _select_interrupted(self, where: str) -> bool:
        """選校過程中被擋住：若是真人驗證就安靜結束本次嘗試，交給主迴圈等待。"""
        if self._is_human_blocking():
            self.log(f"  {where}時出現真人驗證畫面，先暫停選校，等手動完成後再繼續。")
            self.select_logged = False
            return True
        return False

    def _find_school_button(self, term: str, timeout: float = 2.0):
        """在搜尋清單中找出目標學校的按鈕。回傳 (term, button) 或 (term, None)。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._is_human_blocking():
                return term, None
            try:
                btns = self.driver.find_elements(
                    By.CSS_SELECTOR, "#joinList button[data-s]"
                )
                for b in btns:
                    try:
                        if self._school_matches_button(b):
                            return term, b
                    except StaleElementReferenceException:
                        continue
            except WebDriverException:
                pass
            time.sleep(0.1)
        return term, None

    def select_school(self) -> bool:
        """在選校頁搜尋並選擇指定學校，按下『插旗參戰』。

        回傳 True 表示已送出加入；False 表示被真人驗證或其他視窗打斷，
        交由主迴圈重新判斷（不中斷整個程式）。
        """
        if not self.select_logged:
            self.log(f"選擇學校：{self.school}…")
            self.select_logged = True

        def type_search(term: str) -> str:
            """輸入搜尋字；回傳 'ok'、'human' 或 'blocked'。"""
            for _ in range(3):
                if self._select_interrupted("選校"):
                    return "human"
                try:
                    box = self.driver.find_element(By.ID, "joinSearch")
                    box.click()
                    box.clear()
                    box.send_keys(term)
                    return "ok"
                except ElementClickInterceptedException:
                    if self._select_interrupted("點擊搜尋框"):
                        return "human"
                    return "blocked"
                except (
                    ElementNotInteractableException,
                    StaleElementReferenceException,
                    NoSuchElementException,
                ):
                    if self._select_interrupted("操作搜尋框"):
                        return "human"
                    time.sleep(0.15)
            return "blocked"

        def find_for_any_candidate():
            for term in school_search_candidates(self.school):
                state = type_search(term)
                if state == "human":
                    return None, "human"
                if state != "ok":
                    return None, "blocked"
                _, btn = self._find_school_button(term)
                if btn is not None:
                    return (term, btn), "ok"
                if self._is_human_blocking():
                    return None, "human"
            return None, "notfound"

        target, state = find_for_any_candidate()
        if state == "human":
            return False
        if state == "blocked":
            return False
        if target is None:
            now = time.monotonic()
            if now - self.select_warn_at >= 5.0:
                self.select_warn_at = now
                names = []
                try:
                    names = [
                        b.text.strip()[:20]
                        for b in self.driver.find_elements(
                            By.CSS_SELECTOR, "#joinList button[data-s]"
                        )
                    ][:8]
                except WebDriverException:
                    pass
                self.log(
                    f"  ⚠️ 選校清單目前找不到「{self.school}」（清單前幾筆：{names}），稍後重試。"
                )
            return False

        term, target = target

        # 點選學校（清單的 DOM 可能因輸入而重建，失敗就重新找）
        chosen = None
        for _ in range(4):
            if self._select_interrupted("選校"):
                return False
            try:
                if chosen is None:
                    _, target = self._find_school_button(term, timeout=0.5)
                    if target is None:
                        state = type_search(term)
                        if state == "human":
                            self._select_interrupted("選校")
                            return False
                        continue
                # 先讀文字再點：點下去後前端會重建清單，舊元素會失效
                chosen = target.text.strip()[:30]
                target.click()
                break
            except ElementClickInterceptedException:
                if self._select_interrupted("點選學校"):
                    return False
                time.sleep(0.15)
            except StaleElementReferenceException:
                target = None
                time.sleep(0.1)
            except WebDriverException:
                if self._select_interrupted("點選學校"):
                    return False
                time.sleep(0.15)
        if chosen is None:
            return False
        self.log(f"  搜尋「{term}」找到並點選：{chosen!r}")
        time.sleep(0.15)

        # 等「插旗參戰」按鈕啟用後按下
        deadline = time.time() + 3
        clicked = False
        while time.time() < deadline:
            if self._select_interrupted("選校"):
                return False
            try:
                join_btn = self.driver.find_element(By.ID, "joinBtn")
                if join_btn.get_attribute("disabled"):
                    time.sleep(0.05)
                    continue
                label = join_btn.text.strip()
                join_btn.click()
                self.log(f"  按下「{label}」")
                clicked = True
                break
            except ElementClickInterceptedException:
                if self._select_interrupted("點擊『插旗參戰』"):
                    return False
                time.sleep(0.15)
            except StaleElementReferenceException:
                time.sleep(0.05)
            except (NoSuchElementException, ElementNotInteractableException):
                time.sleep(0.1)
        if not clicked:
            return False

        self.school_joined = True
        self.select_logged = False

        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                if not self.snap().get("joinVisible", True):
                    break
            except WebDriverException:
                pass
            time.sleep(0.1)
        self.log(f"已加入 {self.school}，等待遊戲資料（WebSocket init）…")
        return True

    # ------------------------------------------------------------- captcha
    def handle_captcha(self, s: dict[str, Any]) -> None:
        """圖形驗證（動物點名）：隨便選，失敗伺服器會再送一題，直到通過。"""
        opts = s.get("checkOpts") or []
        if not opts:
            return
        now = time.monotonic()
        q = s.get("checkQ", "")
        sig = (q, tuple(o["a"] for o in opts))
        if not self.cap_active:
            self.cap_active = True
            self.cap_total_attempts = 0
            self.cap_round_attempts = 0
            self.log(f"偵測到圖形驗證「{q}」，開始隨機點選直到通過。")
        if sig != self.cap_sig:
            self.cap_sig = sig
            self.cap_tried = set()

        # 點過之後留一點時間等伺服器回覆（可能換新題目或直接通過）
        if now - self.cap_last_click < self.captcha_retry_delay:
            return

        remaining = [i for i, o in enumerate(opts) if o["a"] not in self.cap_tried]
        if not remaining:
            self.cap_tried = set()
            remaining = list(range(len(opts)))
        idx = random.choice(remaining)
        self.cap_tried.add(opts[idx]["a"])
        self.cap_last_click = now
        self.cap_round_attempts += 1
        self.cap_total_attempts += 1
        try:
            btns = self.driver.find_elements(By.CSS_SELECTOR, "#checkOpts button")
            if idx < len(btns):
                btns[idx].click()
                self.log(
                    f"  圖形驗證：第 {self.cap_round_attempts} 次嘗試，"
                    f"隨機點選選項 {idx + 1}（{opts[idx]['label']}）"
                )
        except (
            StaleElementReferenceException,
            ElementClickInterceptedException,
            ElementNotInteractableException,
            NoSuchElementException,
        ) as e:
            self.log(f"  圖形驗證點擊失效，稍後重試：{type(e).__name__}")

    def captcha_passed(self) -> None:
        if self.cap_active:
            self.log(f"✅ 圖形驗證通過（這次共嘗試 {self.cap_total_attempts} 次）。")
        self.cap_active = False
        self.cap_sig = None
        self.cap_tried = set()
        self.cap_round_attempts = 0
        self.cap_total_attempts = 0

    # --------------------------------------------------------- human check
    def wait_human(self) -> None:
        """#humanBox 的 Turnstile 真人驗證：不自動點，等使用者手動完成。"""
        now = time.monotonic()
        if not self.human_waiting:
            self.human_waiting = True
            self.human_log_at = now
            self.log(
                "🧑 需要真人驗證（Turnstile）：請在瀏覽器手動完成，完成後會自動繼續。"
            )
        elif now - self.human_log_at >= 8:
            self.human_log_at = now
            self.log("  仍在等待手動完成 Turnstile 驗證…")
        time.sleep(0.4)

    # ---------------------------------------------------- DOM click helpers
    def _click_id(self, elem_id: str) -> bool:
        try:
            el = self.driver.find_element(By.ID, elem_id)
            el.click()
            return True
        except (
            NoSuchElementException,
            ElementClickInterceptedException,
            ElementNotInteractableException,
            StaleElementReferenceException,
        ) as e:
            self.log(f"  點擊 #{elem_id} 失敗：{type(e).__name__}")
            return False

    def _dismiss_overlays(self, s: dict[str, Any]) -> bool:
        """處理會擋住畫面的提示框。回傳 True 表示有動作、應重新快照。"""
        if s.get("howVisible"):
            self.log("關閉『怎麼玩』說明視窗。")
            return self._click_id("hwOk")
        if s.get("dmVisible"):
            self.log("關閉私訊視窗。")
            return self._click_id("dmOk")
        if s.get("wbSplashVisible"):
            self.log("世界王提示：先回地圖。")
            return self._click_id("wbSpLater")
        if s.get("wbBoxVisible"):
            self.log("關閉世界王面板，先回地圖。")
            return self._click_id("wbClose")
        if s.get("wipeVisible"):
            try:
                self.driver.find_element(By.CSS_SELECTOR, "#wipe .wx").click()
                self.log("關閉滅校通知。")
                return True
            except (
                NoSuchElementException,
                ElementClickInterceptedException,
                ElementNotInteractableException,
                StaleElementReferenceException,
            ):
                return False
        return False

    # -------------------------------------------------- mouse click and pan
    def _map_point_ready(self, x: float, y: float) -> bool:
        """座標點目前是否真的落在 #mapWrap 上（沒有被真人驗證等遮罩蓋住）。"""
        try:
            return bool(
                self.driver.execute_script(
                    "const h=document.getElementById('humanBox');"
                    "if (h && getComputedStyle(h).display !== 'none' && h.getClientRects().length) return false;"
                    "const e=document.elementFromPoint(arguments[0], arguments[1]);"
                    "return !!(e && e.closest && e.closest('#mapWrap'));",
                    int(round(x)),
                    int(round(y)),
                )
            )
        except WebDriverException:
            return False

    def _map_wrap_el(self):
        """每次重新取得 #mapWrap（頁面重新載入後舊元素會失效）。"""
        try:
            self.map_wrap = self.driver.find_element(By.ID, "mapWrap")
        except (NoSuchElementException, StaleElementReferenceException):
            pass
        return self.map_wrap

    def click_at(self, x: float, y: float) -> bool:
        """用真實滑鼠事件點擊畫面座標（座標為 mapWrap 內）。"""
        if not self._map_point_ready(x, y):
            return False
        try:
            vw, vh = self.viewport()
            ac = ActionChains(self.driver)
            ac.move_to_element(self._map_wrap_el())
            ac.move_by_offset(int(round(x - vw / 2)), int(round(y - vh / 2)))
            ac.click()
            ac.perform()
            return True
        except (
            StaleElementReferenceException,
            NoSuchElementException,
            WebDriverException,
        ):
            return False

    def drag_map(self, x0: float, y0: float, dx: float, dy: float) -> bool:
        """從 (x0, y0) 按住拖曳 (dx, dy)；前端會把整個地圖平移同樣的位移。"""
        if not self._map_point_ready(x0, y0):
            return False
        try:
            vw, vh = self.viewport()
            n = max(6, int(max(abs(dx), abs(dy)) / 30))
            ac = ActionChains(self.driver)
            ac.move_to_element(self._map_wrap_el())
            ac.move_by_offset(int(round(x0 - vw / 2)), int(round(y0 - vh / 2)))
            ac.click_and_hold()
            prev_x = prev_y = 0.0
            for k in range(1, n + 1):
                cur_x, cur_y = dx * k / n, dy * k / n
                sx, sy = int(round(cur_x - prev_x)), int(round(cur_y - prev_y))
                if sx or sy:
                    ac.move_by_offset(sx, sy)
                prev_x, prev_y = cur_x, cur_y
            ac.release()
            ac.perform()
            return True
        except (
            StaleElementReferenceException,
            NoSuchElementException,
            WebDriverException,
        ):
            return False

    def node_geom(self, bid: str) -> dict[str, Any] | None:
        return self.driver.execute_script(NODE_GEOM_JS, bid)

    def select_node(self, bid: str, kind: str) -> bool:
        """把指定節點平移進畫面、點選它，讓下方按鈕切換成攻擊／補血。"""
        try:
            s = self.snap()
            if not s.get("app"):
                return False
        except WebDriverException:
            return False
        zoom_tries = 0
        for _ in range(10):
            try:
                g = self.node_geom(bid)
            except WebDriverException:
                time.sleep(0.15)
                continue
            if not g:
                return False
            clickable = g["inMap"] and g["inRegion"] and g["nearest"] == bid
            if clickable:
                if not self.click_at(g["x"], g["y"]):
                    return False
                self.last_select = (bid, kind, time.monotonic())
                return True

            # 重疊太兇、點下去會選到別的點 → 先放大
            if g["inMap"] and g["nearest"] != bid and zoom_tries < 2:
                zoom_tries += 1
                self._click_id("zin")
                time.sleep(0.15)
                continue

            # 把目標拖到畫面中央可用區域
            cx, cy = s["cx"], s["cy"]
            dx, dy = cx - g["x"], cy - g["y"]
            max_dx = max(0.0, min(cx, g["vw"] - cx) - 16)
            max_dy = max(0.0, min(cy, g["vh"] - cy) - 16)
            step_x = max(-max_dx, min(max_dx, dx))
            step_y = max(-max_dy, min(max_dy, dy))
            if abs(step_x) < 9 and abs(step_y) < 9:
                # 位移太小卻仍不能點：放大一點再試
                zoom_tries += 1
                self._click_id("zin")
                time.sleep(0.15)
                continue
            if not self.drag_map(cx, cy, step_x, step_y):
                return False
            time.sleep(0.08)
        return False

    # ------------------------------------------------------------- strategy
    def _pick_attack(self, can: list[list[Any]], now: float) -> str | None:
        best_bid, best_frac = None, 9.0
        for bid, frac in can:
            if self.bad_targets.get(bid, 0) > now:
                continue
            f = 0.5 if frac is None else frac
            if f < best_frac:
                best_frac, best_bid = f, bid
        return best_bid

    def _pick_heal(
        self, mine: list[list[Any]], threshold: float, now: float
    ) -> tuple[str, float] | None:
        cands = []
        for bid, frac in mine:
            if self.bad_targets.get(bid, 0) > now:
                continue
            if frac is not None and frac < threshold:
                cands.append((frac, bid))
        if not cands:
            return None
        cands.sort()
        return cands[0][1], cands[0][0]

    def _locked_target(
        self, candidates: list[list[Any]], kind: str, now: float
    ) -> str | None:
        """若鎖定目標仍可操作，優先持續使用它。

        ``--target-lock 0`` 不設時間上限；只有目標離開候選清單、被列入
        黑名單，或動作種類改變時才會解除鎖定。正數仍可指定定時鎖定。
        """
        if not self.target_lock:
            return None
        bid, locked_kind, expires = self.target_lock
        expired = expires != float("inf") and expires <= now
        if locked_kind != kind or expired:
            if expired:
                self.target_lock = None
            return None
        if any(
            candidate[0] == bid and self.bad_targets.get(bid, 0) <= now
            for candidate in candidates
        ):
            return bid
        return None

    def decide(self, s: dict[str, Any]) -> tuple[Any, ...] | None:
        """依目前盤面決定下一步：
        ('act', 'attack'|'heal') 或 ('select', bid, 'attack'|'heal') 或 None。
        """
        now_m = time.monotonic()
        act_cls = s.get("actClass", "")
        act_txt = s.get("actText", "")
        sel = s.get("sel")
        mine = s.get("mine") or []
        can = s.get("can") or []

        # 全台停火 / 休戰：按鈕不會有動作
        if any(k in act_txt for k in ("全台停火", "週日休戰", "先選我的學校")):
            return None

        # 剛剛選的點若其實不能作用（保護罩、大學場、退盟冷卻、空投箱…）→ 暫時列入黑名單
        if sel and self.last_select and self.last_select[0] == sel["bid"]:
            ts = self.last_select[2]
            if (
                now_m - ts < 4.0
                and act_cls not in ("", "heal")
                and "滿血" not in act_txt
            ):
                if sel.get("can") or (
                    sel.get("mine") and (sel.get("frac") or 0) < self.heal_threshold
                ):
                    self.bad_targets[sel["bid"]] = now_m + 20.0
                    self.log(f"  這個點目前不能作用（{act_txt}），先換別的點。")

        # 1) 有自己據點低於門檻 → 補血（選血最少的）
        heal = self._pick_heal(mine, self.heal_threshold, now_m)
        if heal:
            bid, frac = heal
            bid = (
                self._locked_target(
                    [
                        [candidate_bid, candidate_frac]
                        for candidate_bid, candidate_frac in mine
                        if candidate_frac is not None
                        and candidate_frac < self.heal_threshold
                    ],
                    "heal",
                    now_m,
                )
                or bid
            )
            if (
                act_cls == "heal"
                and sel
                and sel.get("mine")
                and sel.get("frac") is not None
                and sel["frac"] < self.heal_threshold
            ):
                if sel["bid"] == bid:
                    return ("act", "heal")
            return ("select", bid, "heal")

        # 2) 沒有需要急救的點 → 攻擊血最少的可攻擊據點
        if act_cls == "":
            return ("act", "attack")
        if act_cls == "heal":
            # 目前選到自己的點或盟友的點：有攻擊目標就換過去，沒有就繼續補到滿
            target = self._locked_target(can, "attack", now_m) or self._pick_attack(
                can, now_m
            )
            if target is not None:
                return ("select", target, "attack")
            return ("act", "heal")
        if can:
            target = self._locked_target(can, "attack", now_m) or self._pick_attack(
                can, now_m
            )
            if target is not None:
                if (
                    sel
                    and sel.get("bid") == target
                    and sel.get("can")
                    and self.target_lock
                    and self.target_lock[0] == target
                ):
                    return ("act", "attack")
                return ("select", target, "attack")
        # 3) 沒事可打：若目前選著可補血的點就繼續補
        if act_cls == "heal":
            return ("act", "heal")
        return None

    # ---------------------------------------------------------- main loop
    def _retry_snap(self, tries: int = 5) -> dict[str, Any] | None:
        for _ in range(tries):
            try:
                return self.snap()
            except (WebDriverException, JavascriptException):
                time.sleep(0.3)
        return None

    def run(self) -> None:
        self.driver = self.build_driver()
        self.open_and_wait_for_app()
        self.map_wrap = self.driver.find_element(By.ID, "mapWrap")

        try:
            while True:
                s = self._retry_snap()
                if s is None:
                    self._log_wait(
                        "頁面暫時無法讀取（可能正在重新載入或 Cloudflare 重新驗證）…"
                    )
                    continue
                if not s.get("app"):
                    self._log_wait("等待 Cloudflare 驗證／遊戲頁面載入…")
                    time.sleep(0.4)
                    continue

                # 1) 手動 Turnstile 真人驗證
                if s.get("humanVisible"):
                    self.wait_human()
                    continue
                if self.human_waiting:
                    self.human_waiting = False
                    self.select_logged = False
                    self.log("真人驗證已完成，繼續。")

                # 2) 擋畫面的提示框
                if self._dismiss_overlays(s):
                    time.sleep(0.12)
                    continue

                # 3) 圖形驗證（動物點名）
                if s.get("checkVisible"):
                    self.handle_captcha(s)
                    time.sleep(0.06)
                    continue
                self.captcha_passed()

                # 4) 選校（被真人驗證或其他視窗打斷時回主迴圈重試，不中斷程式）
                if s.get("joinVisible"):
                    if not self.select_school():
                        time.sleep(0.1)
                    continue

                # 若使用既有 profile，可能早就選過別的學校
                if not self.school_joined and not self.school_warned:
                    me = s.get("meName", "")
                    if me and me != "選學校" and norm_school(me) != self.school_norm:
                        self.school_warned = True
                        self.log(
                            f"⚠️ 目前瀏覽器記住的學校是「{me}」，不是「{self.school}」。"
                            f"（使用乾淨 profile 或按『換學校』可重新選擇）"
                        )

                # 5) 等 WebSocket init 完成
                if not s.get("mine") and not s.get("can") and not s.get("sel"):
                    conn = s.get("connText", "")
                    if conn:
                        self._log_wait(f"等待遊戲資料／連線中…（{conn}）")
                    else:
                        hint = s.get("hintText") or "尚無據點資料"
                        self._log_wait(f"等待遊戲狀態…（{hint}）")
                    time.sleep(0.25)
                    continue

                # 6) 決定下一步
                decision = self.decide(s)
                if decision is None:
                    self._log_wait(
                        f"目前沒有可執行的動作（按鈕：{s.get('actClass') or '攻擊'}／{s.get('actText')}）"
                    )
                    time.sleep(0.25)
                    continue

                if decision[0] == "select":
                    _, bid, kind = decision
                    label = "補血" if kind == "heal" else "攻擊"
                    if self.select_node(bid, kind):
                        self.target_lock = (
                            bid,
                            kind,
                            (
                                float("inf")
                                if self.target_lock_seconds == 0
                                else time.monotonic() + self.target_lock_seconds
                            ),
                        )
                        # 等前端處理完點選，下一輪再讀新狀態
                        time.sleep(0.05)
                        s2 = self._retry_snap(tries=2) or s
                        if s2.get("sel") and s2["sel"]["bid"] == bid:
                            self.log(
                                f"選擇據點：{s2.get('selName') or '?'}（{s2.get('selOwner') or '?'}，"
                                f"{s2.get('selHp') or '?'}）→ {label}"
                            )
                        # 重新評估這個點到底能不能作用
                        continue
                    self.log("  ⚠️ 無法把目標移到可點擊的位置，稍後重試。")
                    time.sleep(0.5)
                    continue

                # decision == ('act', kind)
                kind = decision[1]

                # 先確認狀態沒變（沒跳出驗證、按鈕還是同一種）並找到按鈕，
                # 再睡到預定時間後立刻點下去，讓實際間隔精準落在指定區間。
                s2 = self._retry_snap(tries=2)
                if s2 is None or not s2.get("app"):
                    continue
                if (
                    s2.get("humanVisible")
                    or s2.get("checkVisible")
                    or s2.get("joinVisible")
                    or s2.get("howVisible")
                    or s2.get("dmVisible")
                    or s2.get("wbSplashVisible")
                    or s2.get("wbBoxVisible")
                    or s2.get("wipeVisible")
                ):
                    continue
                ready_cls = "heal" if kind == "heal" else ""
                if s2.get("actClass") != ready_cls:
                    continue
                try:
                    act_btn = self.driver.find_element(By.ID, "actBtn")
                except NoSuchElementException:
                    continue

                target_t = self.last_act_click + self.next_delay
                wait = target_t - time.monotonic()
                if wait > 0:
                    time.sleep(wait)

                try:
                    clicked_at = time.monotonic()
                    act_btn.click()
                    self.log("  點擊按鈕成功")
                except (
                    ElementClickInterceptedException,
                    ElementNotInteractableException,
                    StaleElementReferenceException,
                    NoSuchElementException,
                ) as e:
                    self.log(f"  點擊按鈕失敗：{type(e).__name__}")
                    time.sleep(0.1)
                    continue

                if self.last_act_click > 0:
                    gap = clicked_at - self.last_act_click
                    self.last_click_gap = gap
                    self.gap_window.append(gap)
                    if len(self.gap_window) > 200:
                        self.gap_window = self.gap_window[-100:]
                self.last_act_click = clicked_at
                self.next_delay = random.uniform(self.min_delay, self.max_delay)
                if kind == "heal":
                    self.heal_clicks += 1
                else:
                    self.attack_clicks += 1
                total = self.attack_clicks + self.heal_clicks
                if total - self.last_log_clicks >= 20:
                    self.last_log_clicks = total
                    recent = self.gap_window[-20:]
                    if recent:
                        gap_txt = (
                            f"最近 {len(recent)} 次間隔 {min(recent):.3f}~{max(recent):.3f}s"
                            f"（平均 {sum(recent) / len(recent):.3f}s）"
                        )
                    else:
                        gap_txt = "尚無連續點擊間隔"
                    self.log(
                        f"已點擊 {total} 下（攻擊 {self.attack_clicks}、補血 {self.heal_clicks}），"
                        f"{gap_txt}，按鈕：{s2.get('actText')}"
                    )
        except KeyboardInterrupt:
            self.log("收到中止訊號，關閉瀏覽器。")
        finally:
            self.cleanup()

    def cleanup(self) -> None:
        try:
            if self.driver:
                self.driver.quit()
        except Exception:
            pass
        if self.temp_profile_dir:
            shutil.rmtree(self.temp_profile_dir, ignore_errors=True)
            self.temp_profile_dir = None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="全台學校領土戰 本地測試自動遊玩腳本（Selenium）",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument(
        "--url", default="https://schoolwar.yunhaigames.com/", help="遊戲網站網址"
    )
    p.add_argument("--school", default=school_name, help="要選的學校（預設高雄中學）")
    p.add_argument(
        "--min-delay", type=float, default=0.15, help="每次點擊後的最短間隔（秒）"
    )
    p.add_argument(
        "--max-delay", type=float, default=0.20, help="每次點擊後的最長間隔（秒）"
    )
    p.add_argument(
        "--heal-threshold",
        type=float,
        default=0.75,
        help="自己的據點血量比例低於此值時優先補血（0~1）",
    )
    p.add_argument(
        "--captcha-retry-delay",
        type=float,
        default=0.5,
        help="圖形驗證點選一次後，等多久再試下一次（秒）",
    )
    p.add_argument(
        "--target-lock",
        type=float,
        default=0.0,
        help="攻擊／補血目標鎖定秒數；0 表示持續到目標不可操作才換目標",
    )
    p.add_argument(
        "--profile-dir",
        default=None,
        help="指定瀏覽器設定檔資料夾（保留 cookie/localStorage；預設每次用乾淨暫存檔）",
    )
    p.add_argument(
        "--browser",
        choices=("auto", "chrome", "chromium", "firefox"),
        default="auto",
        help="瀏覽器；auto 會優先嘗試 Firefox，失敗再回退 Chrome/Chromium",
    )
    p.add_argument(
        "--headless",
        action="store_true",
        help="不顯示瀏覽器視窗（無法手動過 Cloudflare，僅供測試）",
    )
    p.add_argument(
        "--window-size", default="1280x900", help="瀏覽器視窗大小，例如 1280x900"
    )
    args = p.parse_args(argv)
    if args.max_delay < args.min_delay:
        p.error("--max-delay 不可小於 --min-delay")
    if not (0 < args.heal_threshold <= 1):
        p.error("--heal-threshold 必須在 (0, 1] 之間")
    if args.target_lock < 0:
        p.error("--target-lock 不可小於 0")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    bot = SchoolWarBot(args)
    try:
        bot.run()
    except RuntimeError as e:
        bot.log(f"錯誤：{e}")
        bot.cleanup()
        return 1
    except WebDriverException as e:
        bot.log(f"瀏覽器錯誤：{str(e).splitlines()[0]}")
        bot.cleanup()
        return 1
    return 0


if __name__ == "__main__":
    school_name=input("請輸入學校名稱(跟網站列表一致):")
    sys.exit(main())
