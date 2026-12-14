"""Recognize pages that serve a notice instead of their text.

Some sites answer an automated request with a short page that asks the reader
to subscribe, sign in, turn off an ad blocker or pass a bot check. Extraction
then "succeeds" with that notice, and search and the AI treat it as the
article. These checks keep such text out of the library.

The rules are deliberately narrow: a notice is short, and its wording asks the
reader to do something. A long article that mentions subscriptions, or a page
about an ad blocker, is not a notice.
"""
from __future__ import annotations

import re

# Paywall and ad-blocker pages are short. Real articles behind a soft paywall
# sometimes carry a teaser, so allow a few paragraphs before giving up.
MAX_NOTICE_CHARS = 2_000
# A browser may catch the same notice still wrapped in the site's menus and
# footer before the page clears itself. Once the plain fetch has shown the
# notice, a rendered text of up to this length that repeats it is the notice
# too; anything longer is taken to be the article.
MAX_WRAPPED_NOTICE_CHARS = 6_000

BLOCKED = "blocked"
BOT_CHECK = "bot_check"

# Stable English diagnostics. The app maps them to its own language.
MESSAGES = {
    BLOCKED: "The page shows a paywall, login or ad-blocker notice instead of its text.",
    BOT_CHECK: "The page shows a bot check instead of its text.",
}

_PATTERNS: dict[str, tuple[str, ...]] = {
    BLOCKED: (
        # Ad-blocker walls ask the reader to act; a page about ad blockers does not.
        r"(disable|turn off|pause|deactivate) (your |the )?ad[ -]?block",
        r"whitelist [\w.-]+ (in|on) your ad[ -]?block",
        r"(allow|add) [\w.-]+ (to|in) your ad[ -]?block\w* (allow ?list|whitelist)",
        r"(you('re| are)|you seem to be|it looks like you('re| are)) using an ad[ -]?block",
        r"ad[ -]?block(er)? (has been |was |is )?detected",
        r"(deaktiviere|deaktivieren sie|schalte|schalten sie) (deinen |ihren |den )?(werbe|ad)[ -]?blocker",
        r"(werbe|ad)[ -]?blocker (deaktivieren|ausschalten|erkannt)",
        # Paywalls.
        r"subscribe (now |today )?to (continue|keep) reading",
        r"to (continue|keep) reading,? (please )?(subscribe|sign in|log in|register)",
        r"this (article|content|story|page) is (only )?(available )?(exclusively )?(to|for) (paying )?(subscribers|members)",
        r"(for|exclusive to) subscribers only",
        r"already (a subscriber|subscribed)\?",
        r"you('ve| have) (reached|used) (your|all of your) (free )?(article|story) limit",
        r"nur für (abonnenten|abonnentinnen|abonnent\*innen)",
        r"(dieser|der) (artikel|beitrag|inhalt) ist (nur )?(exklusiv )?für (abonnenten|abonnentinnen|abonnent\*innen)",
        r"(bereits|schon) abonnent(in)?\?",
        r"jetzt (abonnieren|abo abschließen) und weiterlesen",
        r"weiterlesen mit [\w+ ]{1,30}abo",
        # Login walls.
        r"(sign|log) in to (continue|read|view|see) (this|the) (article|page|content|story)",
        r"(please|you must|you need to) (sign|log) in to (continue|read|view)",
        r"(melde dich an|bitte (melde dich an|anmelden|einloggen)),? um (weiterzulesen|den artikel)",
    ),
    BOT_CHECK: (
        r"just a moment\.\.\.",
        r"checking (if the site connection is secure|your browser)",
        r"verify(ing)? (that )?you are (a )?human",
        r"enable javascript and cookies to continue",
        r"are you a robot\?",
        r"(complete|solve) the (security )?(check|captcha)",
        r"press (&|and) hold",
        r"unusual traffic from your (computer )?network",
        r"(your )?request (has been|was) blocked",
        r"^\s*access denied\b",
    ),
}

_COMPILED = {
    kind: tuple(re.compile(pattern, re.IGNORECASE | re.MULTILINE) for pattern in patterns)
    for kind, patterns in _PATTERNS.items()
}


def notice_kind(text: str | None, *, max_chars: int = MAX_NOTICE_CHARS) -> str | None:
    """Return BLOCKED or BOT_CHECK when the text is such a notice, else None."""
    if not text:
        return None
    normalized = re.sub(r"[ \t ]+", " ", text).strip()
    if not normalized or len(normalized) > max_chars:
        return None
    normalized = normalized.replace("’", "'")
    for kind in (BOT_CHECK, BLOCKED):
        if any(pattern.search(normalized) for pattern in _COMPILED[kind]):
            return kind
    return None


def notice_message(kind: str) -> str:
    return MESSAGES.get(kind, MESSAGES[BLOCKED])


def is_notice_message(text: str | None) -> str | None:
    """The kind whose diagnostic appears in `text`, for mapping errors."""
    if not text:
        return None
    for kind, message in MESSAGES.items():
        if message.rstrip(".") in text:
            return kind
    return None
