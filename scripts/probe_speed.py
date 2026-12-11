#!/usr/bin/env python3
"""Find out whether the Aura API reports how fast a frame cycles photos.

The image entity can only be as fresh as the poll that feeds it, and how
short that poll has to be depends on how often the frame moves on by itself.
The Aura app lets that be set -- the question is whether the API says it, and
under which name: the debug line of the integration shows ``default_speed:
None``, so if the value exists it either sits in a nested part of the record
or carries a name nobody has looked at yet.

This writes NOTHING: it logs in, reads the frame once and prints the fields
that could hold a cycle time. Three reports, narrowing down:

  1. every scalar whose *name* sounds like a duration,
  2. every number that *equals* the value you are looking for (--seconds),
     whatever it is called -- the honest test, since a setting just changed
     in the app is the one number that moved,
  3. with --all, every scalar in the record, for reading by eye.

Credentials come from the environment and are never printed:

    export AURA_EMAIL='du@example.com'
    export AURA_PASSWORD='...'          # ein fuehrendes Leerzeichen haelt es
                                        # aus der Shell-History heraus
    .venv/bin/python scripts/probe_speed.py --seconds 600
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from pathlib import Path
from typing import Any

import aiohttp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.aura_frames.api import (  # noqa: E402
    AuraApiError,
    AuraAuthError,
    AuraClient,
)

# Anything that looks like a credential, an address or a link is left out:
# this output gets pasted into a chat.
HIDDEN = ("token", "secret", "password", "email", "url", "key", "auth")

# Photo lists are long and hold nothing about the pace of the slideshow.
SKIPPED = ("recent_assets", "assets", "impressions", "shared_albums", "albums")

# Names that could plausibly carry a cycle time.
SOUNDS_LIKE_TIME = re.compile(
    r"speed|duration|interval|delay|cycle|slide|transition|advance|period"
    r"|rotat|pace|dwell|linger|frequency|seconds|minutes",
    re.IGNORECASE,
)


def walk(value: Any, path: str = "") -> dict[str, Any]:
    """Return every scalar in a nested record, keyed by its dotted path."""
    found: dict[str, Any] = {}
    if isinstance(value, dict):
        for name, item in value.items():
            if name in SKIPPED:
                continue
            here = f"{path}.{name}" if path else str(name)
            if any(word in str(name).lower() for word in HIDDEN):
                continue
            found.update(walk(item, here))
    elif isinstance(value, list):
        # Only the first element: a list of like-shaped records says its
        # field names once.
        if value:
            found.update(walk(value[0], f"{path}[0]"))
    elif isinstance(value, (bool, int, float, str, type(None))):
        found[path] = value
    return found


def numbers_equal_to(scalars: dict[str, Any], wanted: float) -> dict[str, Any]:
    """Return the fields holding the wanted number, as seconds or minutes."""
    hits = {}
    for path, value in scalars.items():
        if isinstance(value, bool) or value is None:
            continue
        number: float | None = None
        if isinstance(value, (int, float)):
            number = float(value)
        elif isinstance(value, str) and re.fullmatch(r"\d+(\.\d+)?", value):
            number = float(value)
        if number is None:
            continue
        if number in (wanted, wanted / 60, wanted * 1000):
            hits[path] = value
    return hits


def report(
    label: str, hits: dict[str, Any], sources: dict[str, str] | None = None
) -> None:
    """Print a block of findings, with where each field came from.

    The endpoint matters as much as the value: the polling path reads only
    ``/frames/<id>.json``, so a field that lives in the frame list alone is
    one the coordinator would never see again after the first fetch.
    """
    print(f"\n{label}:")
    if not hits:
        print("  nichts")
        return
    width = max(len(path) for path in hits)
    for path, value in sorted(hits.items()):
        where = f"  [{sources[path]}]" if sources and path in sources else ""
        print(f"  {path:<{width}}  {value!r}{where}")


async def probe(frame_id: str | None, device_id: str, seconds: float, show_all: bool) -> int:
    """Read one frame and report what could be its cycle time."""
    email = os.environ.get("AURA_EMAIL")
    password = os.environ.get("AURA_PASSWORD")
    if not email or not password:
        print("AURA_EMAIL und AURA_PASSWORD setzen.", file=sys.stderr)
        return 2

    async with aiohttp.ClientSession() as session:
        client = AuraClient(session, device_id)
        try:
            await client.login(email, password)
            frames = await client.get_frames()
            if not frame_id:
                if not frames:
                    print("Dieses Konto hat keinen Rahmen.", file=sys.stderr)
                    return 1
                frame_id = str(frames[0].get("id"))
            # Both halves of what the integration sees: the single-frame
            # endpoint and the entry in the list, which carries fields the
            # other one omits.
            single = await client.get_frame(
                frame_id, include_recent_assets=False, ensure_schedule=False
            )
            listed = next(
                (item for item in frames if str(item.get("id")) == frame_id), {}
            )
        except AuraAuthError as err:
            print(f"Anmeldung fehlgeschlagen: {err}", file=sys.stderr)
            return 1
        except AuraApiError as err:
            print(f"API-Fehler: {err}", file=sys.stderr)
            return 1

    from_single = walk(single)
    from_listed = walk(listed)
    scalars = {**from_listed, **from_single}
    sources = {
        path: (
            "beide"
            if path in from_single and path in from_listed
            else "nur /frames/<id>.json"
            if path in from_single
            else "nur /frames.json"
        )
        for path in scalars
    }
    print(f"Rahmen {frame_id} ({single.get('name') or listed.get('name')!r})")
    print(f"  Felder gelesen: {len(scalars)}")

    report(
        "Namen, die nach einer Dauer klingen",
        {p: v for p, v in scalars.items() if SOUNDS_LIKE_TIME.search(p)},
        sources,
    )
    report(
        f"Zahlen, die {seconds:g} s entsprechen (auch als Minuten oder ms)",
        numbers_equal_to(scalars, seconds),
        sources,
    )
    if show_all:
        report("alle Skalare", scalars, sources)
    return 0


def main() -> int:
    """Parse arguments and run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frame-id", help="sonst wird der erste Rahmen genommen")
    parser.add_argument(
        "--seconds",
        type=float,
        default=600.0,
        help="die in der App eingestellte Wechselzeit in Sekunden (Standard 600)",
    )
    parser.add_argument(
        "--all", action="store_true", help="jeden Skalar des Datensatzes ausgeben"
    )
    parser.add_argument(
        "--device-id",
        default="AURA-PROBE-0000-0000-000000000000",
        help="Geraetekennung fuer die Anmeldung",
    )
    args = parser.parse_args()
    return asyncio.run(probe(args.frame_id, args.device_id, args.seconds, args.all))


if __name__ == "__main__":
    sys.exit(main())
