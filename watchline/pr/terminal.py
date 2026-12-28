"""Terminal prompt for a pause: shows the question, the evidence and numbered choices, one question at a time."""

from __future__ import annotations

from typing import Any, Callable


def render(payload: dict[str, Any]) -> str:
    lines = ["", "=" * 72, f"Question {payload['pause_id']} ({payload['trigger'].replace('_', ' ')})"]
    if payload.get("error"):
        lines.append(f"!! {payload['error']}")
    lines += ["", payload["question"], "", "Evidence:"]
    lines += [f"  {line}" for line in payload["evidence"]] or ["  (none)"]
    lines.append("")
    for c in payload["choices"]:
        lines += [f"  {c['number']}. {c['label']}", f"       {c['changes']}"]
    return "\n".join(lines)


def ask_terminal(payload: dict[str, Any], read: Callable[[str], str] = input, write: Callable[[str], None] = print) -> dict[str, Any]:
    """Show the pause, read a choice number, then an optional note. Returns {"number", "note"}."""
    write(render(payload))
    numbers = {c["number"] for c in payload["choices"]}
    while True:
        raw = read("Your choice (number): ").strip()
        if raw.isdigit() and int(raw) in numbers:
            break
        write(f"Please type one of: {', '.join(str(n) for n in sorted(numbers))}.")
    note = read("Optional note (Enter to skip): ").strip()
    return {"number": int(raw), "note": note}
