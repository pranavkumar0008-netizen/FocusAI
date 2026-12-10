"""Short-lived, privacy-minimized browser context from the Chrome extension."""

from copy import deepcopy
from datetime import datetime, timedelta
import ipaddress
import re
import secrets
import threading
import time
from urllib.parse import urlsplit


BROWSER_CONTEXT_TTL_SECONDS = 75
BROWSER_CONTEXT_REVISION_TTL_SECONDS = 10
MAX_BROWSER_URL_LENGTH = 2048
_EXTENSION_ORIGIN = re.compile(r"^chrome-extension://[a-p]{32}$")
_DOMAIN_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


class BrowserContextValidationError(ValueError):
    """Raised when browser context input is invalid, without echoing it."""


class BrowserContextAuthorizationError(PermissionError):
    """Raised when a request does not come from the paired local extension."""


def _is_loopback(remote_addr):
    try:
        return ipaddress.ip_address(remote_addr).is_loopback
    except (TypeError, ValueError):
        return False


def _validate_extension_origin(origin):
    return isinstance(origin, str) and bool(_EXTENSION_ORIGIN.fullmatch(origin))


def normalize_browser_url(value):
    """Return a normalized hostname; never retain or return URL components."""
    if not isinstance(value, str) or not value or len(value) > MAX_BROWSER_URL_LENGTH:
        raise BrowserContextValidationError("A valid HTTP or HTTPS URL is required.")
    if value != value.strip() or any(ord(char) < 32 or char.isspace() for char in value):
        raise BrowserContextValidationError("A valid HTTP or HTTPS URL is required.")

    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"}:
            raise BrowserContextValidationError("Only HTTP and HTTPS URLs are supported.")
        if parsed.username is not None or parsed.password is not None:
            raise BrowserContextValidationError("URLs containing credentials are not supported.")
        hostname = parsed.hostname
        # Accessing .port also validates its syntax and range.
        _ = parsed.port
    except (ValueError, UnicodeError):
        raise BrowserContextValidationError("A valid HTTP or HTTPS URL is required.") from None

    if not hostname:
        raise BrowserContextValidationError("A valid HTTP or HTTPS URL is required.")

    return normalize_browser_domain(hostname)


def normalize_browser_domain(value):
    """Validate a domain-only signal supplied by the extension."""
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 253
        or value != value.strip()
        or any(char in value for char in "/?#@")
        or any(ord(char) < 32 or char.isspace() for char in value)
    ):
        raise BrowserContextValidationError("A valid domain is required.")

    ipv6_candidate = value[1:-1] if value.startswith("[") and value.endswith("]") else value
    try:
        return ipaddress.IPv6Address(ipv6_candidate).compressed
    except ValueError:
        if ":" in value or "[" in value or "]" in value or "%" in value:
            raise BrowserContextValidationError("A valid domain is required.") from None

    try:
        host = ipv6_candidate.rstrip(".").encode("idna").decode("ascii").lower()
    except (UnicodeError, UnicodeEncodeError):
        raise BrowserContextValidationError("A valid domain is required.") from None

    if host.startswith("www."):
        host = host[4:]
    if not host or len(host) > 253:
        raise BrowserContextValidationError("A valid domain is required.")

    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        if host != "localhost" and len(labels) < 2:
            raise BrowserContextValidationError("A valid domain is required.")
        if any(not _DOMAIN_LABEL.fullmatch(label) for label in labels):
            raise BrowserContextValidationError("A valid domain is required.")

    return host


def classify_domain(domain):
    """Classify a domain cautiously; the result is context, not a focus verdict."""
    rules = (
        ({"github.com", "gitlab.com", "bitbucket.org", "stackoverflow.com",
          "leetcode.com", "hackerrank.com", "geeksforgeeks.org"},
         "coding", "productive", 70),
        ({"coursera.org", "udemy.com", "khanacademy.org", "edx.org"},
         "education", "productive", 66),
        ({"notion.so", "docs.google.com", "drive.google.com"},
         "productivity", "productive", 64),
        ({"instagram.com", "reddit.com", "facebook.com", "x.com", "tiktok.com"},
         "social_media", "potential_distraction", 58),
        ({"amazon.com", "amazon.in", "amazon.co.in", "flipkart.com"},
         "shopping", "potential_distraction", 55),
        ({"youtube.com", "youtu.be"}, "entertainment", "neutral", 35),
        ({"google.com"}, "research", "unknown", 30),
        ({"slack.com", "teams.microsoft.com", "discord.com", "mail.google.com"},
         "communication", "neutral", 40),
        ({"steampowered.com", "roblox.com"}, "gaming", "potential_distraction", 50),
    )

    normalized = (domain or "").lower().rstrip(".")
    for roots, category, state, confidence in rules:
        if any(normalized == root or normalized.endswith("." + root) for root in roots):
            return {
                "category": category,
                "context_state": state,
                "confidence": confidence,
            }
    return {"category": "unknown", "context_state": "unknown", "confidence": 0}


class BrowserContextStore:
    """Hold one normalized context in memory and bind one extension per run."""

    def __init__(self, ttl_seconds=BROWSER_CONTEXT_TTL_SECONDS):
        self._ttl_seconds = max(1, int(ttl_seconds))
        self._lock = threading.Lock()
        self._context = None
        self._expires_monotonic = None
        self._paired_origin = None
        self._pairing_token = secrets.token_urlsafe(32)
        self._latest_revision = 0
        self._last_applied_revision = 0
        self._revision_expires_monotonic = None

    def pair(self, origin, remote_addr):
        if not _is_loopback(remote_addr) or not _validate_extension_origin(origin):
            raise BrowserContextAuthorizationError("Local Chrome extension pairing is required.")
        with self._lock:
            if self._paired_origin not in (None, origin):
                raise BrowserContextAuthorizationError("A different extension is already paired.")
            self._paired_origin = origin
            return self._pairing_token

    def authorize(self, origin, token, remote_addr):
        if not _is_loopback(remote_addr):
            return False
        with self._lock:
            return bool(
                self._paired_origin
                and origin == self._paired_origin
                and isinstance(token, str)
                and secrets.compare_digest(token, self._pairing_token)
            )

    def begin_action(self, action, monotonic_now=None):
        """Issue an in-memory ordering revision; clears apply immediately."""
        if action not in {"update", "clear"}:
            raise BrowserContextValidationError("Invalid browser context action.")
        monotonic = time.monotonic() if monotonic_now is None else monotonic_now
        with self._lock:
            self._latest_revision += 1
            revision = self._latest_revision
            if action == "clear":
                self._context = None
                self._expires_monotonic = None
                self._last_applied_revision = revision
                self._revision_expires_monotonic = None
            else:
                self._revision_expires_monotonic = (
                    monotonic + BROWSER_CONTEXT_REVISION_TTL_SECONDS
                )
            return revision

    def update(
        self,
        browser,
        url=None,
        domain=None,
        now=None,
        monotonic_now=None,
        revision=None,
    ):
        if browser != "chrome":
            raise BrowserContextValidationError("Only Chrome context is supported.")

        if (url is None) == (domain is None):
            raise BrowserContextValidationError("Provide exactly one URL or domain.")
        normalized_domain = (
            normalize_browser_url(url)
            if url is not None
            else normalize_browser_domain(domain)
        )
        classification = classify_domain(normalized_domain)
        observed = now or datetime.now()
        monotonic = time.monotonic() if monotonic_now is None else monotonic_now
        expires = observed + timedelta(seconds=self._ttl_seconds)
        context = {
            "available": True,
            "source": "browser_extension",
            "browser": "chrome",
            "domain": normalized_domain,
            **classification,
            "observed_at": observed.isoformat(timespec="seconds"),
            "expires_at": expires.isoformat(timespec="seconds"),
        }
        with self._lock:
            if revision is None:
                self._latest_revision += 1
                revision = self._latest_revision
                self._revision_expires_monotonic = (
                    monotonic + BROWSER_CONTEXT_REVISION_TTL_SECONDS
                )
            if (
                type(revision) is not int
                or revision != self._latest_revision
                or revision <= self._last_applied_revision
                or self._revision_expires_monotonic is None
                or monotonic > self._revision_expires_monotonic
            ):
                return None
            self._last_applied_revision = revision
            self._context = context
            self._expires_monotonic = monotonic + self._ttl_seconds
        return deepcopy(context)

    def clear(self, revision=None):
        if revision is None:
            self.begin_action("clear")
            return True
        with self._lock:
            if type(revision) is not int or revision != self._latest_revision:
                return False
            if revision <= self._last_applied_revision:
                return False
            self._last_applied_revision = revision
            self._context = None
            self._expires_monotonic = None
            self._revision_expires_monotonic = None
            return True

    def get(self, monotonic_now=None):
        monotonic = time.monotonic() if monotonic_now is None else monotonic_now
        with self._lock:
            if not self._context or monotonic >= self._expires_monotonic:
                self._context = None
                self._expires_monotonic = None
                return {"available": False}
            return deepcopy(self._context)


def public_browser_context(context):
    """Return reasoning/API-safe fields without the domain or URL."""
    if not isinstance(context, dict) or not context.get("available"):
        return {"available": False}
    return {
        "available": True,
        "source": "browser_extension",
        "browser": "chrome",
        "category": context.get("category", "unknown"),
        "context_state": context.get("context_state", "unknown"),
        "confidence": context.get("confidence", 0),
        "observed_at": context.get("observed_at"),
    }
