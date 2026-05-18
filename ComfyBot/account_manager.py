# account_manager.py
"""
Account rotation manager for ComfyUI Cloud accounts.
Handles selection, health tracking, cooldowns, and credit estimation.
"""

import json
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional
from pathlib import Path
import os

from logger_setup import get_logger, events
logger = get_logger(__name__)


@dataclass
class AccountHealth:
    """Tracks health and usage statistics for a single account."""
    account_name: str
    is_available: bool = True
    is_locked: bool = False               # Currently processing
    total_jobs: int = 0
    failed_jobs: int = 0
    consecutive_failures: int = 0
    credits_used: int = 0
    credits_limit: int = 400
    last_used: Optional[datetime] = None
    last_failure: Optional[datetime] = None
    cooldown_until: Optional[datetime] = None
    avg_processing_time: float = 0.0      # seconds
    processing_times: list = field(default_factory=list)

    @property
    def failure_rate(self) -> float:
        if self.total_jobs == 0:
            return 0.0
        return self.failed_jobs / self.total_jobs

    @property
    def credits_remaining(self) -> int:
        return max(0, self.credits_limit - self.credits_used)

    @property
    def is_on_cooldown(self) -> bool:
        if self.cooldown_until is None:
            return False
        return datetime.now() < self.cooldown_until

    @property
    def is_healthy(self) -> bool:
        """Account is usable right now."""
        return (
            self.is_available
            and not self.is_locked
            and not self.is_on_cooldown
            and self.consecutive_failures < 3
            and self.credits_remaining > 10
        )

    def record_success(self, processing_time: float):
        self.total_jobs += 1
        self.consecutive_failures = 0
        self.last_used = datetime.now()
        self.credits_used += 1
        self.processing_times.append(processing_time)

        # Keep only last 10 times for rolling average
        if len(self.processing_times) > 10:
            self.processing_times.pop(0)
        self.avg_processing_time = sum(self.processing_times) / len(self.processing_times)

    def record_failure(self, apply_cooldown: bool = True):
        self.total_jobs += 1
        self.failed_jobs += 1
        self.consecutive_failures += 1
        self.last_failure = datetime.now()

        if apply_cooldown:
            # Exponential backoff: 2min, 4min, 8min, max 30min
            cooldown_minutes = min(2 ** self.consecutive_failures, 30)
            self.cooldown_until = datetime.now() + timedelta(minutes=cooldown_minutes)
            logger.warning(
                f"Account {self.account_name} on cooldown for "
                f"{cooldown_minutes} min (failures: {self.consecutive_failures})"
            )

    def to_dict(self) -> dict:
        return {
            "account_name": self.account_name,
            "total_jobs": self.total_jobs,
            "failed_jobs": self.failed_jobs,
            "consecutive_failures": self.consecutive_failures,
            "credits_used": self.credits_used,
            "credits_limit": self.credits_limit,
            "last_used": self.last_used.isoformat() if self.last_used else None,
            "last_failure": self.last_failure.isoformat() if self.last_failure else None,
            "cooldown_until": self.cooldown_until.isoformat() if self.cooldown_until else None,
            "avg_processing_time": self.avg_processing_time,
            "failure_rate": round(self.failure_rate, 3),
            "credits_remaining": self.credits_remaining,
        }


class AccountManager:
    """
    Manages a pool of 20-30 ComfyUI accounts.
    
    Rotation Strategies:
    - least_used:    Pick account with fewest total jobs
    - round_robin:   Cycle through accounts sequentially  
    - best_health:   Pick account with lowest failure rate
    - most_credits:  Pick account with most credits remaining
    """

    STATS_FILE = "account_stats.json"
    STRATEGY_OPTIONS = ["least_used", "round_robin", "best_health", "most_credits"]

    def __init__(self, config_path: str = "config.json"):
        self.config_path = config_path
        self.config = self._load_config()
        self.strategy = self.config.get("rotation_strategy", "least_used")
        self._round_robin_index = 0
        self._lock = asyncio.Lock()

        # Build health tracker for every account
        self.health: dict[str, AccountHealth] = {}
        for acc in self.config["accounts"]:
            self.health[acc["name"]] = AccountHealth(
                account_name=acc["name"],
                credits_limit=self.config.get("credits_per_account", 400)
            )

        # Load persisted stats (survive restarts)
        self._load_stats()

        logger.info(
            f"AccountManager ready: {len(self.health)} accounts, "
            f"strategy={self.strategy}"
        )

    # -------------------------------------------------------------------------
    # Config & Persistence
    # -------------------------------------------------------------------------

    def _load_config(self) -> dict:
        with open(self.config_path, "r") as f:
            return json.load(f)

    def _load_stats(self):
        """Load persisted stats from previous run."""
        if not os.path.exists(self.STATS_FILE):
            return
        try:
            with open(self.STATS_FILE, "r") as f:
                saved = json.load(f)
            for name, data in saved.items():
                if name in self.health:
                    h = self.health[name]
                    h.total_jobs = data.get("total_jobs", 0)
                    h.failed_jobs = data.get("failed_jobs", 0)
                    h.credits_used = data.get("credits_used", 0)
                    h.avg_processing_time = data.get("avg_processing_time", 0.0)
                    # Don't restore cooldowns/locks - fresh start each run
            logger.info("Loaded persisted account stats")
        except Exception as e:
            logger.warning(f"Could not load account stats: {e}")

    def save_stats(self):
        """Persist current stats to disk."""
        try:
            data = {name: h.to_dict() for name, h in self.health.items()}
            with open(self.STATS_FILE, "w") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            logger.warning(f"Could not save account stats: {e}")

    # -------------------------------------------------------------------------
    # Account Selection
    # -------------------------------------------------------------------------

def _get_healthy_accounts(self) -> list[dict]:
    """Return config entries for all currently healthy accounts."""
    healthy = []

    for acc in self.config["accounts"]:
        h = self.health.get(acc["name"])

        # 🔥 NEW: skip disabled accounts
        if not acc.get("enabled", True):
            continue

        if h and h.is_healthy:
            healthy.append(acc)

    return healthy

    def _select_least_used(self, candidates: list[dict]) -> dict:
        return min(
            candidates,
            key=lambda a: self.health[a["name"]].total_jobs
        )

    def _select_round_robin(self, candidates: list[dict]) -> dict:
        # Map candidate names for O(1) lookup
        candidate_names = {a["name"] for a in candidates}
        all_accounts = self.config["accounts"]
        n = len(all_accounts)

        for _ in range(n):
            acc = all_accounts[self._round_robin_index % n]
            self._round_robin_index += 1
            if acc["name"] in candidate_names:
                return acc

        # Fallback
        return candidates[0]

    def _select_best_health(self, candidates: list[dict]) -> dict:
        return min(
            candidates,
            key=lambda a: (
                self.health[a["name"]].failure_rate,
                self.health[a["name"]].consecutive_failures
            )
        )

    def _select_most_credits(self, candidates: list[dict]) -> dict:
        return max(
            candidates,
            key=lambda a: self.health[a["name"]].credits_remaining
        )

    async def acquire_accounts(self, count: int) -> list[dict]:
        """
        Reserve `count` healthy accounts for a job.
        Returns list of account configs (may be fewer than requested).
        Marks selected accounts as locked.
        """
        async with self._lock:
            healthy = self._get_healthy_accounts()

            logger.info(
                f"[ACCOUNT_MGR] Acquire request | "
                f"wanted={count} | "
                f"healthy_available={len(healthy)} | "
                f"total_pool={len(self.health)} | "
                f"strategy={self.strategy}"
            )

            if not healthy:
                logger.error(
                    f"[ACCOUNT_MGR] NO HEALTHY ACCOUNTS | "
                    f"Pool state: " +
                    ", ".join(
                        f"{n}:locked={h.is_locked},"
                        f"cooldown={h.is_on_cooldown},"
                        f"failures={h.consecutive_failures},"
                        f"credits={h.credits_remaining}"
                        for n, h in self.health.items()
                    )
                )
                return []

            count = min(count, len(healthy))
            selected = []

            for _ in range(count):
                available = [a for a in healthy if not self.health[a["name"]].is_locked]
                if not available:
                    logger.warning(
                        f"[ACCOUNT_MGR] No more unlocked accounts | "
                        f"selected_so_far={[a['name'] for a in selected]}"
                    )
                    break

                if self.strategy == "round_robin":
                    chosen = self._select_round_robin(available)
                elif self.strategy == "best_health":
                    chosen = self._select_best_health(available)
                elif self.strategy == "most_credits":
                    chosen = self._select_most_credits(available)
                else:
                    chosen = self._select_least_used(available)

                self.health[chosen["name"]].is_locked = True
                selected.append(chosen)

                logger.debug(
                    f"[ACCOUNT_MGR] Selected {chosen['name']} | "
                    f"strategy={self.strategy} | "
                    f"jobs={self.health[chosen['name']].total_jobs} | "
                    f"credits={self.health[chosen['name']].credits_remaining}"
                )

            logger.info(
                f"[ACCOUNT_MGR] Acquired: {[a['name'] for a in selected]} | "
                f"count={len(selected)}/{count}"
            )
            return selected

    async def release_account(
        self,
        account_name: str,
        success: bool,
        processing_time: float = 0.0
    ):
        """Release an account back to the pool after job completion."""
        async with self._lock:
            h = self.health.get(account_name)
            if not h:
                logger.error(
                    f"[ACCOUNT_MGR] Release called for unknown account: {account_name}"
                )
                return

            h.is_locked = False

            if success:
                h.record_success(processing_time)
                logger.info(
                    f"[ACCOUNT_MGR] ✅ Released {account_name} | "
                    f"success=True | time={processing_time:.1f}s | "
                    f"total_jobs={h.total_jobs} | "
                    f"credits_remaining={h.credits_remaining} | "
                    f"avg_time={h.avg_processing_time:.1f}s"
                )
                events.account_released(account_name, True, processing_time)
            else:
                h.record_failure()
                logger.warning(
                    f"[ACCOUNT_MGR] ❌ Released {account_name} | "
                    f"success=False | time={processing_time:.1f}s | "
                    f"consecutive_failures={h.consecutive_failures} | "
                    f"cooldown_until={h.cooldown_until} | "
                    f"failure_rate={h.failure_rate:.2%}"
                )
                events.account_released(account_name, False, processing_time)

                if h.consecutive_failures >= 3:
                    logger.error(
                        f"[ACCOUNT_MGR] 🚨 {account_name} UNHEALTHY - "
                        f"{h.consecutive_failures} consecutive failures!"
                    )

            self.save_stats()

    # -------------------------------------------------------------------------
    # Adaptive Segment Calculation
    # -------------------------------------------------------------------------

    def calculate_optimal_segments(self, video_duration: float) -> int:
        """
        Decide how many segments (= accounts) to use.
        Considers: healthy account count, video duration, config limits.
        """
        config = self.config
        min_seg = config.get("min_segments", 2)
        max_seg = config.get("max_segments", 20)
        min_duration = config.get("min_segment_duration_seconds", 30)

        healthy_count = len(self._get_healthy_accounts())
        if healthy_count == 0:
            return 1

        # Don't create segments shorter than min_duration
        max_by_duration = max(1, int(video_duration / min_duration))

        # Final value: healthy accounts, but within config bounds and duration limit
        optimal = min(healthy_count, max_seg, max_by_duration)
        optimal = max(optimal, min_seg)

        logger.info(
            f"Optimal segments: {optimal} "
            f"(healthy={healthy_count}, duration={video_duration:.0f}s, "
            f"max_by_duration={max_by_duration})"
        )
        return optimal

    # -------------------------------------------------------------------------
    # Status & Reporting
    # -------------------------------------------------------------------------

    def get_status_report(self) -> str:
        """Human-readable status for /status command."""
        lines = ["📊 **Account Pool Status**\n"]
        
        healthy = sum(1 for h in self.health.values() if h.is_healthy)
        locked = sum(1 for h in self.health.values() if h.is_locked)
        cooldown = sum(1 for h in self.health.values() if h.is_on_cooldown)
        
        lines.append(f"✅ Healthy: {healthy}/{len(self.health)}")
        lines.append(f"🔒 Locked (processing): {locked}")
        lines.append(f"⏳ On cooldown: {cooldown}")
        lines.append(f"⚙️ Strategy: {self.strategy}\n")
        lines.append("─" * 30)

        for name, h in self.health.items():
            if h.is_locked:
                status = "🔒 BUSY"
            elif h.is_on_cooldown:
                remaining = (h.cooldown_until - datetime.now()).seconds // 60
                status = f"⏳ COOLDOWN {remaining}m"
            elif h.consecutive_failures >= 3:
                status = "❌ UNHEALTHY"
            elif h.credits_remaining < 10:
                status = "💳 NO CREDITS"
            else:
                status = "✅ READY"

            lines.append(
                f"{name}: {status} | "
                f"Jobs: {h.total_jobs} | "
                f"Fail: {h.failed_jobs} | "
                f"Credits: {h.credits_remaining}"
            )

        return "\n".join(lines)

    def get_pool_summary(self) -> dict:
        """Machine-readable summary for logging."""
        return {
            "total": len(self.health),
            "healthy": sum(1 for h in self.health.values() if h.is_healthy),
            "locked": sum(1 for h in self.health.values() if h.is_locked),
            "on_cooldown": sum(1 for h in self.health.values() if h.is_on_cooldown),
            "strategy": self.strategy,
        }