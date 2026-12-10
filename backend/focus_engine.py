# ============================================================
# FOCUS ENGINE
# ============================================================

# Applications that are normally associated with focused work.
FOCUSED_APPS = {
    "code.exe",
    "pycharm64.exe",
    "idea64.exe",
    "devenv.exe",
    "notepad.exe",
}


# Browsers are handled separately using their window titles.
BROWSER_APPS = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "opera.exe",
}


# Websites / activities that are strongly associated with
# distraction.
DISTRACTING_KEYWORDS = {
    "youtube",
    "instagram",
    "facebook",
    "twitter",
    "x.com",
    "reddit",
    "netflix",
    "twitch",
    "prime video",
    "hotstar",
    "disney+",
}


# Websites / activities that are commonly associated with
# productive work or learning.
FOCUSED_KEYWORDS = {
    "github",
    "stackoverflow",
    "stack overflow",
    "google docs",
    "google drive",
    "google sheets",
    "google slides",
    "notion",
    "leetcode",
    "hackerrank",
    "geeksforgeeks",
    "w3schools",
    "kaggle",
    "coursera",
    "udemy",
    "chatgpt",
}


def classify_activity(process, window_title):

    process = (process or "").lower()
    window_title = (window_title or "").lower()


    # ========================================================
    # FOCUSED DESKTOP APPLICATIONS
    # ========================================================

    if process in FOCUSED_APPS:

        return "focused"


    # ========================================================
    # BROWSER ACTIVITY
    # ========================================================

    if process in BROWSER_APPS:

        # ----------------------------------------------------
        # Check strongly distracting websites first
        # ----------------------------------------------------

        for keyword in DISTRACTING_KEYWORDS:

            if keyword in window_title:

                return "distracted"


        # ----------------------------------------------------
        # Check productive websites
        # ----------------------------------------------------

        for keyword in FOCUSED_KEYWORDS:

            if keyword in window_title:

                return "focused"


        # ----------------------------------------------------
        # Browser activity that we cannot confidently classify
        # ----------------------------------------------------

        return "neutral"


    # ========================================================
    # OTHER APPLICATIONS
    # ========================================================

    return "neutral"