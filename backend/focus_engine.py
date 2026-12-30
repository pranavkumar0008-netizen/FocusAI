"""The single activity classifier used by live monitoring, history, and phones.

Order of precedence: the user's own rules, then the site the browser is
showing, then built-in application lists. Anything unclear stays neutral.
"""

import re
import threading


STATES = ("focused", "neutral", "distracted")

FOCUSED_APPS = {
    # Editors and development tools
    "code.exe", "cursor.exe", "windsurf.exe", "pycharm64.exe", "idea64.exe",
    "webstorm64.exe", "clion64.exe", "rider64.exe", "studio64.exe",
    "devenv.exe", "sublime_text.exe", "notepad++.exe", "notepad.exe",
    "windowsterminal.exe", "postman.exe", "rstudio.exe", "matlab.exe",
    # Documents, notes and design
    "winword.exe", "excel.exe", "powerpnt.exe", "onenote.exe",
    "obsidian.exe", "notion.exe", "acrobat.exe", "acrord32.exe",
    "figma.exe", "photoshop.exe", "illustrator.exe", "blender.exe",
}

DISTRACTING_APPS = {
    "netflix.exe", "steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe",
    "robloxplayerbeta.exe", "instagram.exe", "tiktok.exe",
}

BROWSER_APPS = {
    "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe",
    "vivaldi.exe", "arc.exe",
}

DISTRACTING_KEYWORDS = {
    "youtube", "instagram", "facebook", "twitter", "x.com", "reddit",
    "netflix", "twitch", "prime video", "hotstar", "disney+", "tiktok",
    "snapchat", "pinterest", "9gag",
}

FOCUSED_KEYWORDS = {
    "github", "gitlab", "stackoverflow", "stack overflow", "google docs",
    "google drive", "google sheets", "google slides", "google colab",
    "notion", "leetcode", "hackerrank", "geeksforgeeks", "w3schools",
    "kaggle", "coursera", "udemy", "khan academy", "edx", "nptel", "mdn",
    "chatgpt", "claude", "overleaf", "jupyter", "wikipedia",
}

# Video sites host both lectures and entertainment, so the title decides.
VIDEO_SITES = {"youtube"}
LEARNING_KEYWORDS = {
    "tutorial", "lecture", "course", "crash course", "full course",
    "explained", "lesson", "how to code", "programming", "documentation",
    "exam", "revision", "nptel",
}

_BROWSER_SUFFIX = re.compile(
    r"\s+[-\u2013\u2014]\s+(?:google chrome|microsoft\W*edge|"
    r"mozilla firefox|opera|brave|vivaldi|arc)\s*$",
    re.IGNORECASE,
)
_PROFILE_SUFFIX = re.compile(
    r"\s+[-\u2013\u2014]\s+(?:personal|work|profile \d+)\s*$", re.IGNORECASE
)
_SEPARATOR = re.compile(r"\s+[-\u2013\u2014|\u2022\u00b7/]\s+")

_rules_lock = threading.Lock()
_custom_rules = {"app": {}, "site": {}}
_rules_version = 0


def set_custom_rules(rules):
    """Replace the in-memory copy of the user's saved category rules."""
    global _custom_rules, _rules_version
    grouped = {"app": {}, "site": {}}
    for rule in rules:
        if rule["kind"] in grouped and rule["state"] in STATES:
            grouped[rule["kind"]][rule["pattern"].strip().lower()] = rule["state"]
    with _rules_lock:
        if grouped != _custom_rules:
            _custom_rules = grouped
            _rules_version += 1


def custom_rules_version():
    return _rules_version


def _contains(text, keyword):
    """Match a whole name, so 'x.com' is not found inside 'netflix.com'."""
    return re.search(
        r"(?<![\w.])" + re.escape(keyword) + r"(?!\w)", text
    ) is not None


def _first_match(text, keywords):
    # Longest first keeps the result independent of set ordering.
    for keyword in sorted(keywords, key=lambda item: (-len(item), item)):
        if _contains(text, keyword):
            return keyword
    return None


def page_title(window_title):
    """Remove the browser's own name from a window title."""
    title = (window_title or "").replace("\u200b", "").strip()
    title = _BROWSER_SUFFIX.sub("", title)
    return _PROFILE_SUFFIX.sub("", title).strip()


def site_label(window_title):
    """Return the site part of a page title, which sites put last."""
    parts = [part.strip() for part in _SEPARATOR.split(page_title(window_title))]
    parts = [part for part in parts if part]
    return parts[-1] if parts else ""


def activity_target(process, window_title):
    """Describe what a user correction for this activity should apply to."""
    process = (process or "").strip().lower()
    if not process or process == "unknown":
        return None
    if process in BROWSER_APPS:
        label = site_label(window_title)
        known = _first_match(
            label.lower(), DISTRACTING_KEYWORDS | FOCUSED_KEYWORDS
        )
        pattern = known or label.lower()
        if not pattern or len(pattern) > 80:
            return None
        return {"kind": "site", "pattern": pattern}
    return {"kind": "app", "pattern": process}


def _classify_site_text(text, full_title):
    distracting = _first_match(text, DISTRACTING_KEYWORDS)
    if distracting:
        if distracting in VIDEO_SITES and _first_match(
            full_title, LEARNING_KEYWORDS
        ):
            return "focused"
        return "distracted"
    if _first_match(text, FOCUSED_KEYWORDS):
        return "focused"
    return None


def classify_activity(process, window_title):
    process = (process or "").strip().lower()
    with _rules_lock:
        rules = _custom_rules

    if process in rules["app"]:
        return rules["app"][process]

    if process in BROWSER_APPS:
        title = page_title(window_title).lower()
        site = site_label(window_title).lower()
        for text in (site, title):
            match = _first_match(text, rules["site"])
            if match:
                return rules["site"][match]
            state = _classify_site_text(text, title)
            if state:
                return state
        return "neutral"

    if process in FOCUSED_APPS:
        return "focused"
    if process in DISTRACTING_APPS:
        return "distracted"
    return "neutral"


def classify_mobile_app(package, label):
    """Classify a phone app with the same rules and names as the desktop."""
    package = (package or "").strip().lower()
    label = (label or "").strip().lower()
    with _rules_lock:
        rules = _custom_rules
    if package in rules["app"]:
        return rules["app"][package]
    match = _first_match(label, rules["site"])
    if match:
        return rules["site"][match]
    if label == "x":
        return "distracted"
    return _classify_site_text(label, label) or "neutral"


def is_media_activity(process, window_title):
    """Watching a video is normal without touching the keyboard or mouse."""
    process = (process or "").lower()
    if process in {"vlc.exe", "netflix.exe", "mpv.exe", "zoom.exe", "ms-teams.exe"}:
        return True
    if process not in BROWSER_APPS:
        return False
    return _first_match(page_title(window_title).lower(), {
        "youtube", "netflix", "prime video", "hotstar", "disney+", "twitch",
        "coursera", "udemy", "khan academy", "nptel", "google meet", "meet",
    }) is not None
