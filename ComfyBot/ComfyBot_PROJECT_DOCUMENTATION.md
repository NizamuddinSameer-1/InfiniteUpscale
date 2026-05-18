# ComfyUI Video Pipeline Bot - Complete Project Documentation

## Project Overview
A Telegram bot that processes videos across multiple ComfyUI Cloud accounts in parallel. It splits videos, processes them concurrently on 4 accounts, and merges the results.

## Directory Structure
```
ComfyBot/
├── telegram_bot.py       # Main entry point - Telegram bot interface
├── browser_bot.py        # ComfyUI browser automation (Playwright)
├── video_tools.py        # Video splitting/merging (FFmpeg)
├── config.json           # Configuration (accounts, segments, etc.)
├── requirements.txt     # Python dependencies
├── workflows/            # ComfyUI workflow JSON files
│   └── sameer Private Video enhancer final (2) (1).json
├── profiles/            # Playwright browser profiles (saved sessions)
│   ├── account_1/
│   ├── account_2/
│   ├── account_3/
│   └── account_4/
├── debug/               # Debug screenshots
└── temp/                # Temporary processing files
```

## Module Details

### 1. telegram_bot.py
**Purpose**: Telegram bot interface, main orchestrator

**Key Functions**:
- `start()` - /start command handler
- `handle_video()` - Process video files from Telegram
- `handle_link()` - Process Google Drive links (via gdown)
- `process_video_pipeline()` - Main orchestrator

**Workflow**:
1. Download video from Telegram/Google Drive
2. Split video into N segments (video_tools.py)
3. Launch N browser bots in parallel
4. Wait for all to complete
5. Merge results (video_tools.py)
6. Send back to user

**Security Features**:
- Allowed users list for authorization
- Network error handling with auto-retry
- Temporary file cleanup

### 2. browser_bot.py
**Purpose**: Playwright browser automation for ComfyUI Cloud

**Core Components**:
- `ComfyUIBot` class with methods for each step of the automation process
- `ProcessingResult` dataclass for tracking results
- Extensive debugging and error handling

**Key Methods**:

#### Browser Management
- `launch_browser()` - Start browser with saved profile
- `navigate_to_cloud()` - Go to ComfyUI cloud URL
- `click_launch_cloud()` - Click launch button if needed
- `wait_for_comfyui_load()` - Wait for ComfyUI interface to load

#### Workflow Operations
- `load_workflow()` - Load ComfyUI workflow JSON via file input
- `upload_video()` - Upload video using native file chooser (not fetch API)
- `click_queue_prompt()` - Queue workflow with multiple fallback methods
- `wait_for_processing()` - Multi-method completion detection
- `download_output()` - Download processed video with duplicate prevention

**Special Features**:
- Saved sessions to skip login
- Network-aware upload verification
- Multiple queue methods (JS API → button click → keyboard)
- Robust processing detection (network + DOM signals)
- DOM cleanup to prevent stale output detection
- Timestamp-based newest output selection

### 3. video_tools.py
**Purpose**: Video processing via FFmpeg

**Functions**:
- `get_duration()` - Get video length in seconds
- `get_video_info()` - Get detailed video metadata
- `split_video()` - Split into N segments with re-encoding (not copy)
- `merge_videos()` - Concatenate segments with re-encoding
- `normalize_and_merge()` - Normalize segments before merging
- `clean_all_temp()` - Nuclear cleanup of temp directory

**Critical Improvements**:
- Re-encoding instead of `-c copy` for accurate segment boundaries
- Duration validation to catch processing issues
- Hash-based duplicate segment detection
- FPS normalization for smooth merging

### 4. config.json
**Configuration**:
```json
{
  "num_segments": 4,
  "max_segments": 8,
  "headless": false,
  "rotation_strategy": "least_used",
  "credits_per_account": 400,
  "adaptive_segments": true,
  "stagger_launch_seconds": 3,
  "accounts": [
    {
      "name": "account_1",
      "email": "sameertheforeigner@gmail.com",
      "profile_dir": "./profiles/account_1",
      "cloud_url": "https://www.comfy.org/cloud",
      "launch_url": "https://cloud.comfy.org"
    },
    {
      "name": "account_2",
      "email": "moviesverse0876@gmail.com",
      "profile_dir": "./profiles/account_2",
      "cloud_url": "https://www.comfy.org/cloud",
      "launch_url": "https://cloud.comfy.org"
    },
    {
      "name": "account_3",
      "email": "moviesverse0123@gmail.com",
      "profile_dir": "./profiles/account_3",
      "cloud_url": "https://www.comfy.org/cloud",
      "launch_url": "https://cloud.comfy.org"
    },
    {
      "name": "account_4",
      "email": "growthovercomfort01@gmail.com",
      "profile_dir": "./profiles/account_4",
      "cloud_url": "https://www.comfy.org/cloud",
      "launch_url": "https://cloud.comfy.org"
    }
  ]
}
```

## Data Flow
```
User sends video (Telegram)
        │
        ▼
Download → Split (4 parts)
        │
        ├──────────────────┬──────────────────┐
        ▼                  ▼                  ▼
    Account 1           Account 2          Account 3+4
    browser_bot         browser_bot        browser_bot
        │                  │                  │
        ├─ Launch         ├─ Launch         ├─ Launch
        ├─ Login (skip)  ├─ Login (skip)   ├─ Login (skip)
        ├─ Upload        ├─ Upload         ├─ Upload
        ├─ Queue         ├─ Queue          ├─ Queue
        ├─ Wait          ├─ Wait           ├─ Wait
        └─ Download     └─ Download       └─ Download
        │                  │                  │
        └──────────────────┴──────────────────┘
                        ▼
                Merge all outputs
                        │
                        ▼
                Send to user (Telegram)
```

## Parallel Processing Implementation
```python
# Create tasks for all accounts
tasks = [
    process_single_account(account, segment)
    for account, segment in zip(accounts, segments)
]

# Run all in parallel
results = await asyncio.gather(*tasks)
```

## Key Features

### 1. Saved Sessions
- Uses Playwright profiles to store login cookies
- Eliminates need for repeated authentication
- Profiles stored in `profiles/account_[1-4]/` directories

### 2. Network-Aware Upload
- Waits for actual server upload confirmation (POST /upload/image)
- Not just widget value changes
- Timeout protection (7 minutes max)

### 3. Multi-Method Queue System
1. JavaScript `app.queuePrompt()` (primary)
2. JavaScript `api.queuePrompt()` (fallback)
3. Button click with dialog handling (fallback)
4. React-aware click (fallback)
5. Ctrl+Enter keyboard shortcut (fallback)

### 4. Robust Processing Detection
Multiple concurrent detection methods:
- `app.runningNodeId` monitoring
- Progress bar visibility
- `node.executing` / `node.is_executing` flags
- Spinner/loading indicators
- Network responses (`/executing`, `/progress`)
- New output element appearance

### 5. Duplicate Prevention Mechanisms
- DOM cleanup before queueing (removes old video/img elements)
- Timestamp-based newest output selection
- History API validation with prompt ID matching
- Minimum 60-second processing time requirement

### 6. Error Handling & Recovery
- Debug screenshots on failure
- Network error auto-retry
- Segment validation (size, format checks)
- Fallback merging strategies
- Temporary file cleanup

## Dependencies
```
python-telegram-bot  # Telegram Bot API
playwright          # Browser automation
ffmpeg-python       # Video processing
gdown               # Google Drive downloads
asyncio             # Concurrent processing
```

## Installation & Setup
1. Install Python dependencies: `pip install -r requirements.txt`
2. Install Playwright browsers: `playwright install`
3. Configure Telegram bot token in `telegram_bot.py`
4. Set up ComfyUI Cloud accounts and save login sessions
5. Place workflow JSON in `workflows/` directory
6. Run: `python telegram_bot.py`

## Security Notes
- `config.json` contains email addresses (not passwords)
- Browser profiles store session cookies
- For production: Move Telegram bot token to environment variable
- Temporary files stored in `C:\ComfyBot_temp` (outside OneDrive)

## Troubleshooting Common Issues

### Segment Duration Mismatch
- Cause: Using `-c copy` instead of re-encoding
- Fix: Video tools now use re-encoding for accurate cuts

### Stale Output Detection
- Cause: ComfyUI retaining old outputs in DOM
- Fix: DOM cleanup before queueing + timestamp validation

### Upload Failures
- Cause: Timing issues with widget updates
- Fix: Network response monitoring for upload confirmation

### Queue Failures
- Cause: Changing ComfyUI UI/selectors
- Fix: Multiple fallback methods with timeouts

## Performance Characteristics
- Typical processing time: 2-3 minutes per segment
- Parallel processing: 4 segments processed simultaneously
- Network usage: High during upload/download phases
- CPU usage: Moderate during FFmpeg operations
- Memory usage: Low to moderate (browser profiles)

## Future Improvements
1. Add dynamic account scaling based on available credits
2. Implement segment retry mechanism for failed accounts
3. Add progress reporting to Telegram during processing
4. Support different workflow types via configuration
5. Add video preprocessing options (resolution, format)
6. Implement queue priority system for urgent videos