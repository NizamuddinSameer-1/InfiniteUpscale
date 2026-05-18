# InfiniteUpscale

An automation tool for managing multiple accounts and performing various tasks across different platforms.

## Features

- Multi-account management
- Browser automation
- Telegram integration
- Video processing tools
- Account setup and login handling

## Project Structure

```
ComfyBot/
├── account_manager.py      # Manages multiple accounts
├── browser_bot.py          # Browser automation functionality
├── login_account.py        # Handles account login processes
├── setup_profiles.py       # Sets up browser profiles
├── telegram_bot.py         # Telegram bot integration
├── video_tools.py          # Video processing utilities
├── config.json             # Configuration file
├── logger_setup.py         # Logging configuration
└── profiles/               # Browser profile data
    └── [account_number]/
        └── [profile_data]
```

## Installation

1. Clone the repository
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Usage

Refer to `ComfyBot_PROJECT_DOCUMENTATION.md` for detailed usage instructions.

## Configuration

Edit `config.json` to configure:
- API keys
- Account credentials
- Browser settings
- Automation parameters

## Requirements

See `requirements.txt` for Python dependencies.

## License

MIT License