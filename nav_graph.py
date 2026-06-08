import re

# Expected human navigation edges.
# Format: (from_pattern, to_pattern)
# A human realistically transitions between these.
VALID_TRANSITIONS = [
    ("/", "/products"),
    ("/", "/about"),
    ("/products", r"/product/\w+"),
    (r"/product/\w+", "/cart"),
    ("/cart", "/checkout"),
    ("/checkout", "/confirmation"),
    ("/demo/index.html", "/demo/platform.html"),
    ("/demo/index.html", "/demo/security.html"),
    ("/demo/platform.html", "/demo/security.html"),
    ("/demo/security.html", "/demo/feeds.html"),
    ("/demo/security.html", "/demo/vendors.html"),
    ("/demo/platform.html", "/demo/feeds.html"),
]

def _match(pattern: str, page: str) -> bool:
    return bool(re.fullmatch(pattern, page))

def classify_transition(from_page: str, to_page: str) -> str:
    """
    Returns 'valid', 'skip' (jumped steps), or 'repeat' (same page again).
    """
    if from_page == to_page:
        return "repeat"

    for src, dst in VALID_TRANSITIONS:
        if _match(src, from_page) and _match(dst, to_page):
            return "valid"

    return "skip"


def analyze_navigation(history: list[str]) -> dict:
    """
    Given a list of pages visited in order, compute:
    - valid_transitions: how many transitions matched expected human paths
    - skip_transitions: jumped directly to a deep page without prior steps
    - repeat_transitions: hit the same page repeatedly
    - bot_confidence: simple ratio-based signal (0.0 = human, 1.0 = bot)
    """
    if len(history) < 2:
        return {
            "valid_transitions": 0,
            "skip_transitions": 0,
            "repeat_transitions": 0,
            "weighted_penalty": 0.0,
            "transitions": 0,
            "bot_confidence": 0.0,
        }

    valid = 0
    skip = 0
    repeat = 0

    for i in range(1, len(history)):
        result = classify_transition(history[i - 1], history[i])
        if result == "valid":
            valid += 1
        elif result == "skip":
            skip += 1
        else:
            repeat += 1

    total = valid + skip + repeat
    weighted_penalty = (skip * 0.6) + (repeat * 0.2)
    bot_confidence = (weighted_penalty / total) if total > 0 else 0.0

    return {
        "valid_transitions": valid,
        "skip_transitions": skip,
        "repeat_transitions": repeat,
        "weighted_penalty": round(weighted_penalty, 2),
        "transitions": total,
        "bot_confidence": round(bot_confidence, 2),
    }
