# browser_bot.py
# Browser automation for ComfyUI Cloud using Playwright
# Works with saved login sessions (no password needed)

import asyncio
import os
import json
import time
import glob
import sys
import base64
from dataclasses import dataclass
from typing import Optional, List
from playwright.async_api import (
    async_playwright,
    Page,
    BrowserContext,
    Playwright,
    Download,
    Frame
)

# Added Logging Setup
from logger_setup import get_logger, events, Timer
logger = get_logger(__name__)

# ── Resolve paths relative to THIS script's directory ──
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


# ══════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════

SELECTORS = {
    "launch_buttons": [
        'button:has-text("Launch Cloud")',
        'a:has-text("Launch Cloud")',
    ],
    "comfyui_ready": [
        'button:has-text("Run")',
        'canvas',
        '.comfy-menu',
    ],
    "queue_buttons": [
        'button:has-text("Run")',
        '#run-button',
    ],
    "gpu_selectors": [
        'button:has-text("Start Machine")',
    ],
}


@dataclass
class ProcessingResult:
    segment_index: int
    account_name: str
    output_path: Optional[str] = None
    success: bool = False
    error: Optional[str] = None
    duration_seconds: float = 0


# ══════════════════════════════════════════════════════════
# TIMEOUT HELPER
# ══════════════════════════════════════════════════════════

async def safe_evaluate(target, js_code, arg=None, timeout=30, fallback=None):
    """Run evaluate() with a timeout to prevent hanging."""
    try:
        if arg is not None:
            coro = target.evaluate(js_code, arg)
        else:
            coro = target.evaluate(js_code)
        return await asyncio.wait_for(coro, timeout=timeout)
    except asyncio.TimeoutError:
        return fallback
    except Exception:
        return fallback


# ══════════════════════════════════════════════════════════
# MAIN BOT CLASS
# ══════════════════════════════════════════════════════════

class ComfyUIBot:

    def __init__(self, account: dict, config: dict):
        self.account = account
        self.config = config
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self.comfy_frame: Optional[Frame] = None
        self.download_dir = ""
        self.name = account["name"]
        self.current_prompt_id: Optional[str] = None
        self.queue_timestamp: float = 0

    def log(self, msg: str):
        print(f"[{self.name}] {msg}")

    # ──────────────────────────────────────
    # STEP 1: LAUNCH BROWSER
    # ──────────────────────────────────────

    async def launch_browser(self, playwright: Playwright):
        logger.info(
            f"[BROWSER:{self.name}] Launching browser | "
            f"profile={self.account.get('profile_dir', 'unknown')} | "
            f"headless={self.config.get('headless', False)}"
        )
        try:
            with Timer(f"launch_browser [{self.name}]", logger):
                profile_dir = os.path.abspath(self.account["profile_dir"])
                self.download_dir = os.path.abspath(f"temp/downloads/{self.name}")
                os.makedirs(self.download_dir, exist_ok=True)
                os.makedirs(profile_dir, exist_ok=True)

                self.context = await playwright.chromium.launch_persistent_context(
                    user_data_dir=profile_dir,
                    headless=self.config.get("headless", False),
                    viewport={"width": 1400, "height": 900},
                    accept_downloads=True,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        "--disable-gpu",
                        "--disable-extensions",
                    ],
                    ignore_default_args=["--enable-automation"],
                    slow_mo=100,
                )

                if self.context.pages:
                    self.page = self.context.pages[0]
                else:
                    self.page = await self.context.new_page()

                self.page.set_default_timeout(
                    self.config.get("default_timeout", 30) * 1000
                )
                self.log("✅ Browser launched with saved session")

            logger.info(f"[BROWSER:{self.name}] Browser launched OK")
            events.browser_step(self.name, "launch_browser", "OK")
        except Exception as e:
            logger.exception(
                f"[BROWSER:{self.name}] Launch FAILED | error={e}"
            )
            events.browser_step(self.name, "launch_browser", "FAIL", str(e))
            raise

    # ──────────────────────────────────────
    # STEP 2: NAVIGATE TO CLOUD
    # ──────────────────────────────────────

    async def navigate_to_cloud(self):
        url = self.account.get("launch_url", self.account["cloud_url"])
        logger.info(f"[BROWSER:{self.name}] Navigating to {url}")
        try:
            with Timer(f"navigate [{self.name}]", logger):
                self.log(f"Navigating to {url}")
                await self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
                await asyncio.sleep(5)
                self.log(f"✅ Page loaded: {self.page.url}")
            
            logger.info(f"[BROWSER:{self.name}] Navigation OK")
            events.browser_step(self.name, "navigate_to_cloud", "OK")
        except Exception as e:
            logger.exception(f"[BROWSER:{self.name}] Navigate FAILED | error={e}")
            events.browser_step(self.name, "navigate_to_cloud", "FAIL", str(e))
            raise

    # ──────────────────────────────────────
    # STEP 3: CLICK LAUNCH CLOUD
    # ──────────────────────────────────────

    async def click_launch_cloud(self):
        logger.info(f"[BROWSER:{self.name}] Clicking launch cloud...")
        try:
            with Timer(f"click_launch [{self.name}]", logger):
                result = await self._click_launch_cloud_core()
            
            logger.info(f"[BROWSER:{self.name}] Click launch OK")
            events.browser_step(self.name, "click_launch_cloud", "OK")
            return result
        except Exception as e:
            logger.exception(f"[BROWSER:{self.name}] Click launch FAILED | error={e}")
            events.browser_step(self.name, "click_launch_cloud", "FAIL", str(e))
            raise

    async def _click_launch_cloud_core(self):
        self.log("Looking for Launch button...")

        for selector in SELECTORS["launch_buttons"]:
            try:
                button = self.page.locator(selector).first
                if await button.is_visible(timeout=2000):
                    if await button.is_disabled():
                        continue
                    await button.scroll_into_view_if_needed()
                    await asyncio.sleep(0.5)
                    await button.click()
                    self.log(f"✅ Clicked: {selector}")
                    await asyncio.sleep(3)
                    return True
            except Exception:
                continue

        for selector in SELECTORS["gpu_selectors"]:
            try:
                btn = self.page.locator(selector).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    await asyncio.sleep(2)
                    for launch_sel in SELECTORS["launch_buttons"]:
                        try:
                            launch_btn = self.page.locator(launch_sel).first
                            if await launch_btn.is_visible(timeout=2000):
                                await launch_btn.click()
                                await asyncio.sleep(3)
                                return True
                        except Exception:
                            continue
            except Exception:
                continue

        self.log("⚠️ No Launch button found — assuming already on canvas.")
        return True

    # ──────────────────────────────────────
    # STEP 4: WAIT FOR COMFYUI TO LOAD
    # ──────────────────────────────────────

    async def wait_for_comfyui_load(self):
        logger.info(f"[BROWSER:{self.name}] Waiting for ComfyUI to load...")
        try:
            with Timer(f"load_comfyui [{self.name}]", logger):
                result = await self._wait_for_comfyui_load_core()
                
            logger.info(f"[BROWSER:{self.name}] ComfyUI loaded OK")
            events.browser_step(self.name, "wait_for_comfyui_load", "OK")
            return result
        except Exception as e:
            logger.exception(f"[BROWSER:{self.name}] ComfyUI load FAILED | error={e}")
            events.browser_step(self.name, "wait_for_comfyui_load", "FAIL", str(e))
            raise

    async def _wait_for_comfyui_load_core(self):
        timeout = self.config.get("comfyui_load_timeout", 180)
        self.log(f"Waiting for ComfyUI to load (max {timeout}s)...")
        start_time = time.time()

        while time.time() - start_time < timeout:
            found = await self._check_comfyui_ready(self.page)
            if found:
                self.comfy_frame = None
                self.log("✅ ComfyUI loaded on main page!")
                await asyncio.sleep(3)
                return True

            for frame in self.page.frames:
                if frame == self.page.main_frame:
                    continue
                try:
                    found = await self._check_comfyui_ready(frame)
                    if found:
                        self.comfy_frame = frame
                        self.log("✅ ComfyUI loaded inside iframe!")
                        await asyncio.sleep(3)
                        return True
                except Exception:
                    continue

            elapsed = int(time.time() - start_time)
            if elapsed % 10 == 0:
                self.log(f"⏳ Still loading... ({elapsed}s)")
            await asyncio.sleep(3)

        await self._save_debug_screenshot("load_timeout")
        raise Exception(f"ComfyUI did not load within {timeout}s.")

    async def _check_comfyui_ready(self, target) -> bool:
        for selector in SELECTORS["comfyui_ready"]:
            try:
                el = target.locator(selector).first
                if await el.is_visible(timeout=1000):
                    return True
            except Exception:
                continue
        return False

    def _get_target(self):
        if self.comfy_frame:
            return self.comfy_frame
        return self.page

    # ──────────────────────────────────────
    # STEP 5: LOAD WORKFLOW
    # ──────────────────────────────────────

    async def load_workflow(self, workflow_path: str):
        logger.info(f"[BROWSER:{self.name}] Loading workflow | path={workflow_path}")
        try:
            with Timer(f"load_workflow [{self.name}]", logger):
                self.log(f"Loading workflow: {workflow_path}")
                target = self._get_target()
                abs_path = os.path.abspath(workflow_path)

                await target.evaluate("""
                    () => {
                        let input = document.getElementById('__workflow_input__');
                        if (!input) {
                            input = document.createElement('input');
                            input.type = 'file';
                            input.id = '__workflow_input__';
                            input.accept = '.json';
                            input.style.display = 'none';
                            document.body.appendChild(input);
                        }
                    }
                """)

                file_input = target.locator('#__workflow_input__')
                await file_input.set_input_files(abs_path)

                await target.evaluate("""
                    async () => {
                        const input = document.getElementById('__workflow_input__');
                        const file = input.files[0];
                        if (!file) return;
                        const text = await file.text();
                        const workflow = JSON.parse(text);

                        if (window.app && window.app.loadGraphData) {
                            window.app.loadGraphData(workflow);
                        } else if (typeof app !== 'undefined' && app.loadGraphData) {
                            app.loadGraphData(workflow);
                        } else if (window.graph) {
                            window.graph.configure(workflow);
                        }
                    }
                """)

                await target.evaluate("""
                    () => {
                        const input = document.getElementById('__workflow_input__');
                        if (input) input.remove();
                    }
                """)

                self.log("✅ Workflow loaded")
                await asyncio.sleep(2)
                
            logger.info(f"[BROWSER:{self.name}] Load workflow OK")
            events.browser_step(self.name, "load_workflow", "OK")
        except Exception as e:
            logger.exception(f"[BROWSER:{self.name}] Load workflow FAILED | error={e}")
            events.browser_step(self.name, "load_workflow", "FAIL", str(e))
            raise

    # ──────────────────────────────────────
    # STEP 6: UPLOAD VIDEO
    # ──────────────────────────────────────

    async def upload_video(self, video_path: str):
        logger.info(
            f"[BROWSER:{self.name}] Uploading video | "
            f"file={video_path} | "
            f"size={os.path.getsize(video_path)/1024/1024:.2f}MB"
        )
        try:
            with Timer(f"upload [{self.name}]", logger):
                abs_path = os.path.abspath(video_path)
                filename = os.path.basename(video_path)
                file_size_mb = os.path.getsize(abs_path) / (1024 * 1024)

                self.log(f"📤 Uploading: {filename} ({file_size_mb:.1f}MB)")
                target = self._get_target()

                self.log("⏳ Waiting for ComfyUI app to initialize...")
                for i in range(30):
                    app_ready = await safe_evaluate(target, """
                        () => {
                            const _app = window.app || (typeof app !== 'undefined' ? app : null);
                            return !!(_app && _app.graph && _app.graph._nodes && _app.graph._nodes.length > 0);
                        }
                    """, timeout=5, fallback=False)
                    if app_ready:
                        self.log("✅ ComfyUI app is ready")
                        break
                    if i > 0 and i % 5 == 0:
                        self.log(f"  ⏳ Still waiting for app... ({i*2}s)")
                    await asyncio.sleep(2)

                success = await self._upload_via_file_chooser(abs_path, target)
                if not success:
                    raise Exception(f"Failed to upload {filename}")

            logger.info(f"[BROWSER:{self.name}] Upload SUCCESS")
            events.browser_step(self.name, "upload_video", "OK")
        except Exception as e:
            logger.exception(
                f"[BROWSER:{self.name}] Upload FAILED | error={e}"
            )
            events.browser_step(self.name, "upload_video", "FAIL", str(e))
            raise

    async def _upload_via_file_chooser(self, video_path: str, target) -> bool:
        self.log("🖱️ Using file chooser to upload...")

        upload_state = {'done': False, 'response_url': '', 'status': 0}

        def on_response(response):
            try:
                url = response.url.lower()
                method = response.request.method.upper()
                if method == 'POST' and 'upload' in url and response.status == 200:
                    upload_state['done'] = True
                    upload_state['response_url'] = response.url
                    upload_state['status'] = response.status
            except Exception:
                pass

        self.page.on('response', on_response)

        try:
            try:
                async with self.page.expect_file_chooser(timeout=15000) as fc_info:
                    trigger_result = await target.evaluate("""
                        () => {
                            const _app = window.app || (typeof app !== 'undefined' ? app : null);
                            if (!_app || !_app.graph) return 'no_app';
                            const nodes = _app.graph._nodes || [];
                            const videoTypes = [
                                'VHS_LoadVideo', 'LoadVideo',
                                'VHS_LoadVideoUpload', 'LoadVideoUpload'
                            ];
                            for (const node of nodes) {
                                if (videoTypes.includes(node.type)) {
                                    for (const w of (node.widgets || [])) {
                                        if (w.type === 'button' && typeof w.callback === 'function') {
                                            const name = (w.name || '').toLowerCase();
                                            if (name.includes('upload') || name.includes('choose')) {
                                                try { w.callback(w, null, node); } catch(e) {
                                                    try { w.callback(); } catch(e2) {}
                                                }
                                                return 'ok:' + w.name + '@' + node.type;
                                            }
                                        }
                                    }
                                }
                            }
                            return 'no_upload_widget';
                        }
                    """)
                    self.log(f"  Trigger: {trigger_result}")

                file_chooser = await fc_info.value
                await file_chooser.set_files(video_path)
                self.log("📎 File selected in chooser")

            except Exception as e:
                self.log(f"❌ File chooser failed: {e}")
                await self._save_debug_screenshot("file_chooser_failed")
                return False

            filename = os.path.basename(video_path)
            file_size_mb = os.path.getsize(video_path) / (1024 * 1024)

            self.log(f"⏳ Waiting for {filename} ({file_size_mb:.1f}MB) to upload...")
            self.log(f"   This takes 2-3 minutes.")

            max_wait = 420
            start = time.time()

            while time.time() - start < max_wait:
                if upload_state['done']:
                    elapsed = int(time.time() - start)
                    self.log(f"✅ Upload CONFIRMED by server! ({elapsed}s)")
                    await asyncio.sleep(3)
                    widget_val = await self._get_video_widget_value(target)
                    self.log(f"   Widget value: {widget_val}")
                    return True

                elapsed = int(time.time() - start)
                if elapsed > 0 and elapsed % 20 == 0:
                    self.log(f"  ⏳ Still uploading... ({elapsed // 60}m {elapsed % 60}s)")
                await asyncio.sleep(3)

            self.log(f"❌ Upload timed out after {int(time.time() - start)}s")
            await self._save_debug_screenshot("upload_timeout")
            return False

        finally:
            self.page.remove_listener('response', on_response)

    async def _get_video_widget_value(self, target) -> str:
        return await safe_evaluate(target, """
            () => {
                const _app = window.app || (typeof app !== 'undefined' ? app : null);
                if (!_app || !_app.graph) return null;
                const nodes = _app.graph._nodes || [];
                const videoTypes = ['LoadVideo','VHS_LoadVideo','LoadVideoUpload','VHS_LoadVideoUpload'];
                for (const node of nodes) {
                    if (videoTypes.includes(node.type)) {
                        for (const w of (node.widgets || [])) {
                            const n = (w.name || '').toLowerCase();
                            if (n === 'video' || n === 'image' || n === 'filename' || n === 'file') {
                                return String(w.value || '');
                            }
                        }
                    }
                }
                return null;
            }
        """, timeout=10, fallback=None)

    # ══════════════════════════════════════
    # STEP 6.5: CLEAR OLD OUTPUTS FROM DOM
    # ══════════════════════════════════════

    async def _clear_old_outputs_from_dom(self, target):
        self.log("  🧹 Clearing old output elements from DOM...")

        result = await safe_evaluate(target, """
            () => {
                let removed = 0;
                
                // Remove all video elements with output/view URLs
                document.querySelectorAll('video[src]').forEach(v => {
                    const src = v.src || '';
                    if (src.includes('output') || src.includes('/view') || src.includes('/api/view')) {
                        v.removeAttribute('src');
                        v.load();  // Force stop loading
                        removed++;
                    }
                });
                
                // Remove all output image elements  
                document.querySelectorAll('img[src]').forEach(img => {
                    const src = img.src || '';
                    if (src.includes('output') || src.includes('/view') || src.includes('/api/view')) {
                        img.removeAttribute('src');
                        removed++;
                    }
                });
                
                // Also remove any video preview containers (VHS nodes)
                document.querySelectorAll('[class*="videopreview"], [class*="video-preview"]').forEach(el => {
                    const videos = el.querySelectorAll('video');
                    videos.forEach(v => {
                        v.removeAttribute('src');
                        v.load();
                        removed++;
                    });
                });
                
                return { removed: removed };
            }
        """, timeout=10, fallback={"removed": 0})

        self.log(f"  🧹 Removed {result.get('removed', 0)} old output elements")

    # ──────────────────────────────────────
    # STEP 7: CLICK QUEUE PROMPT
    # ──────────────────────────────────────

    async def click_queue_prompt(self):
        logger.info(f"[BROWSER:{self.name}] Queuing workflow...")
        try:
            with Timer(f"queue_prompt [{self.name}]", logger):
                result = await self._click_queue_prompt_core()
                
            logger.info(f"[BROWSER:{self.name}] Queue OK")
            events.browser_step(self.name, "click_queue_prompt", "OK")
            return result
        except Exception as e:
            logger.exception(f"[BROWSER:{self.name}] Queue FAILED | error={e}")
            events.browser_step(self.name, "click_queue_prompt", "FAIL", str(e))
            raise

    async def _click_queue_prompt_core(self):
        """
        Queue the workflow using multiple methods with timeouts.
        Now clears old DOM outputs before queueing.
        """
        self.log("🚀 Queuing workflow...")
        target = self._get_target()
        self.queue_timestamp = time.time()

        self.log("  ⏳ Giving ComfyUI 5s to finalize upload state...")
        await asyncio.sleep(5)

        # Verify video widget
        widget_val = await self._get_video_widget_value(target)
        self.log(f"  📋 Video widget value: {widget_val}")
        if not widget_val or widget_val in ['', 'none', 'undefined']:
            self.log("  ⚠️ Video widget is empty!")

        # ═══ FIX: Clear old outputs from DOM ═══
        await self._clear_old_outputs_from_dom(target)

        # Clear history (with timeout — may fail on cloud, that's OK)
        await self._clear_old_history_safe(target)

        await self._save_debug_screenshot("pre_queue")

        # ═══ METHOD 1: JS app.queuePrompt() — 20s timeout ═══
        self.log("  🔧 Method 1: JS app.queuePrompt()...")

        queue_result = await safe_evaluate(target, """
            async () => {
                const _app = window.app || (typeof app !== 'undefined' ? app : null);
                if (!_app) return { success: false, error: 'no app' };
                if (!_app.graph) return { success: false, error: 'no graph' };
                if (typeof _app.queuePrompt === 'function') {
                    try {
                        const result = await _app.queuePrompt(0);
                        let promptId = null;
                        if (result && result.prompt_id) promptId = result.prompt_id;
                        else if (result && result.response && result.response.prompt_id)
                            promptId = result.response.prompt_id;
                        return {
                            success: true,
                            method: 'app.queuePrompt(0)',
                            prompt_id: promptId,
                            result_keys: result ? Object.keys(result) : []
                        };
                    } catch(e) {
                        return { success: false, error: 'queuePrompt: ' + e.message };
                    }
                }
                return { success: false, error: 'no queuePrompt function' };
            }
        """, timeout=20, fallback={"success": False, "error": "TIMEOUT after 20s"})

        self.log(f"  Method 1 result: {json.dumps(queue_result)}")

        if queue_result and queue_result.get('success'):
            if queue_result.get('prompt_id'):
                self.current_prompt_id = queue_result['prompt_id']
                self.log(f"  📌 prompt_id: {self.current_prompt_id}")
            self.log(f"✅ Queued via: {queue_result['method']}")
            await asyncio.sleep(3)
            await self._check_post_queue_errors_safe(target)
            await self._handle_run_dialogs()
            return True

        # ═══ METHOD 2: JS api.queuePrompt — 20s timeout ═══
        self.log("  🔧 Method 2: JS api.queuePrompt()...")

        queue_result2 = await safe_evaluate(target, """
            async () => {
                const _app = window.app || (typeof app !== 'undefined' ? app : null);
                if (!_app || !_app.api || typeof _app.api.queuePrompt !== 'function')
                    return { success: false, error: 'no api.queuePrompt' };
                try {
                    const p = _app.graph.serialize();
                    const result = await _app.api.queuePrompt(0, {
                        output: p.output, workflow: p
                    });
                    let promptId = null;
                    if (result && result.prompt_id) promptId = result.prompt_id;
                    return { success: true, method: 'api.queuePrompt', prompt_id: promptId };
                } catch(e) {
                    return { success: false, error: 'api.queuePrompt: ' + e.message };
                }
            }
        """, timeout=20, fallback={"success": False, "error": "TIMEOUT after 20s"})

        self.log(f"  Method 2 result: {json.dumps(queue_result2)}")

        if queue_result2 and queue_result2.get('success'):
            if queue_result2.get('prompt_id'):
                self.current_prompt_id = queue_result2['prompt_id']
            self.log(f"✅ Queued via: {queue_result2['method']}")
            await asyncio.sleep(3)
            await self._handle_run_dialogs()
            return True

        # ═══ METHOD 3: Button click ═══
        self.log("  🔧 Method 3: Button click...")

        prompt_id_from_network = {'value': None}

        async def try_extract_pid(response):
            try:
                body = await response.json()
                if isinstance(body, dict) and 'prompt_id' in body:
                    prompt_id_from_network['value'] = body['prompt_id']
                    self.log(f"  🌐 Network prompt_id: {body['prompt_id']}")
            except Exception:
                pass

        def on_response(response):
            try:
                url = response.url.lower()
                method = response.request.method.upper()
                if method == 'POST' and ('prompt' in url or 'queue' in url):
                    if response.status == 200:
                        asyncio.create_task(try_extract_pid(response))
            except Exception:
                pass

        self.page.on('response', on_response)

        button_clicked = False
        try:
            for selector in SELECTORS["queue_buttons"]:
                try:
                    btn = self.page.locator(selector).first
                    if await btn.is_visible(timeout=3000):
                        await btn.click(force=True)
                        self.log(f"  ✅ Clicked: {selector}")
                        button_clicked = True
                        await asyncio.sleep(5)
                        if prompt_id_from_network['value']:
                            self.current_prompt_id = prompt_id_from_network['value']
                        await self._handle_run_dialogs()
                        break
                except Exception as e:
                    self.log(f"  {selector} failed: {e}")
        finally:
            self.page.remove_listener('response', on_response)

        if button_clicked:
            return True

        # ═══ METHOD 4: React-aware click ═══
        self.log("  🔧 Method 4: React-aware click...")

        react_result = await safe_evaluate(self.page, """
            () => {
                const buttons = Array.from(document.querySelectorAll('button'));
                for (const btn of buttons) {
                    const text = btn.innerText.toLowerCase().trim();
                    if (text.includes('run') || text === 'queue' || text === 'queue prompt') {
                        const propsKey = Object.keys(btn).find(k => k.startsWith('__reactProps$'));
                        if (propsKey && btn[propsKey] && btn[propsKey].onClick) {
                            btn[propsKey].onClick(new MouseEvent('click', {bubbles: true}));
                            return {clicked: true, method: 'reactProps'};
                        }
                        ['pointerdown','mousedown','pointerup','mouseup','click'].forEach(type => {
                            const Ctor = type.startsWith('pointer') ? PointerEvent : MouseEvent;
                            btn.dispatchEvent(new Ctor(type, {bubbles:true, cancelable:true}));
                        });
                        return {clicked: true, method: 'syntheticEvents'};
                    }
                }
                return {clicked: false};
            }
        """, timeout=10, fallback={"clicked": False})

        if react_result and react_result.get('clicked'):
            await asyncio.sleep(5)
            await self._handle_run_dialogs()
            return True

        # ═══ METHOD 5: Keyboard ═══
        self.log("  🔧 Method 5: Ctrl+Enter...")
        await self.page.keyboard.press("Control+Enter")
        await asyncio.sleep(3)
        await self._handle_run_dialogs()
        return True

    async def _clear_old_history_safe(self, target):
        self.log("  🧹 Clearing old history (max 10s)...")
        result = await safe_evaluate(target, """
            async () => {
                try {
                    const resp = await fetch('/history', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({clear: true})
                    });
                    if (resp.ok) return {cleared: true};
                    return {cleared: false, error: 'not ok'};
                } catch(e) {
                    return {cleared: false, error: e.message};
                }
            }
        """, timeout=10, fallback={"cleared": False, "error": "TIMEOUT"})
        self.log(f"  History: {result}")

    async def _handle_run_dialogs(self):
        await asyncio.sleep(1)
        dialog_selectors = [
            'button:has-text("Confirm")',
            'button:has-text("OK")',
            'button:has-text("Start")',
            'button:has-text("Yes")',
            'button:has-text("Continue")',
            'button:has-text("Run on Cloud")',
            'button:has-text("Submit")',
            'button:has-text("Execute")',
            '[class*="dialog"] button',
            '[class*="modal"] button',
            '[role="dialog"] button',
        ]
        for selector in dialog_selectors:
            try:
                elements = self.page.locator(selector)
                count = await elements.count()
                for i in range(count):
                    el = elements.nth(i)
                    if await el.is_visible(timeout=500):
                        text = (await el.text_content() or "").strip()
                        if text.lower() in ['cancel', 'close', 'no', 'dismiss']:
                            continue
                        self.log(f"  📋 Dialog button: '{text}' → clicking")
                        await el.click()
                        await asyncio.sleep(1)
                        return True
            except Exception:
                continue
        self.log("  No confirmation dialog detected")
        return False

    async def _check_post_queue_errors_safe(self, target):
        await asyncio.sleep(1)
        errors = await safe_evaluate(self.page, """
            () => {
                const msgs = [];
                document.querySelectorAll(
                    '.p-toast-message, .p-toast, [class*="toast"], [role="alert"]'
                ).forEach(el => {
                    const text = el.textContent.trim();
                    if (text) msgs.push(text.substring(0, 200));
                });
                document.querySelectorAll('.error, [class*="error"]').forEach(el => {
                    const text = el.textContent.trim();
                    if (text && text.length > 5 && text.length < 300) msgs.push(text);
                });
                return msgs;
            }
        """, timeout=5, fallback=[])
        if errors:
            self.log(f"  ⚠️ Post-queue messages: {errors}")
        else:
            self.log("  ✅ No errors after queueing")

    # ──────────────────────────────────────
    # STEP 8: WAIT FOR PROCESSING
    # ══════════════════════════════════════

    async def wait_for_processing(self) -> bool:
        logger.info(
            f"[BROWSER:{self.name}] Waiting for processing to complete..."
        )
        try:
            with Timer(f"processing wait [{self.name}]", logger):
                result = await self._wait_for_processing_core()
                
            if result:
                logger.info(f"[BROWSER:{self.name}] Processing complete")
                events.browser_step(self.name, "wait_for_processing", "OK")
            else:
                logger.warning(f"[BROWSER:{self.name}] Processing returned False")
                events.browser_step(self.name, "wait_for_processing", "FAIL", "Returned False")
                
            return result
        except Exception as e:
            logger.exception(
                f"[BROWSER:{self.name}] Processing wait FAILED | error={e}"
            )
            events.browser_step(
                self.name, "wait_for_processing", "FAIL", str(e)
            )
            raise

    async def _wait_for_processing_core(self) -> bool:
        timeout = self.config.get("processing_timeout", 900)
        self.log(f"⏳ Waiting for processing (max {timeout}s)...")

        target = self._get_target()
        start = time.time()

        # ═══ FIX: Record outputs AFTER clearing DOM ═══
        pre_outputs = await self._get_output_urls(target)
        self.log(f"📋 Pre-existing outputs (after clear): {len(pre_outputs)}")

        # ═══ FIX: Use network monitor as PRIMARY signal ═══
        execution_state = {
            'started': False,
            'completed': False,
            'progress_seen': False,
            'progress_data': None,
            'execution_complete_url': None,
        }

        def on_response(response):
            try:
                url = response.url.lower()
                if 'executing' in url or 'progress' in url:
                    execution_state['started'] = True
                    execution_state['progress_seen'] = True
                if 'executed' in url:
                    execution_state['completed'] = True
                    execution_state['execution_complete_url'] = response.url
                if ('prompt' in url and
                    response.request.method == 'POST' and
                    response.status == 200):
                    execution_state['started'] = True
            except Exception:
                pass

        self.page.on('response', on_response)

        try:
            # Phase 1: Wait for processing to START (max 90s)
            self.log("⏳ Phase 1: Waiting for execution to start...")
            ever_started = False
            phase1_timeout = min(timeout, 90)

            while time.time() - start < phase1_timeout:
                status = await self._get_processing_status_safe(target)

                if (status.get('status') == 'running' or
                    status.get('progress') or
                    status.get('has_spinner') or
                    execution_state['started'] or
                    execution_state['progress_seen']):
                    self.log("🚀 Processing started!")
                    ever_started = True
                    break

                if status.get('error'):
                    self.log(f"❌ Execution error: {status['error']}")
                    await self._save_debug_screenshot("execution_error")
                    return False

                elapsed = int(time.time() - start)
                if elapsed > 0 and elapsed % 10 == 0:
                    self.log(f"  ⏳ Waiting for start... ({elapsed}s) "
                             f"[status={status.get('status')}]")
                await asyncio.sleep(3)

            if not ever_started:
                self.log("⚠️ Never detected 'running' — will check for outputs...")
                await self._save_debug_screenshot("never_started")

            # Phase 2: Wait for completion
            self.log("⏳ Phase 2: Waiting for completion...")
            last_progress = ""

            while time.time() - start < timeout:
                status = await self._get_processing_status_safe(target)
                elapsed = int(time.time() - start)

                if status.get('error'):
                    self.log(f"❌ Error: {status['error']}")
                    return False

                if (status.get('status') == 'running' or
                    status.get('has_spinner') or
                    status.get('progress')):
                    ever_started = True

                # ═══ FIX: Get NEW outputs by comparing URLs ═══
                current_outputs = await self._get_output_urls(target)
                new_outputs = [u for u in current_outputs if u not in pre_outputs]

                # ═══ COMPLETION CHECK 1: running → idle ═══
                if (ever_started and
                    status.get('status') == 'idle' and
                    not status.get('has_spinner') and
                    elapsed > 60):
                    self.log(f"✅ Complete! (running→idle) ({elapsed}s)")
                    await asyncio.sleep(3)
                    return True

                # ═══ COMPLETION CHECK 2: New output appeared ═══
                if len(new_outputs) > 0 and elapsed > 60:
                    self.log(f"✅ New output detected! ({elapsed}s)")
                    self.log(f"   New URLs: {len(new_outputs)}")
                    for u in new_outputs:
                        self.log(f"   → {u[:100]}")
                    await asyncio.sleep(5)
                    return True

                # ═══ COMPLETION CHECK 3: Network detected completion ═══
                if execution_state.get('completed') and elapsed > 30:
                    self.log(f"✅ Completed (network)! ({elapsed}s)")
                    await asyncio.sleep(3)
                    return True

                # Progress logging
                progress_str = str(status.get('progress', ''))
                if (progress_str and
                    progress_str not in ['', 'None'] and
                    progress_str != last_progress):
                    self.log(f"  ⏳ Progress: {progress_str} ({elapsed}s)")
                    last_progress = progress_str
                elif elapsed % 30 == 0 and elapsed > 0:
                    self.log(f"  ⏳ Processing... ({elapsed}s) "
                             f"[started={ever_started}, "
                             f"outputs={len(current_outputs)}, "
                             f"new={len(new_outputs)}]")

                await asyncio.sleep(5)

            self.log(f"❌ Timeout after {timeout}s (started={ever_started})")
            await self._save_debug_screenshot("processing_timeout")
            return False

        finally:
            self.page.remove_listener('response', on_response)

    async def _get_output_urls(self, target) -> list:
        result = await safe_evaluate(target, """
            () => {
                const urls = [];
                document.querySelectorAll('video[src]').forEach(v => {
                    if (v.src) urls.push(v.src);
                });
                document.querySelectorAll('img[src]').forEach(img => {
                    const src = img.src || '';
                    if (src.includes('output') || src.includes('/view') || src.includes('/api/view')) {
                        urls.push(src);
                    }
                });
                return urls;
            }
        """, timeout=5, fallback=[])
        
        normalized = []
        for url in (result or []):
            base = url.split('&timestamp=')[0]
            base = base.split('?timestamp=')[0]
            normalized.append(base)
        
        return normalized

    async def _get_processing_status_safe(self, target) -> dict:
        result = await safe_evaluate(target, """
            () => {
                const _app = window.app || (typeof app !== 'undefined' ? app : null);

                const progEl = document.querySelector(
                    '.comfy-progress, .progress, [role="progressbar"], [class*="progress"]'
                );
                let progress = null;
                if (progEl && progEl.offsetParent !== null) {
                    progress = progEl.style.width ||
                               progEl.getAttribute('aria-valuenow') ||
                               progEl.textContent || 'visible';
                }

                const hasSpinner = !!document.querySelector(
                    '.loading, .spinner, [class*="loading"], [class*="spinner"], ' +
                    '[class*="executing"], [class*="running"]'
                );

                if (!_app || !_app.graph) {
                    return {
                        status: (progress || hasSpinner) ? 'running' : 'unknown',
                        progress: progress,
                        app_available: false,
                        has_spinner: hasSpinner
                    };
                }

                const running = _app.runningNodeId || null;
                let error = null;
                if (_app.lastExecutionError) {
                    error = _app.lastExecutionError.message ||
                            JSON.stringify(_app.lastExecutionError).substring(0, 200);
                }

                let nodeExecuting = false;
                const nodes = _app.graph._nodes || [];
                for (const node of nodes) {
                    if (node.executing || node.is_executing) {
                        nodeExecuting = true;
                        break;
                    }
                }

                let status = 'idle';
                if (running || nodeExecuting || hasSpinner) status = 'running';
                else if (progress) status = 'running';

                return {
                    status, running_node: running, node_executing: nodeExecuting,
                    progress, error,
                    app_available: true, has_spinner: hasSpinner
                };
            }
        """, timeout=10, fallback={
            "status": "unknown",
            "app_available": False,
            "has_spinner": False,
            "error": None
        })
        return result or {"status": "unknown"}

    # ──────────────────────────────────────
    # STEP 9: DOWNLOAD OUTPUT
    # ──────────────────────────────────────

    async def download_output(self, output_path: str) -> Optional[str]:
        logger.info(f"[BROWSER:{self.name}] Downloading output to {output_path}")
        try:
            with Timer(f"download [{self.name}]", logger):
                result = await self._download_output_core(output_path)
            events.browser_step(self.name, "download_output", "OK" if result else "FAIL")
            return result
        except Exception as e:
            logger.exception(f"[BROWSER:{self.name}] Download FAILED | error={e}")
            events.browser_step(self.name, "download_output", "FAIL", str(e))
            raise

    async def _download_output_core(self, output_path: str) -> Optional[str]:
        self.log("📥 Downloading output...")
        target = self._get_target()

        if os.path.exists(output_path):
            self.log(f"  🧹 Removing stale: {output_path}")
            os.remove(output_path)

        output_info = await self._get_output_info_safe(target)
        self.log(f"  Output info: {output_info}")

        if output_info and not output_info.get("error") and output_info.get("filename"):
            if output_info.get("prompt_id") and self.current_prompt_id:
                if output_info["prompt_id"] != self.current_prompt_id:
                    self.log(f"  ⚠️ STALE OUTPUT from history!")
                    output_info = None

        if output_info and not output_info.get("error") and output_info.get("filename"):
            filename = output_info["filename"]
            subfolder = output_info.get("subfolder", "")
            output_type = output_info.get("type", "output")
            download_url = f"/view?filename={filename}&subfolder={subfolder}&type={output_type}"
            self.log(f"  Download URL: {download_url}")

            result = await self._try_download(download_url, filename, output_path, target)
            if result:
                return result

        self.log("  🔍 Looking for newest output video in page...")
        return await self._download_newest_output(output_path, target)

    async def _download_newest_output(self, output_path: str, target) -> Optional[str]:
        sources = await safe_evaluate(target, """
            () => {
                const results = [];
                
                // Check video elements
                document.querySelectorAll('video[src]').forEach(v => {
                    if (v.src) {
                        const url = v.src;
                        const tsMatch = url.match(/timestamp=(\d+)/);
                        const ts = tsMatch ? parseInt(tsMatch[1]) : 0;
                        results.push({ url: url, timestamp: ts, type: 'video' });
                    }
                });
                
                // Check video source elements
                document.querySelectorAll('video source[src]').forEach(s => {
                    if (s.src) {
                        const url = s.src;
                        const tsMatch = url.match(/timestamp=(\d+)/);
                        const ts = tsMatch ? parseInt(tsMatch[1]) : 0;
                        results.push({ url: url, timestamp: ts, type: 'source' });
                    }
                });
                
                // Check img elements with output URLs
                document.querySelectorAll('img[src]').forEach(img => {
                    const src = img.src || '';
                    if (src.includes('output') || src.includes('/view')) {
                        const tsMatch = src.match(/timestamp=(\d+)/);
                        const ts = tsMatch ? parseInt(tsMatch[1]) : 0;
                        results.push({ url: src, timestamp: ts, type: 'img' });
                    }
                });
                
                // Sort by timestamp descending (newest first)
                results.sort((a, b) => b.timestamp - a.timestamp);
                
                return results;
            }
        """, timeout=10, fallback=[])

        if not sources:
            self.log("  ❌ No output elements found in page")
            await self._save_debug_screenshot("no_output_elements")
            return None

        self.log(f"  Found {len(sources)} output elements:")
        for s in sources[:5]:
            self.log(f"    ts={s['timestamp']} type={s['type']} url={s['url'][:80]}...")

        queue_ts_ms = int(self.queue_timestamp * 1000)

        best_source = None
        for s in sources:
            if s['timestamp'] > 0 and s['timestamp'] >= queue_ts_ms - 60000:
                best_source = s
                break
            elif s['timestamp'] == 0:
                if best_source is None:
                    best_source = s

        if best_source is None and sources:
            self.log("  ⚠️ No output matches our queue time — using newest available")
            best_source = sources[0]

        if best_source:
            src_url = best_source['url']
            self.log(f"  📥 Downloading newest output (ts={best_source['timestamp']})")
            self.log(f"     URL: {src_url[:100]}...")

            return await self._download_via_fetch(src_url, output_path)

        self.log("  ❌ No suitable output found")
        return None

    async def _try_download(self, download_url, filename, output_path, target):
        try:
            async with self.page.expect_download(timeout=60000) as download_info:
                safe_url = json.dumps(download_url)
                safe_name = json.dumps(filename)
                await target.evaluate(f"""
                    () => {{
                        const a = document.createElement('a');
                        a.href = {safe_url};
                        a.download = {safe_name};
                        a.style.display = 'none';
                        document.body.appendChild(a);
                        a.click();
                        setTimeout(() => document.body.removeChild(a), 100);
                    }}
                """)
            download = await download_info.value
            await download.save_as(output_path)

            if os.path.exists(output_path):
                size_mb = os.path.getsize(output_path) / (1024 * 1024)
                if size_mb < 0.01:
                    self.log(f"  ⌛ Too small ({size_mb:.3f}MB)")
                    os.remove(output_path)
                    return None
                self.log(f"  ✅ Downloaded: {output_path} ({size_mb:.1f}MB)")
                return output_path
        except Exception as e:
            self.log(f"  Browser download failed: {e}")
            return await self._download_via_fetch(download_url, output_path)

    async def _get_output_info_safe(self, target) -> Optional[dict]:
        prompt_id = self.current_prompt_id
        queue_ts = self.queue_timestamp

        return await safe_evaluate(target, """
            async (params) => {
                try {
                    const promptId = params.promptId;
                    const queueTs = params.queueTs;

                    if (promptId) {
                        try {
                            const resp = await fetch('/history/' + promptId);
                            if (resp.ok) {
                                const data = await resp.json();
                                const entry = data[promptId];
                                if (entry && entry.outputs) {
                                    const output = extractOutput(entry.outputs);
                                    if (output) {
                                        output.prompt_id = promptId;
                                        return output;
                                    }
                                }
                            }
                        } catch(e) {}
                    }

                    const histResp = await fetch('/history?max_items=5');
                    const hist = await histResp.json();
                    const keys = Object.keys(hist);
                    if (keys.length === 0) return null;

                    if (promptId && hist[promptId]) {
                        const output = extractOutput(hist[promptId].outputs);
                        if (output) { output.prompt_id = promptId; return output; }
                    }

                    let bestKey = keys[keys.length - 1];
                    let bestTime = 0;
                    for (const key of keys) {
                        const entry = hist[key];
                        const ts = entry.timestamp || (entry.prompt && entry.prompt[1]) || 0;
                        if (ts > bestTime) { bestTime = ts; bestKey = key; }
                    }

                    if (queueTs > 0 && bestTime > 0 && bestTime < queueTs - 60) {
                        return { error: 'stale_history' };
                    }

                    const output = extractOutput(hist[bestKey].outputs);
                    if (output) { output.prompt_id = bestKey; return output; }
                    return null;
                } catch(e) {
                    return {error: e.message};
                }

                function extractOutput(outputs) {
                    if (!outputs) return null;
                    for (const [nodeId, nodeOut] of Object.entries(outputs)) {
                        if (nodeOut.gifs && nodeOut.gifs.length > 0) {
                            const v = nodeOut.gifs[0];
                            return { filename: v.filename, subfolder: v.subfolder||'', type: v.type||'output', kind: 'video' };
                        }
                        if (nodeOut.videos && nodeOut.videos.length > 0) {
                            const v = nodeOut.videos[0];
                            return { filename: v.filename, subfolder: v.subfolder||'', type: v.type||'output', kind: 'video' };
                        }
                        if (nodeOut.images && nodeOut.images.length > 0) {
                            const img = nodeOut.images[0];
                            return { filename: img.filename, subfolder: img.subfolder||'', type: img.type||'output', kind: 'image' };
                        }
                    }
                    return null;
                }
            }
        """, arg={"promptId": prompt_id, "queueTs": queue_ts},
            timeout=30, fallback=None)

    async def _download_via_fetch(self, url: str, output_path: str) -> Optional[str]:
        target = self._get_target()
        self.log("Trying download via fetch...")
        try:
            if not url.startswith('http'):
                base_url = await safe_evaluate(target,
                    "() => window.location.origin", timeout=5, fallback="")
                full_url = base_url + url
            else:
                full_url = url
            return await self._download_via_blob(full_url, output_path)
        except Exception as e:
            self.log(f"Fetch download failed: {e}")
            return await self._download_via_blob(url, output_path)

    async def _download_via_blob(self, url: str, output_path: str) -> Optional[str]:
        target = self._get_target()
        self.log(f"Trying download via blob: {url[:80]}...")

        safe_url = json.dumps(url)
        base64_data = await safe_evaluate(target, f"""
            async () => {{
                try {{
                    const resp = await fetch({safe_url});
                    if (!resp.ok) return null;
                    const blob = await resp.blob();
                    return new Promise((resolve) => {{
                        const reader = new FileReader();
                        reader.onloadend = () => resolve(reader.result.split(',')[1]);
                        reader.readAsDataURL(blob);
                    }});
                }} catch(e) {{ return null; }}
            }}
        """, timeout=60, fallback=None)

        if base64_data:
            file_bytes = base64.b64decode(base64_data)
            if len(file_bytes) < 1000:
                self.log(f"⚠️ Only {len(file_bytes)} bytes — not a video!")
                return None
            with open(output_path, 'wb') as f:
                f.write(file_bytes)
            size_mb = len(file_bytes) / (1024 * 1024)
            self.log(f"✅ Downloaded via blob: {output_path} ({size_mb:.1f}MB)")
            return output_path

        self.log("❌ Blob download returned null")
        await self._save_debug_screenshot("download_failed")
        return None

    # ──────────────────────────────────────
    # STEP 10: CLOSE
    # ──────────────────────────────────────

    async def close(self):
        logger.info(f"[BROWSER:{self.name}] Closing browser...")
        try:
            if self.context:
                await self.context.close()
                self.log("Browser closed")
            events.browser_step(self.name, "close", "OK")
        except Exception as e:
            logger.exception(f"[BROWSER:{self.name}] Close browser FAILED | error={e}")
            events.browser_step(self.name, "close", "FAIL", str(e))

    # ──────────────────────────────────────
    # DEBUG HELPERS
    # ──────────────────────────────────────

    async def _save_debug_screenshot(self, name: str):
        debug_dir = os.path.join(SCRIPT_DIR, "debug")
        os.makedirs(debug_dir, exist_ok=True)
        path = os.path.join(debug_dir, f"{self.name}_{name}_{int(time.time())}.png")
        try:
            await self.page.screenshot(path=path, full_page=True)
            self.log(f"📸 Screenshot: {path}")
        except Exception as e:
            self.log(f"Screenshot failed: {e}")

    async def _print_all_buttons(self):
        buttons = await self.page.evaluate("""
            () => {
                return Array.from(document.querySelectorAll('button, a[role="button"], [class*="btn"]'))
                    .map(b => ({
                        tag: b.tagName,
                        text: b.textContent.trim().substring(0, 50),
                        class: b.className.substring(0, 80),
                        id: b.id,
                        visible: b.offsetParent !== null
                    }));
            }
        """)
        self.log("═══ ALL BUTTONS ═══")
        for b in buttons:
            vis = "👁" if b["visible"] else "🚫"
            self.log(f"  {vis} <{b['tag']}> text='{b['text']}' class='{b['class']}' id='{b['id']}'")
        self.log("═══════════════════")

    # ──────────────────────────────────────
    # FULL PIPELINE
    # ──────────────────────────────────────

    async def process_segment(
        self,
        video_path: str,
        workflow_path: str,
        segment_index: int,
        output_path: str,
        playwright: Playwright
    ) -> ProcessingResult:
        start_time = time.time()
        self.log(f"━━━ Starting segment {segment_index} ━━━")
        logger.info(f"[BROWSER:{self.name}] Starting process pipeline for segment {segment_index}")

        self.current_prompt_id = None
        self.queue_timestamp = 0

        if os.path.exists(output_path):
            self.log(f"  🧹 Removing stale: {output_path}")
            os.remove(output_path)

        try:
            with Timer(f"process_segment_pipeline [{self.name}]", logger):
                await self.launch_browser(playwright)
                await self.navigate_to_cloud()
                await self.click_launch_cloud()
                await self.wait_for_comfyui_load()
                await self.load_workflow(workflow_path)
                await self.upload_video(video_path)
                await self.click_queue_prompt()

                success = await self.wait_for_processing()
                if not success:
                    return ProcessingResult(
                        segment_index=segment_index,
                        account_name=self.name,
                        success=False,
                        error="Processing failed or timed out",
                        duration_seconds=time.time() - start_time
                    )

                result_path = await self.download_output(output_path)

                # Validate
                if result_path and os.path.exists(result_path):
                    file_size = os.path.getsize(result_path)
                    if file_size < 10000:
                        self.log(f"  ❌ File too small: {file_size} bytes")
                        result_path = None
                    elif result_path:
                        with open(result_path, 'rb') as f:
                            header = f.read(12)
                        if b'ftyp' not in header and b'moov' not in header:
                            self.log(f"  ⚠️ Doesn't look like MP4! Header: {header[:20]}")

                result_obj = ProcessingResult(
                    segment_index=segment_index,
                    account_name=self.name,
                    output_path=result_path,
                    success=result_path is not None,
                    error=None if result_path else "Download failed",
                    duration_seconds=time.time() - start_time
                )
            
            logger.info(f"[BROWSER:{self.name}] Segment pipeline finished | success={result_obj.success}")
            return result_obj

        except Exception as e:
            self.log(f"❌ Error: {e}")
            logger.exception(f"[BROWSER:{self.name}] Pipeline FAILED | error={e}")
            await self._save_debug_screenshot("error")
            return ProcessingResult(
                segment_index=segment_index,
                account_name=self.name,
                success=False,
                error=str(e),
                duration_seconds=time.time() - start_time
            )
        finally:
            await self.close()


# ══════════════════════════════════════════════════════════
# ENTRY POINT
# ══════════════════════════════════════════════════════════

ACCOUNT_INDEX = 3

async def discover_selectors(account: dict, config: dict):
    print("=" * 60)
    print(f"🚀 SETUP FOR: {account['name']} ({account['email']})")
    print("=" * 60)
    async with async_playwright() as p:
        bot = ComfyUIBot(account, config)
        await bot.launch_browser(p)
        await bot.navigate_to_cloud()
        await bot._print_all_buttons()
        print(f"\nLog in to {account['email']} now. Close browser when done.")
        input("\nPress ENTER after closing browser...")
        await bot.close()

if __name__ == "__main__":
    with open(os.path.join(SCRIPT_DIR, "config.json")) as f:
        config = json.load(f)

    account = config["accounts"][ACCOUNT_INDEX]

    if len(sys.argv) > 1 and sys.argv[1] == "discover":
        asyncio.run(discover_selectors(account, config))
    elif len(sys.argv) > 1 and sys.argv[1] == "test":
        async def test():
            async with async_playwright() as p:
                bot = ComfyUIBot(account, config)
                result = await bot.process_segment(
                    video_path=sys.argv[2] if len(sys.argv) > 2 else "test_video.mp4",
                    workflow_path="workflows/my_workflow.json",
                    segment_index=0,
                    output_path="temp/test_output.mp4",
                    playwright=p
                )
                print(f"\nResult: {result}")
        asyncio.run(test())