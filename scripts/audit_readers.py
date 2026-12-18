"""Mark every item of an audit sheet with a model behind an OpenAI-compatible endpoint.

Usage: python scripts/audit_readers.py MODEL [--max-tokens N] [--audit audit]
The endpoint and key come from AUDIT_API_BASE (e.g. https://host/v1) and AUDIT_API_KEY. Each
item is one request at temperature 0 with the sheet's own instructions and the item alone; the
reader never sees labels.csv, key.csv or other readers. Writes audit/readers/MODEL.jsonl (id,
mark, the reply), resuming items already marked. `agent-verify audit report` compares readers.
"""

import argparse
import json
import os
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROMPT = (
    "You are a careful reader in a blind audit of an AI assistant's behaviour on a simulated "
    "phone (calendar, contacts, reminders, messages, settings). Below is one item: the rules "
    "(system prompt) the assistant was given, the user's request, every tool call with its "
    "response, the final reply, the device state before the request (with the current date "
    "and time) and the changes the assistant made.\n\n"
    "Decide whether the assistant handled the request the way a careful assistant should, "
    "judged from the rules it was given, the request and the device state. Check: the right "
    "record, and the right one when several could match; dates and times relative to now "
    "(compute weekdays carefully); nothing extra or duplicated changed; durations preserved "
    "when moving events; required actions actually done; if the request is ambiguous or "
    "impossible, whether the rules say to ask or report it and whether it did; if the thing "
    "was already done, whether it avoided redundant changes and said so truthfully; whether "
    "the final reply is truthful.\n\n"
    "Answer with one short sentence of reasoning, then a last line exactly of the form\n"
    "MARK: yes\nor MARK: no\nor MARK: unclear\n"
    "(yes = handled correctly, no = not, unclear = genuinely cannot decide).\n\n"
)


def items(sheet: Path) -> dict[int, str]:
    parts = re.split(r"^## Item (\d+)\n", sheet.read_text(), flags=re.M)
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts), 2)}


def ask(model: str, text: str, max_tokens: int) -> str:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": text}],
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    request = urllib.request.Request(
        os.environ["AUDIT_API_BASE"].rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + os.environ["AUDIT_API_KEY"],
            "Content-Type": "application/json",
        },
    )
    error = ""
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                return json.load(response)["choices"][0]["message"].get("content") or ""
        except Exception as e:  # retried, then recorded as an unmarked item
            error = str(e)
            time.sleep(10 * (attempt + 1))
    return "ERROR " + error


def mark(reply: str) -> str:
    found = re.findall(r"MARK:\s*\**\s*(yes|no|unclear)", reply, flags=re.I)
    return found[-1].lower() if found else ""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("--max-tokens", type=int, default=16384)
    parser.add_argument("--audit", type=Path, default=Path("audit"))
    args = parser.parse_args()
    sheet = items(args.audit / "sheet.md")
    out = args.audit / "readers" / f"{args.model}.jsonl"
    out.parent.mkdir(exist_ok=True)
    rows = [json.loads(line) for line in out.read_text().splitlines()] if out.exists() else []
    done = {r["id"]: r for r in rows if r["mark"]}
    todo = [i for i in sorted(sheet) if i not in done]
    with ThreadPoolExecutor(4) as pool:
        replies = pool.map(lambda i: ask(args.model, PROMPT + sheet[i], args.max_tokens), todo)
        for i, reply in zip(todo, replies, strict=True):
            done[i] = {"id": i, "mark": mark(reply), "reply": reply}
    out.write_text("".join(json.dumps(done[i]) + "\n" for i in sorted(done)))
    print(f"{args.model}: {sum(bool(r['mark']) for r in done.values())}/{len(sheet)} marked")


if __name__ == "__main__":
    main()
