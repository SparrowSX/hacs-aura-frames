#!/usr/bin/env python3
"""Find out how the Aura API actually treats display brightness.

The frame model in the unofficial client (github.com/zmanowar/auraframes)
lists four fields -- auto_brightness, min_brightness, max_brightness and an
optional brightness -- but says nothing about their scale, nor whether a
written value survives the frame's own ambient-light loop. This probe
answers that against a real frame, using the integration's own API client so
that whatever it finds applies to the integration too.

Credentials come from the environment and are never printed:

    export AURA_EMAIL='you@example.com'
    export AURA_PASSWORD='...'          # consider a leading space so the
                                        # shell keeps it out of the history
    .venv/bin/python scripts/probe_brightness.py            # read only
    .venv/bin/python scripts/probe_brightness.py --watch    # read only
    .venv/bin/python scripts/probe_brightness.py --visual   # writes
    .venv/bin/python scripts/probe_brightness.py --write    # writes

Plain and --watch never send anything to the frame: they read, and --watch
reports every change someone or something else makes. The Aura app exposes
no brightness control, so the thing to watch for there is the frame writing
its own state back -- when the room light changes, for instance. --visual
and --write do write; both capture the original values first and restore
them in a finally block, including after Ctrl-C.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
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

BRIGHTNESS_FIELDS = (
    "auto_brightness",
    "brightness",
    "min_brightness",
    "max_brightness",
)

# Fields worth hiding even in a debug dump the user may paste somewhere.
SECRET_FIELDS = {
    "auth_token",
    "client_queue_url",
    "contributor_tokens",
    "email_address",
    "frame_queue_url",
    "hw_serial",
    "user",
}


def redact(frame: dict[str, Any]) -> dict[str, Any]:
    """Return the frame with identifying and secret fields masked."""
    return {
        key: "<redacted>" if key in SECRET_FIELDS else value
        for key, value in frame.items()
    }


def brightness_of(frame: dict[str, Any]) -> dict[str, Any]:
    """Return just the brightness fields, missing ones marked."""
    return {key: frame.get(key, "<fehlt>") for key in BRIGHTNESS_FIELDS}


def show(label: str, values: dict[str, Any]) -> None:
    """Print one labelled row of brightness values."""
    rendered = "  ".join(f"{key}={value!r}" for key, value in values.items())
    print(f"  {label:<28} {rendered}")


async def read_back(
    client: AuraClient, frame_id: str, label: str, delay: int
) -> dict[str, Any]:
    """Wait, fetch the frame again and report its brightness fields."""
    if delay:
        print(f"  ... {delay}s warten")
        await asyncio.sleep(delay)
    frame = await client.get_frame(frame_id, ensure_schedule=False)
    show(label, brightness_of(frame))
    return frame


async def probe(args: argparse.Namespace) -> int:
    """Run the probe. Returns a process exit code."""
    email = os.environ.get("AURA_EMAIL")
    password = os.environ.get("AURA_PASSWORD")
    if not email or not password:
        print("AURA_EMAIL und AURA_PASSWORD muessen gesetzt sein.")
        return 2

    async with aiohttp.ClientSession() as session:
        client = AuraClient(session, args.device_id)
        try:
            await client.login(email, password)
        except AuraAuthError as err:
            print(f"Anmeldung fehlgeschlagen: {err}")
            return 1
        print(f"Angemeldet als {email}\n")

        frames = await client.get_frames()
        print(f"{len(frames)} Rahmen im Konto:")
        for item in frames:
            print(f"  {item.get('id')}  {item.get('name')!r}")
        print()

        frame_id = args.frame_id or str(frames[0]["id"])
        frame = await client.get_frame(frame_id)

        print(f"=== Rahmen {frame_id} ===")
        print(f"Felder in der Antwort ({len(frame)}):")
        for key in sorted(frame):
            print(f"  {key}")
        print()

        print("=== Helligkeitsfelder ===")
        show("jetzt", brightness_of(frame))
        missing = [f for f in BRIGHTNESS_FIELDS if f not in frame]
        if missing:
            print(f"\n  ACHTUNG: nicht in der Antwort: {', '.join(missing)}")
            print("  Ohne diese Felder ist eine Helligkeitssteuerung nicht baubar.")
            return 0
        print()

        if args.watch:
            await run_watch(client, frame_id, args)
            return 0

        if not (args.write or args.visual):
            print("Nur gelesen. Fuer die Schreibtests: --write")
            print("Zum Mitschicken der vollen Antwort: --dump")
            if args.dump:
                print()
                print(json.dumps(redact(frame), indent=2, ensure_ascii=False,
                                 sort_keys=True, default=str))
            return 0

        original = {key: frame[key] for key in BRIGHTNESS_FIELDS}
        print(f"Ausgangswerte gesichert: {original}")
        print("Diese werden am Ende zurueckgeschrieben.\n")

        try:
            if args.visual:
                await run_visual(client, frame_id, original, args)
            else:
                await run_experiments(client, frame_id, original, args)
        finally:
            print("\n=== Wiederherstellung ===")
            try:
                await client.update_frame(frame_id, dict(original))
                restored = await client.get_frame(frame_id, ensure_schedule=False)
                show("zurueckgeschrieben", brightness_of(restored))
                if brightness_of(restored) != original:
                    print(f"  WARNUNG: weicht vom Ausgangszustand ab: {original}")
            except (AuraApiError, aiohttp.ClientError) as err:
                print(f"  FEHLGESCHLAGEN: {err}")
                print(f"  Bitte von Hand zuruecksetzen: {original}")

    return 0


async def run_experiments(
    client: AuraClient,
    frame_id: str,
    original: dict[str, Any],
    args: argparse.Namespace,
) -> None:
    """Write brightness twice: once with auto on, once with auto off."""
    low, high = original["min_brightness"], original["max_brightness"]
    target = (low + high) // 2
    if target == original.get("brightness"):
        target = low if target != low else high
    print(f"Zielwert {target} (aus min={low}, max={high})\n")

    print("=== Test 1: brightness schreiben, auto_brightness unveraendert ===")
    print(f"  auto_brightness ist {original['auto_brightness']!r}")
    await client.update_frame(frame_id, {"brightness": target})
    await read_back(client, frame_id, "nach dem Schreiben", 0)
    await read_back(client, frame_id, f"nach {args.short}s", args.short)
    await read_back(client, frame_id, f"nach {args.long}s", args.long - args.short)

    print("\n=== Test 2: auto_brightness aus, dann brightness schreiben ===")
    await client.update_frame(
        frame_id, {"auto_brightness": False, "brightness": target}
    )
    await read_back(client, frame_id, "nach dem Schreiben", 0)
    await read_back(client, frame_id, f"nach {args.short}s", args.short)
    await read_back(client, frame_id, f"nach {args.long}s", args.long - args.short)

    print("\n=== Test 3: Skala ausreizen ===")
    for probe_value in (0, high + 1):
        await client.update_frame(frame_id, {"brightness": probe_value})
        frame = await client.get_frame(frame_id, ensure_schedule=False)
        got = frame.get("brightness")
        verdict = "uebernommen" if got == probe_value else f"geaendert auf {got!r}"
        print(f"  {probe_value!r} geschrieben -> {verdict}")

    # If the frame insists on regulating itself, the band it regulates within
    # is the only thing left to control, so it matters whether it is writable.
    print("\n=== Test 4: Automatik-Band verstellen ===")
    band = {"min_brightness": low + 1, "max_brightness": high - 1}
    await client.update_frame(frame_id, {"auto_brightness": True, **band})
    frame = await read_back(client, frame_id, "nach dem Schreiben", 0)
    for key, wanted in band.items():
        got = frame.get(key)
        verdict = "uebernommen" if got == wanted else f"abgelehnt, steht auf {got!r}"
        print(f"  {key}={wanted} -> {verdict}")


async def run_watch(
    client: AuraClient, frame_id: str, args: argparse.Namespace
) -> None:
    """Poll and report every change, writing nothing at all.

    The Aura app is the one client known to drive the frame correctly, so
    letting it make the changes and watching what lands in the API answers
    what the fields mean and what range they really use -- without guessing
    and without writing anything to the frame.
    """
    interval = max(args.short, 2)
    print("Es wird NICHTS geschrieben. Nur gelesen, alle "
          f"{interval}s, bis du mit Strg-C abbrichst.\n")
    print("Die Aura-App hat keinen Helligkeitsregler, hier geht es also")
    print("darum, ob der RAHMEN selbst etwas zurueckmeldet. Waehrenddessen:")
    print("  1. den Raum abdunkeln oder Licht anschalten")
    print("  2. die Hand vor den Sensor halten")
    print("  3. den Rahmen ueber Gesten bedienen, falls er das kann")
    print("Meldet sich hier nie etwas, schreibt der Rahmen nichts zurueck.\n")

    started = asyncio.get_running_loop().time()
    previous: dict[str, Any] | None = None
    while True:
        frame = await client.get_frame(frame_id, ensure_schedule=False)
        current = brightness_of(frame)
        if current != previous:
            elapsed = asyncio.get_running_loop().time() - started
            show(f"t+{elapsed:.0f}s", current)
            previous = current
        await asyncio.sleep(interval)


def ask(question: str) -> str:
    """Ask the person running this what the frame is doing."""
    return input(f"  >>> {question} ").strip().lower()


async def run_visual(
    client: AuraClient,
    frame_id: str,
    original: dict[str, Any],
    args: argparse.Namespace,
) -> None:
    """Find out whether the frame acts on what the API stores.

    The API accepts and echoes any value, so reading it back proves nothing.
    Only the display can say whether a write had an effect, which means the
    person at the frame is the instrument here.
    """
    print("Stell dich so hin, dass du den Rahmen sehen kannst.")
    print("Er darf nicht schlafen -- notfalls vorher einschalten.\n")
    input("  >>> Enter, wenn du den Rahmen im Blick hast ")

    if args.part in ("a", "all"):
        await visual_part_a(client, frame_id, args)
    if args.part in ("b", "all"):
        await visual_part_b(client, frame_id, args)
    if args.part in ("c", "all"):
        await visual_part_c(client, frame_id, args)
    if args.part in ("d", "all"):
        await visual_part_d(client, frame_id, args)


async def visual_part_a(
    client: AuraClient, frame_id: str, args: argparse.Namespace
) -> None:
    """Write four absolute values and ask what the display did."""
    print("\n=== Teil A: reagiert das Display ueberhaupt? ===")
    seen: dict[int, str] = {}
    for value in (0, 64, 128, 255):
        await client.update_frame(
            frame_id, {"auto_brightness": False, "brightness": value}
        )
        await asyncio.sleep(args.short)
        seen[value] = ask(f"brightness={value} geschrieben. Wie hell ist er? "
                          "(aus/dunkel/mittel/hell) ")

    print("\n  Beobachtet:")
    for value, answer in seen.items():
        print(f"    {value:>3} -> {answer or '(keine Angabe)'}")
    if len(set(seen.values())) == 1:
        print("  ==> Keine Reaktion. Der Rahmen ignoriert das Feld.")
    else:
        print("  ==> Das Display folgt dem Wert.")


async def visual_part_b(
    client: AuraClient, frame_id: str, args: argparse.Namespace
) -> None:
    """Turn the regulation on and see whether it moves the stored value."""
    print("\n=== Teil B: was macht die Automatik? ===")
    await client.update_frame(
        frame_id, {"auto_brightness": True, "brightness": 64}
    )
    print("  auto_brightness=True und brightness=64 geschrieben.")
    after_write = await read_back(client, frame_id, "sofort", 0)
    later = await read_back(client, frame_id, f"nach {args.long}s", args.long)

    if after_write.get("brightness") != later.get("brightness"):
        print("  ==> Die Automatik hat den Wert veraendert.")
    else:
        print("  ==> Der gespeicherte Wert blieb stehen.")
    ask("Hat sich die Helligkeit am Rahmen zwischendurch geaendert? (ja/nein) ")


async def visual_part_c(
    client: AuraClient, frame_id: str, args: argparse.Namespace
) -> None:
    """Pin the regulation band and see whether the panel follows.

    The board's device tree drives the backlight over PWM with
    lcd_pwm_max_limit = 255, the same ceiling the app's model uses, so 1 and
    255 are the real hardware extremes here.
    """
    # The regulating loop runs on the frame, so if any of these four fields
    # reaches the hardware it is most likely the band the loop is allowed to
    # move in. Pinning min and max to the same low value should force a dim
    # display no matter how bright the room is -- a far sharper test than
    # writing an absolute brightness the loop may simply recompute.
    print("\n=== Teil C: greifen min/max als Grenzen der Regelung? ===")
    bands: dict[str, str] = {}
    for label, band in (
        ("Band auf 1", {"min_brightness": 1, "max_brightness": 1}),
        ("Band auf 255", {"min_brightness": 255, "max_brightness": 255}),
    ):
        await client.update_frame(frame_id, {"auto_brightness": True, **band})
        print(f"  {label}: {band}, {args.long}s Bedenkzeit")
        await asyncio.sleep(args.long)
        bands[label] = ask("Wie hell ist der Rahmen jetzt? "
                           "(aus/dunkel/mittel/hell) ")

    print("\n  Beobachtet:")
    for label, answer in bands.items():
        print(f"    {label:<14} -> {answer or '(keine Angabe)'}")
    if len(set(bands.values())) == 1:
        print("  ==> Auch min/max wirken nicht. Damit ist das Thema erledigt.")
    else:
        print("  ==> Die Grenzen greifen! Steuerbar ist dann das Band, nicht")
        print("      der Absolutwert -- zwei number-Entitaeten statt einer.")


async def visual_part_d(
    client: AuraClient, frame_id: str, args: argparse.Namespace
) -> None:
    """Set the band, then make the ambient light change.

    The board wires all three light sensors to an interrupt line (ls_int,
    PH13), and both the APDS9306 and the STK3x3x fire on a threshold rather
    than being polled. So the frame most likely recomputes its backlight only
    when the room light actually changes -- which would explain why a written
    band appears to do nothing while the lighting stays put, and why the app
    preview turned dark long afterwards.
    """
    print("\n=== Teil D: greifen die Grenzen nach einer Lichtaenderung? ===")
    print("Halte eine Lampe oder deine Hand bereit: nach jedem Schreibvorgang")
    print("musst du die Beleuchtung am Rahmen spuerbar aendern.\n")

    results: dict[str, str] = {}
    for label, value in (("dunkel", 1), ("hell", 255)):
        await client.update_frame(
            frame_id,
            {
                "auto_brightness": True,
                "min_brightness": value,
                "max_brightness": value,
            },
        )
        print(f"  Band auf {value} geschrieben.")
        ask("Aendere jetzt das Licht: Lampe an/aus, oder die Hand einige "
            "Sekunden ueber den Sensor und wieder weg. Enter, wenn erledigt. ")
        print(f"  ... {args.short}s Reaktionszeit")
        await asyncio.sleep(args.short)
        results[label] = ask("Wie hell ist der Rahmen jetzt? "
                             "(aus/dunkel/mittel/hell) ")

    print("\n  Beobachtet:")
    for label, answer in results.items():
        print(f"    Band {label:<7} -> {answer or '(keine Angabe)'}")
    if len(set(results.values())) == 1:
        print("  ==> Auch nach Lichtwechsel keine Reaktion.")
    else:
        print("  ==> Bestaetigt: die Grenzen greifen, aber erst wenn der")
        print("      Lichtsensor ausloest. Steuerbar ist das Band.")


def main() -> int:
    """Parse arguments and run the probe."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frame-id", help="sonst wird der erste Rahmen genommen")
    parser.add_argument(
        "--device-id",
        default="AURA-PROBE-0000-0000-000000000000",
        help="Geraetekennung fuer die Anmeldung",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Schreibtests durchfuehren (setzt am Ende zurueck)",
    )
    parser.add_argument("--dump", action="store_true", help="volle Antwort ausgeben")
    parser.add_argument(
        "--watch",
        action="store_true",
        help="nur lesen und Aenderungen melden, waehrend du die App bedienst",
    )
    parser.add_argument(
        "--visual",
        action="store_true",
        help="mit Blick auf den Rahmen pruefen, ob er die Werte umsetzt",
    )
    parser.add_argument(
        "--part",
        choices=["a", "b", "c", "d", "all"],
        default="all",
        help="welcher Teil von --visual laufen soll (Standard: alle)",
    )
    parser.add_argument("--short", type=int, default=5, help="erste Wartezeit")
    parser.add_argument("--long", type=int, default=60, help="zweite Wartezeit")
    args = parser.parse_args()

    try:
        return asyncio.run(probe(args))
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
