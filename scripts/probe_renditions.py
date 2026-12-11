#!/usr/bin/env python3
"""Find out which rendition of a photo the Aura API actually offers.

The image entity in PR #1 derives the asset key from ``frame_model()``, which
returns ``model`` or ``display_aspect_ratio``. The test fixtures of this
repository say that field reads ``16:10``, while the PR assumes
``landscape_16_10`` -- and only one of the two can form an existing key like
``landscape_16_10_url``. This reads a real frame and reports both halves of
the question: what the frame says its aspect ratio is, and which ``*_url``
fields its current photo carries.

This writes NOTHING: it logs in, reads the frame once and prints what it
found. Credentials come from the environment and are never printed, and URLs
are shortened to host plus file name so the output can be pasted anywhere:

    export AURA_EMAIL='du@example.com'
    export AURA_PASSWORD='...'          # ein fuehrendes Leerzeichen haelt es
                                        # aus der Shell-History heraus
    .venv/bin/python scripts/probe_renditions.py
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.aura_frames.api import (  # noqa: E402
    AuraApiError,
    AuraAuthError,
    AuraClient,
)
from custom_components.aura_frames.coordinator import frame_model  # noqa: E402


def short(value: Any) -> str:
    """Return a URL as host plus file name, without any signing query."""
    if not isinstance(value, str) or not value.startswith("http"):
        return repr(value)
    parts = urlsplit(value)
    name = parts.path.rsplit("/", 1)[-1] or "/"
    return f"{parts.netloc}/.../{name}" + (" ?<query>" if parts.query else "")


def report_asset(label: str, asset: dict[str, Any]) -> None:
    """Print every field of an asset that looks like a rendition."""
    print(f"\n{label}:")
    urls = {k: v for k, v in asset.items() if k.endswith("_url")}
    if not urls:
        print("  kein einziges *_url-Feld")
    for key, value in sorted(urls.items()):
        print(f"  {key:<28} {short(value)}")
    other = sorted(k for k in asset if not k.endswith("_url"))
    print(f"  uebrige Felder: {', '.join(other) or '-'}")


async def probe(frame_id: str | None, device_id: str) -> int:
    """Read one frame and report what its current photo offers."""
    email = os.environ.get("AURA_EMAIL")
    password = os.environ.get("AURA_PASSWORD")
    if not email or not password:
        print("AURA_EMAIL und AURA_PASSWORD setzen.", file=sys.stderr)
        return 2

    async with aiohttp.ClientSession() as session:
        client = AuraClient(session, device_id)
        try:
            await client.login(email, password)
            if not frame_id:
                frames = await client.get_frames()
                if not frames:
                    print("Dieses Konto hat keinen Rahmen.", file=sys.stderr)
                    return 1
                frame_id = str(frames[0].get("id"))
            frame = await client.get_frame(frame_id)
        except AuraAuthError as err:
            print(f"Anmeldung fehlgeschlagen: {err}", file=sys.stderr)
            return 1
        except AuraApiError as err:
            print(f"API-Fehler: {err}", file=sys.stderr)
            return 1

    print(f"Rahmen {frame_id} ({frame.get('name')!r})")
    print(f"  model                        {frame.get('model')!r}")
    print(f"  display_aspect_ratio         {frame.get('display_aspect_ratio')!r}")

    asset = (frame.get("last_impression") or {}).get("asset")
    if not isinstance(asset, dict):
        print("\nlast_impression traegt kein Asset -- zeigt der Rahmen gerade?")
        return 1
    report_asset("last_impression.asset", asset)

    recent = frame.get("recent_assets") or frame.get("assets") or []
    if isinstance(recent, list) and recent and isinstance(recent[0], dict):
        report_asset("erstes recent_asset (Gegenprobe)", recent[0])

    # The verdict: exactly what the entity in PR #1 would look up, and
    # whether the answer is a URL or the thumbnail fallback.
    wanted = f"{frame_model(frame)}_url"
    print(f"\nPR #1 sucht {wanted!r}")
    if wanted in asset:
        print("  -> vorhanden, die Rendition greift")
    else:
        print("  -> fehlt, es gaebe immer nur thumbnail_url")
    return 0


def main() -> int:
    """Parse arguments and run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frame-id", help="sonst wird der erste Rahmen genommen")
    parser.add_argument(
        "--device-id",
        default="AURA-PROBE-0000-0000-000000000000",
        help="Geraetekennung fuer die Anmeldung",
    )
    args = parser.parse_args()
    return asyncio.run(probe(args.frame_id, args.device_id))


if __name__ == "__main__":
    sys.exit(main())
