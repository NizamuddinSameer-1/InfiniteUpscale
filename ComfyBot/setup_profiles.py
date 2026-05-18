# setup_profiles.py
"""
One-time utility: creates profile directories for all accounts
and optionally launches browser for manual login session saving.

Run: python setup_profiles.py
"""

import asyncio
import json
import os
from pathlib import Path
from playwright.async_api import async_playwright


async def setup_account(account: dict, headless: bool = False):
    """Launch browser for one account to save login session."""
    profile_dir = Path(account["profile_dir"]).resolve()
    profile_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n{'='*50}")
    print(f"Setting up: {account['name']} ({account['email']})")
    print(f"Profile: {profile_dir}")
    print(f"{'='*50}")
    print("1. Log in with the account shown above")
    print("2. Complete any 2FA if required")
    print("3. Navigate to the ComfyUI Cloud dashboard")
    print("4. Close the browser window when done")
    print("5. Press Enter in this terminal to save the session")
    print(f"{'='*50}\n")

    async with async_playwright() as p:
        browser = await p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
            args=[
                "--start-maximized",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--disable-extensions",
                "--disable-popup-blocking",
                "--ignore-certificate-errors",
            ],
            viewport={"width": 1400, "height": 900},
        )

        # Reuse an existing page if present, otherwise open a new one
        if browser.pages:
            page = browser.pages[0]
        else:
            page = await browser.new_page()
        page.set_default_navigation_timeout(60000)
        page.set_default_timeout(60000)
        await page.goto(account["cloud_url"], wait_until="load", timeout=60000)
        await asyncio.sleep(2)  # Give page time to load

        # Wait for user to close browser and press Enter
        input("Press Enter after closing the browser to save the session...")

        await browser.close()

    print(f"✅ Session saved for {account['name']}")


async def main():
    with open("config.json") as f:
        config = json.load(f)

    accounts = config["accounts"]
    print(f"Found {len(accounts)} accounts in config.json\n")

    # Create all profile directories first
    for acc in accounts:
        Path(acc["profile_dir"]).mkdir(parents=True, exist_ok=True)
        print(f"✅ Created directory: {acc['profile_dir']}")

    print("\nWhich accounts need login setup?")
    print("  all     - Set up all accounts one by one")
    print("  new     - Only accounts without saved sessions")
    print("  number  - Specific account number (e.g. '5' for account_5)")
    choice = input("\nEnter choice: ").strip().lower()

    if choice == "all":
        targets = accounts
    elif choice == "new":
        targets = [
            acc for acc in accounts
            if not any(Path(acc["profile_dir"]).iterdir()
                      if Path(acc["profile_dir"]).exists() else [])
        ]
        print(f"Found {len(targets)} accounts without sessions")
    elif choice.isdigit():
        idx = int(choice) - 1
        targets = [accounts[idx]] if 0 <= idx < len(accounts) else []
    else:
        print("Invalid choice")
        return

    for account in targets:
        await setup_account(account)
        cont = input(f"\nContinue to next account? (y/n): ").strip().lower()
        if cont != "y":
            break

    print("\n✅ Setup complete!")


if __name__ == "__main__":
    asyncio.run(main())