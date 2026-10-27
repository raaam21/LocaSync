def estimate_tokens(path: str, text: str) -> int:
    # ponytail: chars/4 heuristic; swap for tiktoken if batches overflow the context window.
    return (len(path) + len(text)) // 4 + 8  # +8 for JSON punctuation per entry


def batches(items: dict[str, str], max_tokens: int = 2000) -> list[dict[str, str]]:
    """Greedy split of {path: text} into chunks under a token budget.
    An item larger than the budget gets a batch of its own."""
    out: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    used = 0
    for path, text in items.items():
        cost = estimate_tokens(path, text)
        if cur and used + cost > max_tokens:
            out.append(cur)
            cur, used = {}, 0
        cur[path] = text
        used += cost
    if cur:
        out.append(cur)
    return out
