import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

import instaloader

log = logging.getLogger(__name__)

class AccountState(str, Enum):
    ACTIVE = "active"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"

def compact_number(value: int) -> str:
    value = int(value or 0)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}".rstrip("0").rstrip(".") + "K"
    return str(value)


@dataclass
class PostData:
    """A single recent post. Fields degrade gracefully when Instagram limits data."""
    shortcode: str
    caption: Optional[str] = None
    taken_at: Optional[str] = None       # ISO-8601 UTC timestamp
    likes: int = 0
    comments: int = 0
    media_url: Optional[str] = None      # thumbnail/image URL
    is_video: bool = False
    media_type: str = "image"            # image | video | carousel

    @property
    def post_url(self) -> str:
        return f"https://www.instagram.com/p/{self.shortcode}/"

    @property
    def likes_display(self) -> str:
        return compact_number(self.likes)

    @property
    def comments_display(self) -> str:
        return compact_number(self.comments)

    @property
    def engagement(self) -> int:
        return self.likes + self.comments


@dataclass
class ProfileData:
    username: str
    followers: int = 0
    following: int = 0
    posts: int = 0
    profile_pic_url: Optional[str] = None
    userid: Optional[str] = None
    bio: Optional[str] = None
    fullname: Optional[str] = None
    is_verified: bool = False
    external_url: Optional[str] = None
    # Populated by get_recent_posts(); empty on normal monitor cycles to avoid
    # extra requests. Use checker.get_recent_posts(username) on-demand.
    recent_posts: list[PostData] = field(default_factory=list)
    posts_limited: bool = False          # True when Instagram blocked post fetching

    @property
    def profile_url(self) -> str:
        return f"https://www.instagram.com/{self.username}/"

    @property
    def followers_display(self) -> str:
        return compact_number(self.followers)

    @property
    def following_display(self) -> str:
        return compact_number(self.following)


class InstagramChecker:
    def __init__(self):
        try:
            self.timeout = max(5, int(os.getenv("INSTAGRAM_CHECK_TIMEOUT_SECONDS", "25")))
        except ValueError:
            self.timeout = 25
        try:
            self.retry_count = max(0, int(os.getenv("INSTAGRAM_RETRY_COUNT", "2")))
        except ValueError:
            self.retry_count = 2
        try:
            self.rate_limit_backoff = max(10, int(os.getenv("INSTAGRAM_RATE_LIMIT_BACKOFF_SECONDS", "120")))
        except ValueError:
            self.rate_limit_backoff = 120
        # Monotonic cooldown deadline; 0.0 means "not currently rate-limited".
        self.rate_limited_until = 0.0
        self.loader = instaloader.Instaloader(
            download_pictures=False,
            download_videos=False,
            download_video_thumbnails=False,
            download_geotags=False,
            download_comments=False,
            save_metadata=False,
            compress_json=False,
            quiet=True,
        )
        # Optional session support. Set INSTAGRAM_SESSIONID if Instagram requires a logged-in session.
        sessionid = os.getenv("INSTAGRAM_SESSIONID")
        if sessionid:
            try:
                self.loader.context._session.cookies.set("sessionid", sessionid, domain=".instagram.com")
            except Exception:
                pass
        try:
            self.loader.context.max_connection_attempts = 1
        except Exception:
            pass

    def _check_sync(self, username: str):
        try:
            profile = instaloader.Profile.from_username(self.loader.context, username)

            def safe_prop(getter, default=None):
                try:
                    val = getter()
                    return val if val is not None else default
                except Exception:
                    return default

            data = ProfileData(
                username=profile.username,
                followers=int(safe_prop(lambda: profile.followers, 0)),
                following=int(safe_prop(lambda: profile.followees, 0)),
                posts=int(safe_prop(lambda: profile.mediacount, 0)),
                profile_pic_url=safe_prop(lambda: profile.profile_pic_url, None),
                userid=str(safe_prop(lambda: profile.userid)) if safe_prop(lambda: profile.userid) is not None else None,
                bio=safe_prop(lambda: profile.biography, None),
                fullname=safe_prop(lambda: profile.full_name, None),
                is_verified=bool(safe_prop(lambda: profile.is_verified, False)),
                external_url=safe_prop(lambda: profile.external_url, None),
            )
            return AccountState.ACTIVE, data
        except instaloader.exceptions.ProfileNotExistsException:
            # This is a strong signal, but the monitor layer confirms it before alerting.
            return AccountState.UNAVAILABLE, None
        except (
            instaloader.exceptions.ConnectionException,
            instaloader.exceptions.QueryReturnedNotFoundException,
            instaloader.exceptions.BadResponseException,
            instaloader.exceptions.LoginRequiredException,
        ) as exc:
            # Detect Instagram rate-limiting (HTTP 429) so the bot can back off.
            msg = str(exc).lower()
            if "429" in msg or "too many requests" in msg or "rate limit" in msg:
                self.rate_limited_until = time.monotonic() + self.rate_limit_backoff
            log.warning("Instagram check failed for @%s: %s", username, exc)
            return AccountState.UNKNOWN, None
        except Exception as exc:
            log.exception("Unexpected Instagram check failure for @%s: %s", username, exc)
            return AccountState.UNKNOWN, None

    def _check_by_userid_sync(self, userid: str):
        """Resolve a profile by its stable internal id. Used for rename detection:
        when a username returns UNAVAILABLE but the same user id is still active
        under a new handle, the account was renamed, not banned."""
        try:
            profile = instaloader.Profile.from_id(self.loader.context, int(userid))

            def safe_prop(getter, default=None):
                try:
                    val = getter()
                    return val if val is not None else default
                except Exception:
                    return default

            data = ProfileData(
                username=profile.username,
                followers=int(safe_prop(lambda: profile.followers, 0)),
                following=int(safe_prop(lambda: profile.followees, 0)),
                posts=int(safe_prop(lambda: profile.mediacount, 0)),
                profile_pic_url=safe_prop(lambda: profile.profile_pic_url, None),
                userid=str(safe_prop(lambda: profile.userid)) if safe_prop(lambda: profile.userid) is not None else None,
                bio=safe_prop(lambda: profile.biography, None),
                fullname=safe_prop(lambda: profile.full_name, None),
                is_verified=bool(safe_prop(lambda: profile.is_verified, False)),
                external_url=safe_prop(lambda: profile.external_url, None),
            )
            return AccountState.ACTIVE, data
        except Exception as exc:
            log.exception("Instagram user-id check failed for %s: %s", userid, exc)
            return AccountState.UNKNOWN, None

    async def check_by_userid(self, userid: str):
        """Async wrapper around _check_by_userid_sync with the same timeout/retry
        semantics as check()."""
        if not userid:
            return CheckResult(state=AccountState.UNKNOWN, profile=None)
        last_result = None
        for attempt in range(self.retry_count + 1):
            try:
                state, profile = await asyncio.wait_for(
                    asyncio.to_thread(self._check_by_userid_sync, userid),
                    timeout=self.timeout,
                )
                last_result = state, profile
                # Log debug info for profile data
                log.debug(f"Fetched profile for {userid}: {profile}")
                if state != AccountState.UNKNOWN or attempt == self.retry_count:
                    break
            except asyncio.TimeoutError as e:
                log.warning(f"Timeout fetching profile for {userid}: {e}")
                last_result = AccountState.UNKNOWN, None
                if attempt == self.retry_count:
                    break
            except Exception as e:
                log.error(f"Error fetching profile for {userid}: {e}")
                last_result = AccountState.UNKNOWN, None
                if attempt == self.retry_count:
                    break
            if attempt < self.retry_count:
                await asyncio.sleep(min(2 ** attempt, 8))
        state, profile = last_result or (AccountState.UNKNOWN, None)
        return CheckResult(state=state, profile=profile)

    async def check(self, username: str):
        # Honor a global rate-limit cooldown: if Instagram recently returned 429,
        # skip checks for a short window instead of hammering and getting worse.
        if self.rate_limited_until:
            if time.monotonic() < self.rate_limited_until:
                log.debug("Rate-limited; skipping check for now")
                return CheckResult(state=AccountState.UNKNOWN, profile=None, rate_limited=True)
            self.rate_limited_until = 0.0

        last_result = None
        for attempt in range(self.retry_count + 1):
            try:
                state, profile = await asyncio.wait_for(
                    asyncio.to_thread(self._check_sync, username),
                    timeout=self.timeout,
                )
                last_result = state, profile
                log.debug(f"Fetched profile for {username}: {profile}")
                if state != AccountState.UNKNOWN or attempt == self.retry_count:
                    break
            except asyncio.TimeoutError as e:
                log.warning(f"Timeout fetching profile for {username}: {e}")
                last_result = AccountState.UNKNOWN, None
                if attempt == self.retry_count:
                    break
            except Exception as e:
                log.error(f"Error fetching profile for {username}: {e}")
                last_result = AccountState.UNKNOWN, None
                if attempt == self.retry_count:
                    break
            if attempt < self.retry_count:
                await asyncio.sleep(min(2 ** attempt, 8))

        state, profile = last_result or (AccountState.UNKNOWN, None)
        return CheckResult(state=state, profile=profile)


@dataclass
class CheckResult:
    state: AccountState
    profile: Optional[ProfileData] = None
    rate_limited: bool = False
