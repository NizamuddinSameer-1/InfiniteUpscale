# login_account.py
"""
Fixed login script - uses your REAL Chrome browser instead of 
Playwright's stripped Chromium. This fixes:
  - Pages stuck loading
  - Google login not working  
  - Tabs freezing
  - Gmail not opening

Usage:
    python login_account.py list   <- see all accounts
    python login_account.py 1      <- login account_1
    python login_account.py 2      <- login account_2
    python login_account.py all    <- login all one by one
"""

import asyncio
import json
import sys
import os
import subprocess
import shutil
from pathlib import Path
from playwright.async_api import async_playwright


# ─────────────────────────────────────────────────────────────────────────────
# Find Chrome / Chromium on this Windows machine
# ─────────────────────────────────────────────────────────────────────────────

def find_chrome() -> str | None:
    """
    Find real Chrome or Edge installed on Windows.
    Returns full path to executable or None.
    """
    candidates = [
        # Google Chrome - most common locations
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe"),

        # Microsoft Edge (Chromium-based, works perfectly)
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.expandvars(r"%PROGRAMFILES(X86)%\Microsoft\Edge\Application\msedge.exe"),

        # Brave Browser
        os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    ]

    for path in candidates:
        if path and os.path.exists(path):
            return path

    # Try finding via PATH
    for name in ["chrome", "google-chrome", "chromium", "msedge"]:
        found = shutil.which(name)
        if found:
            return found

    return None


def find_playwright_chromium() -> str | None:
    """
    Find Playwright's own Chromium as last resort.
    """
    import playwright
    playwright_dir = Path(playwright.__file__).parent

    # Common Playwright chromium locations
    patterns = [
        "driver/package/.local-chromium/*/chrome-win/chrome.exe",
        "driver/package/.local-chromium/*/chrome-linux/chrome",
        ".local-chromium/*/chrome-win/chrome.exe",
    ]

    for pattern in patterns:
        matches = list(playwright_dir.glob(pattern))
        if matches:
            return str(matches[0])

    # Check PLAYWRIGHT_BROWSERS_PATH
    browsers_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
    if browsers_path:
        matches = list(Path(browsers_path).glob("**/chrome.exe"))
        if matches:
            return str(matches[0])

    return None


# ─────────────────────────────────────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────────────────────────────────────

def load_config() -> dict:
    config_path = Path("config.json")
    if not config_path.exists():
        print("❌ config.json not found!")
        print("   Run this from the ComfyBot folder.")
        sys.exit(1)
    with open(config_path) as f:
        return json.load(f)


def get_account(config: dict, number: int) -> dict | None:
    name = f"account_{number}"
    for acc in config["accounts"]:
        if acc["name"] == name:
            return acc
    return None


def list_accounts(config: dict):
    print("\n📋 Account Status:\n")
    print(f"  {'#':<5} {'Name':<15} {'Email':<38} {'Session'}")
    print(f"  {'─'*5} {'─'*15} {'─'*38} {'─'*12}")

    for i, acc in enumerate(config["accounts"], 1):
        profile = Path(acc["profile_dir"])

        has_session = False
        if profile.exists():
            # Check for Chrome session files specifically
            session_files = (
                list(profile.glob("Default/Cookies")) +
                list(profile.glob("Default/Login Data")) +
                list(profile.glob("Default/Preferences"))
            )
            has_session = len(session_files) > 0

        session_text = "✅ Logged in" if has_session else "❌ Not logged in"
        email = acc.get("email", "NOT SET")

        if "REPLACE" in email:
            email_display = f"⚠️  {email}"
        else:
            email_display = email

        print(f"  {i:<5} {acc['name']:<15} {email_display:<38} {session_text}")

    print()


# ─────────────────────────────────────────────────────────────────────────────
# Method 1: Launch real Chrome with custom profile (BEST METHOD)
# ─────────────────────────────────────────────────────────────────────────────

def launch_real_chrome(account: dict, chrome_path: str):
    """
    Launch real Chrome pointing to our custom profile directory.
    User logs in normally, Chrome saves everything automatically.
    This is the most reliable method - full Chrome, no restrictions.
    """
    name        = account["name"]
    email       = account.get("email", "unknown")
    profile_dir = Path(account["profile_dir"]).resolve()
    cloud_url   = account.get("cloud_url", "https://www.comfy.org/cloud")

    # Create profile dir
    profile_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n{'═'*58}")
    print(f"  Account  : {name}")
    print(f"  Email    : {email}")
    print(f"  Profile  : {profile_dir}")
    print(f"  Browser  : {chrome_path}")
    print(f"{'═'*58}")
    print()
    print("  ┌──────────────────────────────────────────────────────┐")
    print("  │  INSTRUCTIONS:                                       │")
    print("  │                                                      │")
    print("  │  1. Chrome opens automatically                       │")
    print("  │  2. Log in with:                                     │")
    print(f"  │     📧 {email:<46}│")
    print("  │  3. Complete Google sign-in                          │")
    print("  │  4. If asked for 2FA - complete it                   │")
    print("  │  5. Navigate to ComfyUI Cloud dashboard              │")
    print("  │  6. ⭐ CLOSE the Chrome window                       │")
    print("  │  7. Come back here and press ENTER                   │")
    print("  └──────────────────────────────────────────────────────┘")
    print()
    input("  👉 Press ENTER to open Chrome...")
    print()

    # Chrome flags for best compatibility
    chrome_args = [
        chrome_path,
        f"--user-data-dir={profile_dir}",      # Our custom profile
        "--profile-directory=Default",           # Use Default profile inside
        cloud_url,                               # Open this URL
        "--new-window",                          # Open in new window
        "--start-maximized",                     # Full screen
        "--no-first-run",                        # Skip setup wizard
        "--no-default-browser-check",            # Skip default browser prompt
        "--disable-default-apps",               # No default apps popup
        "--disable-extensions-except=",         # No extensions interference
        "--flag-switches-begin",
        "--flag-switches-end",
    ]

    print(f"  🌐 Opening Chrome for {name}...")
    print(f"  📍 URL: {cloud_url}")
    print()

    # Launch Chrome as subprocess (NOT Playwright - real Chrome!)
    process = subprocess.Popen(
        chrome_args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    print("  ✅ Chrome is open!")
    print("  👆 Log in now with the email above.")
    print("  👆 When done, CLOSE Chrome window, then press ENTER here.")
    print()

    input("  Press ENTER after closing Chrome to save the session...")

    # Kill Chrome process if still running
    try:
        process.terminate()
        process.wait(timeout=5)
    except Exception:
        try:
            process.kill()
        except Exception:
            pass

    print(f"\n  ✅ Session saved for {name}!")
    print(f"  📁 Location: {profile_dir}")
    print()


# ─────────────────────────────────────────────────────────────────────────────
# Method 2: Playwright with channel='chrome' (uses your installed Chrome)
# ─────────────────────────────────────────────────────────────────────────────

async def login_with_playwright_chrome(account: dict):
    """
    Use Playwright but with channel='chrome' so it uses
    your REAL installed Chrome, not the stripped Chromium.
    Falls back to chromium with better settings if Chrome not installed.
    """
    name        = account["name"]
    email       = account.get("email", "unknown")
    profile_dir = Path(account["profile_dir"]).resolve()
    cloud_url   = account.get("cloud_url", "https://www.comfy.org/cloud")

    profile_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n{'═'*58}")
    print(f"  Account  : {name}")
    print(f"  Email    : {email}")
    print(f"  Profile  : {profile_dir}")
    print(f"{'═'*58}")
    print()
    print("  ┌──────────────────────────────────────────────────────┐")
    print("  │  1. Browser opens automatically                      │")
    print("  │  2. Log in with the email above                      │")
    print("  │  3. Complete Google sign-in + 2FA if needed          │")
    print("  │  4. Reach the ComfyUI Cloud dashboard                │")
    print("  │  5. Close the browser window                         │")
    print("  │  6. Press ENTER here                                 │")
    print("  └──────────────────────────────────────────────────────┘")
    print()
    input("  👉 Press ENTER to open browser...")
    print()

    async with async_playwright() as p:
        print(f"  🌐 Launching browser for {name}...")

        # Common good args for both Chrome and Chromium
        good_args = [
            "--start-maximized",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-blink-features=AutomationControlled",
            "--disable-dev-shm-usage",          # Prevents crashes
            "--disable-background-timer-throttling",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
            "--disable-features=TranslateUI",
            "--lang=en-US",
        ]

        context = None

        # Try 1: Use real Chrome via channel
        try:
            print("  Trying real Chrome...")
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                channel="chrome",               # ← KEY: uses YOUR Chrome
                headless=False,
                args=good_args,
                no_viewport=True,
                ignore_https_errors=True,
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
            )
            print("  ✅ Real Chrome opened!")

        except Exception as e1:
            print(f"  ⚠️  Real Chrome not found: {e1}")

            # Try 2: Use Edge via channel
            try:
                print("  Trying Microsoft Edge...")
                context = await p.chromium.launch_persistent_context(
                    user_data_dir=str(profile_dir),
                    channel="msedge",           # ← Uses Edge
                    headless=False,
                    args=good_args,
                    no_viewport=True,
                    ignore_https_errors=True,
                )
                print("  ✅ Edge opened!")

            except Exception as e2:
                print(f"  ⚠️  Edge not found: {e2}")

                # Try 3: Playwright Chromium with better settings
                print("  Using Playwright Chromium with improved settings...")
                context = await p.chromium.launch_persistent_context(
                    user_data_dir=str(profile_dir),
                    headless=False,
                    args=good_args + [
                        "--disable-gpu=false",
                        "--enable-gpu-rasterization",
                        "--enable-zero-copy",
                        "--ignore-gpu-blocklist",
                    ],
                    no_viewport=True,
                    ignore_https_errors=True,
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Safari/537.36"
                    ),
                )
                print("  ✅ Playwright Chromium opened!")

        if not context:
            print("  ❌ Could not open any browser!")
            return

        # Remove webdriver detection
        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
            Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
            window.chrome = {runtime: {}};
        """)

        # Get or open page
        page = context.pages[0] if context.pages else await context.new_page()

        print(f"  📍 Going to {cloud_url}...")
        try:
            await page.goto(
                cloud_url,
                wait_until="domcontentloaded",
                timeout=60000
            )
        except Exception as e:
            print(f"  ⚠️  Page load note: {e}")
            print("  (Browser is still open - proceed with login)")

        print()
        print(f"  ✅ Browser is open!")
        print(f"  👆 Log in with: {email}")
        print(f"  👆 Close browser when done, then press ENTER here.")
        print()

        input("  Press ENTER after closing the browser...")

        try:
            await context.close()
        except Exception:
            pass

    print(f"\n  ✅ Session saved for {name}!")
    print(f"  📁 Saved to: {profile_dir}")
    print()


# ─────────────────────────────────────────────────────────────────────────────
# Main login function - picks best method automatically
# ─────────────────────────────────────────────────────────────────────────────

async def login_single_account(account: dict):
    """
    Automatically picks the best browser method:
    1. Real Chrome (subprocess) - BEST for Google login
    2. Playwright + Chrome channel - Good
    3. Playwright + Edge channel - Good  
    4. Playwright Chromium improved - Last resort
    """
    chrome_path = find_chrome()

    if chrome_path:
        print(f"\n  ✅ Found real browser: {chrome_path}")
        print(f"  Using real browser for best Google login compatibility.")
        # Use real Chrome directly - best for Google sign-in
        launch_real_chrome(account, chrome_path)
    else:
        print(f"\n  ℹ️  Real Chrome not found, using Playwright with best settings.")
        await login_with_playwright_chrome(account)


# ─────────────────────────────────────────────────────────────────────────────
# Verify saved session
# ─────────────────────────────────────────────────────────────────────────────

def verify_session(account: dict) -> bool:
    """Check if login session was actually saved."""
    profile_dir = Path(account["profile_dir"])

    # These files exist when Chrome/Chromium has a saved session
    session_indicators = [
        profile_dir / "Default" / "Cookies",
        profile_dir / "Default" / "Login Data",
        profile_dir / "Default" / "Preferences",
        profile_dir / "Default" / "Local Storage",
    ]

    found = [f for f in session_indicators if f.exists()]

    if found:
        print(f"  ✅ Session verified! Found {len(found)} session files.")
        return True
    else:
        print(f"  ⚠️  No session files found yet.")
        print(f"     This is normal if you just created the profile.")
        print(f"     Files will appear after first login.")
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Login all accounts
# ─────────────────────────────────────────────────────────────────────────────

async def login_all_accounts(config: dict):
    accounts = config["accounts"]
    total = len(accounts)

    print(f"\n🔄 Setting up {total} accounts one by one.\n")

    for i, account in enumerate(accounts, 1):
        email = account.get("email", "")

        if "REPLACE" in email:
            print(
                f"[{i}/{total}] ⏭️  Skipping {account['name']} "
                f"- email not configured in config.json"
            )
            continue

        print(f"\n[{i}/{total}] Next account: {account['name']}")

        # Check existing session
        profile = Path(account["profile_dir"])
        session_files = (
            list(profile.glob("Default/Cookies")) if profile.exists() else []
        )

        if session_files:
            answer = input(
                f"  {account['name']} already has a session. "
                f"Re-login? (y/n): "
            ).strip().lower()
            if answer != "y":
                print(f"  ⏭️  Skipping")
                continue

        await login_single_account(account)
        verify_session(account)

        if i < total:
            next_acc = accounts[i]
            ans = input(
                f"\n  Continue to {next_acc['name']}? (y/n): "
            ).strip().lower()
            if ans != "y":
                print(f"\n  Stopped at {i}/{total}.")
                break

    print("\n✅ All done!")


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

async def main():
    config = load_config()

    # Detect available browser upfront
    chrome_path = find_chrome()
    if chrome_path:
        print(f"\n🌐 Browser found: {chrome_path}")
    else:
        print("\n⚠️  Chrome/Edge not found. Will use Playwright Chromium.")
        print("   Tip: Install Google Chrome for best Google login experience.")

    # No arguments - interactive menu
    if len(sys.argv) < 2:
        print("\n🤖 ComfyUI Account Login Tool")
        print("─" * 42)
        list_accounts(config)
        print("Commands:")
        print("  python login_account.py 1      ← login account_1")
        print("  python login_account.py 2      ← login account_2")
        print("  python login_account.py all    ← login all accounts")
        print("  python login_account.py list   ← show status")
        print()
        choice = input("Enter choice: ").strip().lower()
    else:
        choice = sys.argv[1].strip().lower()

    # ── Handle choice ─────────────────────────────────────────────────────

    if choice == "list":
        list_accounts(config)

    elif choice == "all":
        await login_all_accounts(config)

    elif choice.isdigit():
        number = int(choice)
        account = get_account(config, number)

        if account is None:
            print(f"\n❌ account_{number} not found in config.json")
            print(f"   Available: 1 to {len(config['accounts'])}")
            sys.exit(1)

        email = account.get("email", "")
        if "REPLACE" in email:
            print(f"\n⚠️  {account['name']} has placeholder email: {email}")
            go = input("   Continue anyway? (y/n): ").strip().lower()
            if go != "y":
                sys.exit(0)

        await login_single_account(account)
        verify_session(account)

    else:
        print(f"\n❌ Unknown: '{choice}'")
        print("   Use a number (1-20), 'all', or 'list'")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())