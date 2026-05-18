# telegram_bot.py
# ── LOGGING MUST BE FIRST ─────────────────────────────────────────────────────
from logger_setup import setup_logging, get_logger, events, Timer
setup_logging()   # ← Initialize before any other import
# ─────────────────────────────────────────────────────────────────────────────

import os
import asyncio
import time
from pathlib import Path
from typing import Optional

from telegram import Update
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    filters, ContextTypes
)

from account_manager import AccountManager
from browser_bot import ComfyUIBot
from video_tools import (
    split_video, merge_videos,
    get_duration, get_video_info
)

logger = get_logger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
BOT_TOKEN    = "YOUR_BOT_TOKEN_HERE"
TEMP_DIR     = Path("temp")
WORKFLOW_FILE = Path("workflows/sameer Private Video enhancer final (2) (1).json")
ALLOWED_USERS = [123456789]
# ─────────────────────────────────────────────────────────────────────────────

account_manager = AccountManager("config.json")


def is_authorized(update: Update) -> bool:
    return update.effective_user.id in ALLOWED_USERS


# ─────────────────────────────────────────────────────────────────────────────
# Commands
# ─────────────────────────────────────────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    logger.info(f"[/start] user={user.id} username={user.username}")

    if not is_authorized(update):
        logger.warning(f"[/start] UNAUTHORIZED user={user.id}")
        await update.message.reply_text("⛔ Unauthorized.")
        return

    summary = account_manager.get_pool_summary()
    logger.info(f"[/start] Pool summary: {summary}")

    await update.message.reply_text(
        f"🤖 *ComfyUI Video Bot*\n\n"
        f"✅ Healthy accounts: {summary['healthy']}/{summary['total']}\n"
        f"⚙️ Strategy: {summary['strategy']}\n\n"
        f"Send a video or Google Drive link.\n"
        f"/status → account pool details\n"
        f"/logs → recent errors",
        parse_mode="Markdown"
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    logger.info(f"[/status] user={user.id}")

    if not is_authorized(update):
        logger.warning(f"[/status] UNAUTHORIZED user={user.id}")
        await update.message.reply_text("⛔ Unauthorized.")
        return

    report = account_manager.get_status_report()
    logger.debug(f"[/status] Report generated:\n{report}")
    await update.message.reply_text(report, parse_mode="Markdown")


async def logs_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send last 50 lines of errors.log to the user."""
    user = update.effective_user
    logger.info(f"[/logs] user={user.id}")

    if not is_authorized(update):
        await update.message.reply_text("⛔ Unauthorized.")
        return

    error_log = Path("logs/errors.log")
    if not error_log.exists():
        await update.message.reply_text("📋 No errors logged yet. All good!")
        return

    try:
        with open(error_log, "r", encoding="utf-8") as f:
            lines = f.readlines()

        # Last 50 lines
        recent = "".join(lines[-50:])
        if len(recent) > 4000:
            recent = "...(truncated)\n" + recent[-3800:]

        await update.message.reply_text(
            f"📋 *Recent Errors (last 50 lines)*\n\n"
            f"```\n{recent}\n```",
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.error(f"[/logs] Failed to read log: {e}")
        await update.message.reply_text(f"❌ Could not read log: {e}")


# ─────────────────────────────────────────────────────────────────────────────
# Video Handlers
# ─────────────────────────────────────────────────────────────────────────────

async def handle_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    logger.info(
        f"[TELEGRAM] Video received | "
        f"user={user.id} | username={user.username}"
    )

    if not is_authorized(update):
        logger.warning(f"[TELEGRAM] UNAUTHORIZED video from user={user.id}")
        await update.message.reply_text("⛔ Unauthorized.")
        return

    TEMP_DIR.mkdir(exist_ok=True)
    msg = await update.message.reply_text("⬇️ Downloading video...")

    video = update.message.video or update.message.document
    if not video:
        logger.error(f"[TELEGRAM] No video object in message from user={user.id}")
        await msg.edit_text("❌ No video found.")
        return

    logger.info(
        f"[TELEGRAM] Video info | "
        f"file_id={video.file_id} | "
        f"size={getattr(video, 'file_size', 'unknown')} bytes"
    )

    input_path = TEMP_DIR / f"input_{update.message.message_id}.mp4"

    try:
        with Timer("telegram video download", logger):
            file = await context.bot.get_file(video.file_id)
            await file.download_to_drive(str(input_path))

        size_mb = os.path.getsize(input_path) / 1024 / 1024
        logger.info(
            f"[TELEGRAM] Download complete | "
            f"path={input_path} | size={size_mb:.2f}MB"
        )

    except Exception as e:
        logger.exception(f"[TELEGRAM] Download FAILED | user={user.id} | error={e}")
        events.error("telegram", "DownloadError", str(e))
        await msg.edit_text(f"❌ Download failed: {e}")
        return

    await msg.edit_text("✅ Downloaded. Starting pipeline...")
    await process_video_pipeline(update, context, str(input_path), msg)


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    text = update.message.text.strip()

    if "drive.google.com" not in text:
        return

    logger.info(f"[TELEGRAM] Drive link | user={user.id} | url={text[:80]}")

    if not is_authorized(update):
        logger.warning(f"[TELEGRAM] UNAUTHORIZED link from user={user.id}")
        await update.message.reply_text("⛔ Unauthorized.")
        return

    TEMP_DIR.mkdir(exist_ok=True)
    msg = await update.message.reply_text("⬇️ Downloading from Google Drive...")

    input_path = str(TEMP_DIR / f"gdrive_{update.message.message_id}.mp4")

    try:
        import gdown
        with Timer("gdrive download", logger):
            gdown.download(text, input_path, quiet=False, fuzzy=True)

        if not os.path.exists(input_path):
            raise FileNotFoundError(f"Downloaded file not found at {input_path}")

        size_mb = os.path.getsize(input_path) / 1024 / 1024
        logger.info(
            f"[GDRIVE] Download complete | "
            f"path={input_path} | size={size_mb:.2f}MB"
        )

    except Exception as e:
        logger.exception(f"[GDRIVE] Download FAILED | url={text[:80]} | error={e}")
        events.error("gdrive", "DownloadError", str(e))
        await msg.edit_text(f"❌ Google Drive download failed: {e}")
        return

    await msg.edit_text("✅ Downloaded. Starting pipeline...")
    await process_video_pipeline(update, context, input_path, msg)


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline
# ─────────────────────────────────────────────────────────────────────────────

async def process_video_pipeline(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    input_path: str,
    status_msg
):
    user_id = update.effective_user.id
    pipeline_start = time.time()
    selected_accounts = []

    logger.info(
        f"{'─'*60}\n"
        f"  PIPELINE START | user={user_id} | file={input_path}\n"
        f"{'─'*60}"
    )

    try:
        # ── Step 1: Analyse ───────────────────────────────────────────────
        logger.info(f"[PIPELINE] Step 1: Analysing video | path={input_path}")
        await status_msg.edit_text("🔍 Analysing video...")

        if not os.path.exists(input_path):
            logger.error(f"[PIPELINE] Input file missing | path={input_path}")
            await status_msg.edit_text("❌ Input file not found.")
            return

        with Timer("video analysis", logger):
            video_duration = get_duration(input_path)
            video_info = get_video_info(input_path)

        logger.info(
            f"[PIPELINE] Video analysis complete | "
            f"duration={video_duration:.2f}s | info={video_info}"
        )

        if video_duration <= 0:
            logger.error(
                f"[PIPELINE] Invalid duration={video_duration} | "
                f"file may be corrupt"
            )
            await status_msg.edit_text("❌ Could not read video duration.")
            return

        events.pipeline_start(user_id, video_duration, 0)

        # ── Step 2: Segment count ─────────────────────────────────────────
        logger.info(f"[PIPELINE] Step 2: Calculating optimal segments")

        with Timer("segment calculation", logger):
            num_segments = account_manager.calculate_optimal_segments(video_duration)

        logger.info(
            f"[PIPELINE] Optimal segments={num_segments} | "
            f"duration={video_duration:.1f}s"
        )

        # ── Step 3: Acquire accounts ──────────────────────────────────────
        logger.info(
            f"[PIPELINE] Step 3: Acquiring {num_segments} accounts | "
            f"strategy={account_manager.strategy}"
        )
        await status_msg.edit_text(
            f"📊 Duration: {video_duration:.1f}s | "
            f"Segments: {num_segments}\n"
            f"⏳ Acquiring accounts..."
        )

        with Timer("account acquisition", logger):
            selected_accounts = await account_manager.acquire_accounts(num_segments)

        if not selected_accounts:
            logger.error(
                f"[PIPELINE] No accounts available! "
                f"Pool: {account_manager.get_pool_summary()}"
            )
            events.error("pipeline", "NoAccountsAvailable", "All accounts busy/cooldown")
            await status_msg.edit_text(
                "❌ No healthy accounts available.\n"
                "Try /status to check pool health."
            )
            return

        actual_segments = len(selected_accounts)
        account_names = [a["name"] for a in selected_accounts]

        logger.info(
            f"[PIPELINE] Accounts acquired: {account_names} | "
            f"requested={num_segments} got={actual_segments}"
        )

        for acc in selected_accounts:
            events.account_acquired(acc["name"], account_manager.strategy)

        if actual_segments < num_segments:
            logger.warning(
                f"[PIPELINE] Got fewer accounts than planned | "
                f"planned={num_segments} got={actual_segments}"
            )

        # ── Step 4: Split video ───────────────────────────────────────────
        logger.info(
            f"[PIPELINE] Step 4: Splitting video | "
            f"segments={actual_segments} | output_dir={TEMP_DIR}"
        )
        await status_msg.edit_text(
            f"✂️ Splitting into {actual_segments} segments..."
        )

        with Timer("video split", logger):
            segments = split_video(input_path, actual_segments, str(TEMP_DIR))

        if not segments:
            logger.error("[PIPELINE] Split returned empty segments list")
            events.error("pipeline", "SplitFailed", "No segments created")
            await status_msg.edit_text("❌ Video splitting failed.")
            return

        logger.info(
            f"[PIPELINE] Split complete | "
            f"got={len(segments)} segments"
        )

        for i, seg in enumerate(segments):
            size = os.path.getsize(seg) / 1024 / 1024 if os.path.exists(seg) else 0
            logger.debug(
                f"[PIPELINE] Segment {i}: "
                f"path={seg} | size={size:.2f}MB"
            )

        if len(segments) != actual_segments:
            logger.warning(
                f"[PIPELINE] Segment count mismatch | "
                f"expected={actual_segments} got={len(segments)}"
            )
            actual_segments = len(segments)
            selected_accounts = selected_accounts[:actual_segments]

        # ── Step 5: Parallel processing ───────────────────────────────────
        stagger = account_manager.config.get("stagger_launch_seconds", 3)

        logger.info(
            f"[PIPELINE] Step 5: Launching {actual_segments} parallel tasks | "
            f"stagger={stagger}s"
        )
        await status_msg.edit_text(
            f"🚀 Processing {actual_segments} segments in parallel\n"
            f"Accounts: {', '.join(account_names)}\n"
            f"⏱️ Est. 3-6 minutes..."
        )

        tasks = [
            process_single_segment(
                account=selected_accounts[i],
                segment_path=segments[i],
                segment_index=i,
                stagger_delay=i * stagger,
                total_segments=actual_segments,
                user_id=user_id
            )
            for i in range(len(segments[:actual_segments]))
        ]

        with Timer("parallel segment processing", logger):
            results = await asyncio.gather(*tasks, return_exceptions=True)

        # ── Step 6: Collect results ───────────────────────────────────────
        logger.info("[PIPELINE] Step 6: Collecting results")
        output_files = []
        failed_indices = []

        for i, result in enumerate(results):
            acc_name = selected_accounts[i]["name"] if i < len(selected_accounts) else f"?{i}"

            if isinstance(result, Exception):
                logger.error(
                    f"[PIPELINE] Segment {i} EXCEPTION | "
                    f"account={acc_name} | "
                    f"type={type(result).__name__} | "
                    f"error={result}"
                )
                events.error("pipeline", type(result).__name__, str(result), acc_name)
                failed_indices.append(i)

            elif result and os.path.exists(str(result)):
                size_mb = os.path.getsize(str(result)) / 1024 / 1024
                logger.info(
                    f"[PIPELINE] Segment {i} SUCCESS | "
                    f"account={acc_name} | "
                    f"output={result} | size={size_mb:.2f}MB"
                )
                output_files.append(str(result))

            else:
                logger.error(
                    f"[PIPELINE] Segment {i} NO OUTPUT | "
                    f"account={acc_name} | result={result}"
                )
                events.error("pipeline", "NoOutput", f"segment {i} returned None", acc_name)
                failed_indices.append(i)

        logger.info(
            f"[PIPELINE] Results summary | "
            f"success={len(output_files)} | "
            f"failed={len(failed_indices)} | "
            f"failed_indices={failed_indices}"
        )

        if not output_files:
            logger.error("[PIPELINE] ALL segments failed - aborting merge")
            events.pipeline_end(user_id, time.time() - pipeline_start, False, 0, actual_segments)
            await status_msg.edit_text("❌ All segments failed.")
            return

        # ── Step 7: Merge ─────────────────────────────────────────────────
        logger.info(
            f"[PIPELINE] Step 7: Merging {len(output_files)} files | "
            f"inputs={output_files}"
        )
        await status_msg.edit_text(
            f"{'⚠️' if failed_indices else '✅'} "
            f"{len(output_files)}/{actual_segments} segments done\n"
            f"Merging final video..."
        )

        output_path = str(TEMP_DIR / f"final_output_{update.message.message_id}.mp4")

        with Timer("video merge", logger):
            merged_path = merge_videos(output_files, output_path)

        if not merged_path or not os.path.exists(merged_path):
            logger.error(
                f"[PIPELINE] Merge FAILED | "
                f"output_path={output_path} | "
                f"merged_path={merged_path}"
            )
            events.error("pipeline", "MergeFailed", f"inputs={output_files}")
            await status_msg.edit_text("❌ Merge failed.")
            return

        merge_size_mb = os.path.getsize(merged_path) / 1024 / 1024
        logger.info(
            f"[PIPELINE] Merge complete | "
            f"output={merged_path} | size={merge_size_mb:.2f}MB"
        )

        # ── Step 8: Send result ───────────────────────────────────────────
        elapsed = time.time() - pipeline_start
        logger.info(
            f"[PIPELINE] Step 8: Sending result | "
            f"elapsed={elapsed:.1f}s | size={merge_size_mb:.2f}MB"
        )
        await status_msg.edit_text("📤 Uploading to Telegram...")

        with Timer("telegram upload", logger):
            with open(merged_path, "rb") as f:
                await update.message.reply_video(
                    video=f,
                    caption=(
                        f"✅ *Done in {elapsed/60:.1f} min*\n"
                        f"📦 {actual_segments} segments | "
                        f"✅ {len(output_files)} ok | "
                        f"❌ {len(failed_indices)} failed\n"
                        f"📁 {merge_size_mb:.1f} MB"
                    ),
                    parse_mode="Markdown"
                )

        await status_msg.delete()

        events.pipeline_end(
            user_id, elapsed, True,
            len(output_files), actual_segments
        )

        logger.info(
            f"{'─'*60}\n"
            f"  PIPELINE COMPLETE | user={user_id} | "
            f"elapsed={elapsed:.1f}s | "
            f"segments={len(output_files)}/{actual_segments}\n"
            f"{'─'*60}"
        )

    except Exception as e:
        elapsed = time.time() - pipeline_start
        logger.exception(
            f"[PIPELINE] UNHANDLED EXCEPTION | "
            f"user={user_id} | elapsed={elapsed:.1f}s | "
            f"error={e}"
        )
        events.error("pipeline", type(e).__name__, str(e))
        events.pipeline_end(user_id, elapsed, False, 0, 0)

        try:
            await status_msg.edit_text(
                f"❌ Pipeline crashed:\n"
                f"`{str(e)[:300]}`\n\n"
                f"Check /logs for details.",
                parse_mode="Markdown"
            )
        except Exception:
            pass

    finally:
        try:
            if os.path.exists(input_path):
                os.remove(input_path)
                logger.info(f"[PIPELINE] Cleaned input file: {input_path}")
        except Exception as e:
            logger.warning(f"[PIPELINE] Could not clean input: {e}")


# ─────────────────────────────────────────────────────────────────────────────
# Single Segment
# ─────────────────────────────────────────────────────────────────────────────

async def process_single_segment(
    account: dict,
    segment_path: str,
    segment_index: int,
    stagger_delay: float,
    total_segments: int,
    user_id: int
) -> Optional[str]:

    account_name = account["name"]
    seg_start = time.time()
    success = False
    output_path = None

    logger.info(
        f"[SEGMENT-{segment_index}] Init | "
        f"account={account_name} | "
        f"stagger={stagger_delay}s | "
        f"file={segment_path}"
    )

    try:
        if stagger_delay > 0:
            logger.debug(
                f"[SEGMENT-{segment_index}] Stagger wait {stagger_delay}s"
            )
            await asyncio.sleep(stagger_delay)

        # Validate file
        if not os.path.exists(segment_path):
            logger.error(
                f"[SEGMENT-{segment_index}] File missing | path={segment_path}"
            )
            events.error(
                f"segment_{segment_index}", "FileMissing",
                segment_path, account_name
            )
            return None

        seg_size = os.path.getsize(segment_path)
        logger.info(
            f"[SEGMENT-{segment_index}] File OK | "
            f"size={seg_size/1024:.1f}KB"
        )

        if seg_size < 1024:
            logger.error(
                f"[SEGMENT-{segment_index}] File too small | "
                f"size={seg_size} bytes"
            )
            return None

        events.segment_start(segment_index, account_name, segment_path)

        logger.info(
            f"[SEGMENT-{segment_index}] Launching ComfyUIBot | "
            f"account={account_name}"
        )

        bot = ComfyUIBot(
            account_config=account,
            workflow_path=str(WORKFLOW_FILE),
            input_video=segment_path,
            segment_index=segment_index
        )

        with Timer(f"segment {segment_index} full processing", logger):
            output_path = await bot.run()

        if output_path and os.path.exists(output_path):
            out_size = os.path.getsize(output_path)
            if out_size > 1024:
                success = True
                logger.info(
                    f"[SEGMENT-{segment_index}] ✅ SUCCESS | "
                    f"account={account_name} | "
                    f"output={output_path} | "
                    f"size={out_size/1024/1024:.2f}MB"
                )
            else:
                logger.error(
                    f"[SEGMENT-{segment_index}] Output too small | "
                    f"size={out_size} bytes"
                )
                output_path = None
        else:
            logger.error(
                f"[SEGMENT-{segment_index}] No output | "
                f"returned={output_path}"
            )

    except asyncio.CancelledError:
        logger.warning(
            f"[SEGMENT-{segment_index}] CANCELLED | account={account_name}"
        )
        raise

    except Exception as e:
        logger.exception(
            f"[SEGMENT-{segment_index}] EXCEPTION | "
            f"account={account_name} | "
            f"type={type(e).__name__} | error={e}"
        )
        events.error(
            f"segment_{segment_index}",
            type(e).__name__, str(e),
            account_name
        )

    finally:
        elapsed = time.time() - seg_start
        events.segment_end(segment_index, account_name, success, elapsed)

        logger.info(
            f"[SEGMENT-{segment_index}] Releasing account | "
            f"account={account_name} | "
            f"success={success} | elapsed={elapsed:.1f}s"
        )

        await account_manager.release_account(
            account_name=account_name,
            success=success,
            processing_time=elapsed
        )

    return output_path if success else None


# ─────────────────────────────────────────────────────────────────────────────
# Entry Point
# ─────────────────────────────────────────────────────────────────────────────

def main():
    logger.info("Creating required directories...")
    for d in [TEMP_DIR, Path("profiles"), Path("debug"), Path("workflows"), Path("logs")]:
        d.mkdir(exist_ok=True)

    if not WORKFLOW_FILE.exists():
        logger.error(f"Workflow file NOT FOUND: {WORKFLOW_FILE}")
        return

    summary = account_manager.get_pool_summary()
    logger.info(
        f"Bot initializing | "
        f"accounts={summary['healthy']}/{summary['total']} healthy | "
        f"strategy={summary['strategy']}"
    )

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("status", status_command))
    app.add_handler(CommandHandler("logs", logs_command))
    app.add_handler(MessageHandler(
        filters.VIDEO | filters.Document.VIDEO, handle_video
    ))
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, handle_link
    ))

    logger.info("Bot polling started. Press Ctrl+C to stop.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()