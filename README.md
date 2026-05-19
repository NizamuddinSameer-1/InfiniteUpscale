# InfiniteUpscale

InfiniteUpscale is a self-built video enhancement system for faceless content creators with low-end laptops. It automates video upload, cloud enhancement, multi-account rotation, and result delivery through Telegram.

## Why this project exists

I built this because I did not have a high-end computer, but I still needed to enhance videos for my content. Paid enhancers are expensive, so I created a free workflow using ComfyUI / Comfy Cloud credits, Telegram upload, and multiple browser profiles to distribute work across many accounts.

## What it does

- Accepts video uploads through Telegram
- Splits each video into 4 parts for parallel processing
- Uses multiple free Comfy Cloud accounts to avoid total credit limits
- Rotates split parts across 50-60 browser profiles/accounts
- Logs in to each account automatically and processes video parts
- Merges enhanced parts back together in the original order
- Sends the final enhanced video back through Telegram

## Key features

- Free cloud-powered video enhancement pipeline
- Browser automation for account login and profile rotation
- Telegram bot integration for upload and delivery
- Video splitting/merging workflow for faster processing
- Profile and credit management across many accounts

## Project structure

```
ComfyBot/
├── account_manager.py      # Manages multiple accounts and profile rotation
├── browser_bot.py          # Browser automation logic
├── login_account.py        # Handles account login and session management
├── setup_profiles.py       # Sets up browser profiles for each account
├── telegram_bot.py         # Telegram bot upload/download integration
├── video_tools.py          # Video splitting, merging, and enhancement helpers
├── config.json             # Configuration file for accounts and settings
├── logger_setup.py         # Logging setup
├── requirements.txt        # Python dependencies
└── profiles/               # Browser profile data and account state
```

## Installation

1. Clone the repository
2. Install dependencies:
   ```bash
   pip install -r ComfyBot/requirements.txt
   ```

## Usage

1. Configure `config.json` with your Telegram bot token, Comfy Cloud accounts, and browser settings.
2. Run the Telegram bot to start accepting uploads.
3. Upload a video through Telegram to begin enhancement.
4. The system splits the video, processes it across multiple accounts, and returns the enhanced result.

Refer to `ComfyBot_PROJECT_DOCUMENTATION.md` for detailed setup and usage instructions.

## Notes

- This tool is designed for creators who need affordable video enhancement.
- It uses account rotation so each split video part is processed by a different profile.
- The workflow is optimized for free cloud credits and low-end hardware.

## License

MIT License