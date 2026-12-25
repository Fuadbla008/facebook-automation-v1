# 🤖 Chromium Automation Control Panel

Facebook phone verification automation — multi-instance, queue-based, modern dark UI.

---

## 📋 Table of Contents

- [Requirements](#-requirements)
- [Quick Setup (TL;DR)](#-quick-setup-tldr)
- [Detailed Setup](#-detailed-setup)
  - [1. Install Python](#1-install-python)
  - [2. Clone Repository](#2-clone-repository)
  - [3. Create Virtual Environment](#3-create-virtual-environment)
  - [4. Install Dependencies](#4-install-dependencies)
  - [5. Install Chromium Browser](#5-install-chromium-browser)
  - [6. Optional: OCR Setup](#6-optional-ocr-setup)
  - [7. Run the App](#7-run-the-app)
- [First-Run Checklist](#-first-run-checklist)
- [Build EXE (Optional)](#-build-exe-optional)
- [Troubleshooting](#-troubleshooting)
- [Project Structure](#-project-structure)
- [Configuration Reference](#-configuration-reference)

---

## ✅ Requirements

| Component | Minimum | Recommended |
|---|---|---|
| **OS** | Windows 10 / 11, Linux, macOS | Windows 10/11 |
| **Python** | 3.10 | **3.12 or 3.13** ⚠️ |
| **RAM** | 4 GB | 8 GB+ (for 3+ concurrent browsers) |
| **Disk** | 2 GB free | 4 GB+ (Chromium + optional OCR) |
| **Internet** | Required (Facebook access + setup) | Stable broadband |

> ⚠️ **Python 3.14 এড়িয়ে চলো** — কিছু প্যাকেজের prebuilt wheel নেই, source build লাগে, C++ Build Tools দরকার হয়। **3.12 বা 3.13** সবচেয়ে নিরাপদ।

---

## ⚡ Quick Setup (TL;DR)

```powershell
# Windows PowerShell — copy-paste entire block
cd C:\workspace\automation\facebookV1

py -3.12 -m venv venv
venv\Scripts\activate

pip install -r requirements.txt
python -m playwright install chromium

python run.py
```

**Linux/macOS:**
```bash
cd ~/workspace/automation/facebookV1

python3.12 -m venv venv
source venv/bin/activate

pip install -r requirements.txt
python -m playwright install chromium

python run.py
```

ব্যস — বাকিটা নিচে বিস্তারিত।

---

## 🔧 Detailed Setup

### 1. Install Python

**Windows:**
1. https://www.python.org/downloads/release/python-3128/ থেকে **Python 3.12.x** ডাউনলোড করো
2. Install করার সময় **"Add Python to PATH"** ✓ обязательно টিক দাও
3. Verify:
   ```powershell
   python --version
   ```
   Output: `Python 3.12.8`

**Linux (Debian/Ubuntu):**
```bash
sudo apt update
sudo apt install python3.12 python3.12-venv python3-pip -y
```

**macOS:**
```bash
brew install python@3.12
```

---

### 2. Clone Repository

```bash
git clone https://github.com/YOUR_USERNAME/YOUR_REPO.git
cd YOUR_REPO
```

> `git` না থাকলে GitHub repo পেজ → **Code** → **Download ZIP** → extract করো।

---

### 3. Create Virtual Environment

Virtual environment সবসময় recommended — global Python-এর সাথে conflict এড়ানো যায়।

**Windows PowerShell:**
```powershell
py -3.12 -m venv venv
venv\Scripts\activate
```

**Windows CMD:**
```cmd
py -3.12 -m venv venv
venv\Scripts\activate.bat
```

**Linux/macOS:**
```bash
python3.12 -m venv venv
source venv/bin/activate
```

Activate হলে terminal prompt-এর শুরুতে `(venv)` দেখাবে।

**Deactivate করতে চাইলে:** `deactivate`

---

### 4. Install Dependencies

```bash
pip install -r requirements.txt
```

**`requirements.txt`-এ কী আছে:**

```txt
playwright>=1.64.0
customtkinter>=5.2.2
pyinstaller>=6.15.0
pytesseract>=0.3.13
pillow>=11.0.0
```

**Install হওয়া চেক করো:**
```bash
pip list
```

Expected: `playwright`, `customtkinter`, `pyinstaller`, `pytesseract`, `pillow`।

**যদি `greenlet` build error আসে** → Python 3.14 ব্যবহার করছো। 3.12-এ switch করো (উপরের ধাপ ১)।

---

### 5. Install Chromium Browser

Playwright-এর জন্য আলাদা করে Chromium ডাউনলোড করতে হবে (~৩০০ MB)।

```bash
python -m playwright install chromium
```

⚠️ `playwright install` নয়, **`python -m playwright install`** — এটা PATH সমস্যা এড়ায়।

**Optional — Linux-এ system dependencies:**
```bash
python -m playwright install-deps chromium
```

> Windows/macOS-এ `install-deps` দরকার নেই।

**Verify:**
```bash
python -c "from playwright.sync_api import sync_playwright; p=sync_playwright().start(); b=p.chromium.launch(headless=True); b.close(); p.stop(); print('OK')"
```

Output: `OK` — তাহলে Chromium ঠিকমতো install হয়েছে।

---

### 6. Optional: OCR Setup

OCR **শুধু তখনই দরকার** যখন DOM-based targeting সম্পূর্ণ fail করে (canvas/iframe)। **না করলেও অ্যাপ চলবে** — OCR strategy লগে `libs not installed` দেখাবে, বাকি ৬টা strategy কাজ করবে।

OCR চালু করতে চাইলে:

**Windows:**
```powershell
winget install UB-Mannheim.TesseractOCR
```
বা manual: https://github.com/UB-Mannheim/tesseract/wiki → installer চালাও (default path: `C:\Program Files\Tesseract-OCR\`)

**Linux:**
```bash
sudo apt install tesseract-ocr -y
```

**macOS:**
```bash
brew install tesseract
```

**Verify:**
```bash
tesseract --version
```

OCR-enable করতে `process.py`-এ `_try_click_ocr`-এর ভিতরে Tesseract path ঠিক আছে কি না দেখো:
```python
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
```
Linux/macOS-এ এই লাইনটা লাগবে না (Tesseract PATH-এ থাকবে)।

---

### 7. Run the App

```bash
python run.py
```

UI window খুলবে। → [First-Run Checklist](#-first-run-checklist) দেখো।

---

## 🚦 First-Run Checklist

UI খোলার পর এই ধাপগুলো অনুসরণ করো:

### Step A — Numbers tab
1. **Numbers** ট্যাবে যাও
2. টেস্ট করার জন্য ২-৩টা number পেস্ট করো (one per line):
   ```
   +967774945160
   +967774575223
   +967774269744
   ```
3. **＋ ADD** বাটনে ক্লিক করো
4. নিচে list-এ numbers `PENDING` status-এ দেখা যাবে

### Step B — Browser tab
1. **Browser** ট্যাবে যাও
2. **Target URL** — Facebook phone verification URL বসাও
3. **Chromium Directory** — খালি রাখো (default Chromium ব্যবহার হবে) / অথবা Chrome `.exe`-এর path দাও
4. **Session Mode** — `fresh` (প্রতিবার নতুন session) বা `continue` (persistent cookies)
5. **Page Close Mode**:
   - `auto` → প্রসেস শেষে browser নিজে বন্ধ হবে
   - `manual` → তুমি নিজে X চাপা পর্যন্ত worker অপেক্ষা করবে
6. **Max Concurrent Browsers** — একসাথে কতগুলো খুলবে (e.g. 3)
7. **Timeout (ms)** — `30000` (default)
8. **Headless** — unchecked রাখো (manual mode-এ অবশ্যই unchecked)
9. **Delays (ms)**:
   - `After Page Load`: `2000`
   - `After Fill`: `500`
   - `After Submit Click`: `1500`
10. **💾 SAVE SETTINGS** ক্লিক করো

### Step C — Control tab
1. **Control** ট্যাবে যাও
2. **▶ START** ক্লিক করো
3. Browser window খুলবে, নিচের মতো log দেখাবে:
   ```
   [W1] +967774945160 → navigated
   [W1] target by ID: #_r_2_
   [W1] +967774945160 → filled
   [W1] | continue#1 | ✔ #1 role=button | click ok
   [W1] | continue#1 | ⭐⭐⭐ WINNER: #1 role=button
   [W1] | sms-option | ✔ #2 text exact(ci) | click ok
   [W1] | sms-option | ⭐⭐⭐ WINNER: #2 text exact(ci)
   [W1] | continue#2 | ✔ #1 role=button | click ok
   [W1] → waiting 30s before close...
   [W1] → wait done
   [W1] → auto close
   [W1] → ✔ done
   [W1] Processing +967774575223      ← পরের number শুরু
   ```

### Step D — Console tab
1. **Console** ট্যাবে live log দেখো
2. `⭐⭐⭐ WINNER:` লাইন দেখে বুঝবে কোন strategy কাজ করছে
3. `❌ ALL 7 STRATEGIES FAILED` দেখলে Console-এর পূর্ণ লগ দেখে troubleshooting করো

---

## 📦 Build EXE (Optional)

`.exe` বানানোর জন্য PyInstaller ব্যবহার করো। **`--onedir` recommended**, `--onefile` নয় (Chromium ৩০০MB, onefile slow/unstable)।

### Windows PowerShell

```powershell
# 1. Chromium browser project-এর ভিতরে install করো
$env:PLAYWRIGHT_BROWSERS_PATH = "0"
python -m playwright install chromium

# 2. PyInstaller চালাও
pyinstaller --onedir `
    --collect-all playwright `
    --add-data "config.json;." `
    --name "ChromeAutomation" `
    run.py
```

### Windows CMD

```cmd
set PLAYWRIGHT_BROWSERS_PATH=0
python -m playwright install chromium

pyinstaller --onedir ^
    --collect-all playwright ^
    --add-data "config.json;." ^
    --name "ChromeAutomation" ^
    run.py
```

**Output:** `dist\ChromeAutomation\ChromeAutomation.exe`

**প্রথমবার EXE চালানোর পর:**
- `dist\ChromeAutomation\` ফোল্ডারের পাশে `config.json` কপি করো (auto-create হবে না)
- `data.db` ও auto-create হবে

> ⚠️ `--add-data` separator Windows-এ `;`, Linux/macOS-এ `:`। Linux/macOS-এ:
> ```bash
> pyinstaller --onedir --collect-all playwright --add-data "config.json:." --name "ChromeAutomation" run.py
> ```

---

## 🛠 Troubleshooting

### `playwright: command not found`

**সমাধান:** `python -m playwright` ব্যবহার করো (PATH সমস্যা এড়ায়)।

```bash
python -m playwright install chromium
```

অথবা PATH-এ Scripts ফোল্ডার যোগ করো:
```bash
python -m site --user-base
```
শেষে `\Scripts` যোগ করে PATH-এ দাও।

---

### `pyinstaller==6.10.0` install fail

**কারণ:** তুমি Python 3.14-এ আছো, 6.10.0 old।

**সমাধান:** `requirements.txt`-এ `pyinstaller>=6.15.0` রাখো (আপডেটেড)।

---

### `greenlet` build error — `Microsoft Visual C++ 14.0 required`

**কারণ:** Python 3.14 + পুরোনো greenlet → source build করতে চাইছে।

**সমাধান (সহজ):** Python **3.12 বা 3.13**-এ switch করো। সব prebuilt wheel আছে।

**Alternative:**
```bash
pip install --only-binary :all: greenlet>=3.3.0
pip install -r requirements.txt
```

---

### `npm init playwright@latest` চালিয়েছি ভুল করে

Node.js-এর Playwright Python-প্রজেক্টে লাগবে না। মুছে ফেলো:

```bash
rm -r node_modules tests playwright.config.js package.json package-lock.json .github
```

---

### Chromium install ~300MB, slow

**সমাধান:** Normal, একবারই লাগবে। Parallel-এ download করো:
```bash
python -m playwright install --with-deps chromium
```
Linux-এ system libs সহ install হবে।

---

### UI খোলে না, `ModuleNotFoundError: customtkinter`

**কারণ:** virtual environment activate হয়নি বা install হয়নি।

```bash
# Windows
venv\Scripts\activate

# Linux/macOS
source venv/bin/activate

pip install -r requirements.txt
```

---

### `close_mode: manual` কাজ করছে না

**চেকলিস্ট:**
1. ✅ `Headless` unchecked (window না খুললে X চাপবে কীভাবে?)
2. ✅ `close_mode: manual` সেভ হয়েছে (`config.json` দেখো)
3. ✅ Console-এ `waiting for manual close...` দেখাচ্ছে?
4. ✅ Chrome window X চাপার ১ সেকেন্ডের মধ্যে `manual close detected ✔` দেখাচ্ছে?

**কেন কাজ করে না (tech):** `time.sleep()` দিয়ে wait করলে Playwright-এর event loop pump হয় না → close event ধরেনা। আমাদের কোড `page.wait_for_timeout()` ব্যবহার করে (event pump সহ), তাই কাজ করবে।

---

### `sms-option FAILED all strategies`

**চেক:**
1. Console-এ `⭐⭐⭐ WINNER:` আছে? কোন strategy failed তা লগ দেখো
2. Facebook-এর button-এর exact text ভিন্ন হলে `config.json`-এ `sms_option_text` আপডেট করো
3. DevTools (F12) → Inspect → actual text কপি করো
4. Text difference的例子: `"Get code via text"` বনাম `"Get code via SMS"`

---

### `cannot unpack non-iterable NoneType object`

**কারণ:** `process_number()` function থেকে `return True, None` লাইন বাদ পড়েছে।

**সমাধান:** `process.py`-এ `process_number`-এর try block-এর শেষে (close mode if/else-এর পর) `return True, None` লাইন আছে কি না চেক করো।

---

### Button click হচ্ছে, কিন্তু next page load হচ্ছে না

**সমাধান:**
- `config.json`-এ `delays.after_click` বাড়াও: `1500 → 3000`
- অথবা `wait_for_load_state("networkidle", timeout=10000)` ইতিমধ্যে আছে কি না চেক করো

---

### EXE build হয়, কিন্তু double-click-এ কিছু হয় না

**চেক:**
1. `dist\ChromeAutomation\` ফোল্ডার **সরানো যায় না** — সব ফাইল একসাথে থাকতে হবে
2. `config.json` EXE-এর পাশে আছে কি না দেখো
3. Command prompt থেকে চালাও (error দেখাবে):
   ```cmd
   cd dist\ChromeAutomation
   ChromeAutomation.exe
   ```

---

### All workers crash → auto-stop, কিন্তু numbers pending-এ

**কারণ:** `process_number()` `None` return করছিল, unpack fail।

**সমাধান:** উপরের `cannot unpack` section দেখো।

---

### `ModuleNotFoundError: No module named 'app'`

**কারণ:** `run.py` সঠিক folder থেকে চালাচ্ছো না।

```bash
cd C:\workspace\automation\facebookV1    # correct folder
python run.py
```

`run.py`-এর পাশে `app\` ফোল্ডার আছে কি না চেক করো।

---

## 📂 Project Structure

```
facebookV1/
├── config.json                  ← সব setting (editable)
├── requirements.txt             ← pip dependencies
├── run.py                       ← entry point
├── data.db                      ← SQLite (auto-created)
├── README.md                    ← এই ফাইল
│
└── app/
    ├── __init__.py
    ├── config_manager.py        ← JSON load/save/update
    ├── database.py              ← SQLite numbers queue
    ├── core.py                  ← worker pool manager
    ├── process.py               ← single number automation
    │
    └── ui/
        ├── __init__.py
        ├── theme.py             ← colors, fonts
        └── window.py            ← 4-tab UI
```

---

## ⚙ Configuration Reference

`config.json`-এর প্রতিটা key:

| Key | Type | Default | Description |
|---|---|---|---|
| `target_url` | string | `https://example.com` | Facebook phone verify URL |
| `chromium_directory` | string | `""` | Custom Chrome path (খালি = default Playwright Chromium) |
| `user_data_dir` | string | `./user_data` | `session_mode: continue`-এ persistent profile |
| `session_mode` | `"fresh"` \| `"continue"` | `"fresh"` | `fresh`=clean context; `continue`=persistent |
| `close_mode` | `"auto"` \| `"manual"` | `"auto"` | `auto`=ব্রাউজার নিজে বন্ধ; `manual`=user X চাপা পর্যন্ত wait |
| `max_concurrent` | int | `3` | একসাথে কতগুলো browser খোলা |
| `headless` | bool | `false` | `manual` mode-এ অবশ্যই `false` |
| `timeout_ms` | int | `30000` | Element wait timeout (ms) |
| `selectors.target_id` | string | `#_r_2_` | Input ID (Facebook) |
| `selectors.target_input` | string | `input[aria-invalid="false"]` | Fallback input selector |
| `selectors.submit_button` | string | `div[role="button"]` | Fallback submit selector (শুধু legacy) |
| `selectors.submit_button_text` | string | `"Continue"` | Button visible text |
| `selectors.sms_option_text` | string | `"Get code via SMS"` | SMS option visible text |
| `delays.after_goto` | int | `2000` | Navigate-এর পর wait (ms) |
| `delays.after_fill` | int | `500` | Fill-এর পর wait (ms) |
| `delays.after_click` | int | `1500` | Continue click-এর পর wait (ms) |
| `delays.wait_after_submit` | int | `30000` | Continue#2-এর পর close-এর আগে wait (ms) |

---

## 🔄 Update Workflow (নতুন কম্পিউটারে)

```bash
# 1. Repo clone
git clone https://github.com/YOUR_USERNAME/YOUR_REPO.git
cd YOUR_REPO

# 2. Venv
py -3.12 -m venv venv
venv\Scripts\activate

# 3. Deps
pip install -r requirements.txt

# 4. Browser
python -m playwright install chromium

# 5. Run
python run.py
```

পুরোনো `config.json` চাইলে copy করো। `data.db` সবসময় local — GitHub-এ commit হয় না।

---

## 📝 Notes

- **Data persists locally** — `data.db` (SQLite) project folder-এ থাকে। GitHub-এ `.gitignore` করো।
- **`config.json`** Git-tracked (template হিসেবে), user-specific settings overwrite হয়।
- **Virtual environment** কখনো commit করবে না (`venv/` ignore)।
- **`user_data/`** folder `session_mode: continue`-তে persistent profile — sensitive cookies থাকে, ignore করো।

**Recommended `.gitignore`:**
```gitignore
venv/
__pycache__/
*.pyc
data.db
data.db-wal
data.db-shm
user_data/
dist/
build/
*.spec
.env
```

---

## 🆘 Getting Help

সমস্যা হলে GitHub Issues-এ এগুলো পোস্ট করো:
1. OS + Python version (`python --version`)
2. Console-এর শেষ ২০ লাইন log
3. `config.json` (sensitive info মুছে)
4. `pip list` output
5. `playwright --version` output

---

**Last updated:** 2026