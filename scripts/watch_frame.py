#!/usr/bin/env python3
"""Find out what makes the frame restart, by measuring instead of guessing.

The frame restarts sporadically and shows its pairing code, and it stops as
soon as the integration is disabled. Storing the session and polling five
times less often changed nothing, so neither the login nor the request rate
alone explains it. What is left is to watch the frame's own record while
varying the one thing under our control -- how often we ask for it.

This writes NOTHING. It logs in once, then reads the frame record and logs
every field that changes, in alternating windows:

    schnell   polled every --fast seconds
    still     polled every --quiet seconds

If the restarts cluster in the fast windows, the request rate is what knocks
the frame over. If they fall in both alike, the rate is not the point. If
none happen at all while this runs, the integration does something to the
frame that this script does not -- and the display switch is the only thing
in it that writes.

Restarts are detected from the frame's own heartbeat: frame_environment
carries last_online_at, which stops advancing while the frame is down. The
age of that heartbeat is logged on every poll, so the normal cadence is
visible and --offline-after can be set against it.

    export AURA_EMAIL='du@example.com'
    export AURA_PASSWORD='...'          # ein fuehrendes Leerzeichen haelt es
                                        # aus der Shell-History heraus
    .venv/bin/python scripts/watch_frame.py --frame-id 12345

Disable the integration in Home Assistant first, otherwise its polling is in
the measurement too. Press Enter whenever you see the pairing code: that
writes a marker into the log. Ctrl-C prints the summary.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.aura_frames.api import (  # noqa: E402
    AuraApiError,
    AuraAuthError,
    AuraClient,
)

# Fields worth hiding even in a log the user may paste somewhere.
SECRET_FIELDS = {
    "auth_token",
    "client_queue_url",
    "contributor_tokens",
    "email_address",
    "frame_queue_url",
    "hw_serial",
    "user",
}

FAST = "schnell"
QUIET = "still"


def now() -> datetime:
    """Return the current time, in UTC."""
    return datetime.now(timezone.utc)


def clock(moment: datetime) -> str:
    """Return a local wall-clock time, for reading."""
    return moment.astimezone().strftime("%H:%M:%S")


def parse_time(value: Any) -> datetime | None:
    """Return an API timestamp as a datetime, or None if it is not one."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def flatten(frame: dict[str, Any]) -> dict[str, Any]:
    """Return the record one level deep, with the secrets masked.

    A queue URL is masked but still compared: whether it *changes* is the
    interesting part, and that survives masking as long as the mask carries
    the value's fingerprint.
    """
    flat: dict[str, Any] = {}

    def put(key: str, value: Any) -> None:
        if key.split(".")[-1] in SECRET_FIELDS:
            value = f"<redacted:{hash(repr(value)) & 0xFFFF:04x}>"
        flat[key] = value

    for key, value in frame.items():
        if isinstance(value, dict) and key not in SECRET_FIELDS:
            for sub, subvalue in value.items():
                put(f"{key}.{sub}", subvalue)
        else:
            put(key, value)
    return flat


class Watcher:
    """Keeps the state between polls and writes the log."""

    def __init__(self, log_path: Path, offline_after: int) -> None:
        """Initialize the watcher."""
        self._log = log_path.open("a", encoding="utf-8")
        self._offline_after = offline_after
        self._previous: dict[str, Any] = {}
        self._offline_since: datetime | None = None
        self._outages: list[tuple[datetime, float, str]] = []
        self._polls: dict[str, int] = {FAST: 0, QUIET: 0}
        self._marks: list[tuple[datetime, str]] = []

    def write(self, event: str, **fields: Any) -> None:
        """Append one line to the log file."""
        record = {"at": now().isoformat(), "event": event, **fields}
        self._log.write(json.dumps(record, default=str, ensure_ascii=False))
        self._log.write("\n")
        self._log.flush()

    def mark(self, note: str) -> None:
        """Record what the person at the frame just saw."""
        moment = now()
        self._marks.append((moment, note))
        self.write("mark", note=note)
        print(f"  {clock(moment)}  >>> notiert: {note or 'Einrichtungscode'}")

    def poll(self, phase: str, frame: dict[str, Any]) -> None:
        """Record one reading and report what changed since the last."""
        moment = now()
        self._polls[phase] += 1
        flat = flatten(frame)

        heartbeat = parse_time(flat.get("frame_environment.last_online_at"))
        age = (moment - heartbeat).total_seconds() if heartbeat else None
        self._check_heartbeat(moment, heartbeat, age, phase)

        if not self._previous:
            self.write("start", phase=phase, fields=sorted(flat))
            print(f"  {clock(moment)}  {phase:<8} {len(flat)} Felder gelesen")
        else:
            changed = {
                key: [self._previous.get(key), value]
                for key, value in flat.items()
                if repr(self._previous.get(key)) != repr(value)
            }
            gone = [key for key in self._previous if key not in flat]
            if changed or gone:
                self.write(
                    "change", phase=phase, changed=changed, gone=gone, age=age
                )
                for key, (before, after) in changed.items():
                    print(
                        f"  {clock(moment)}  {phase:<8} {key}: "
                        f"{before!r} -> {after!r}"
                    )
                for key in gone:
                    print(f"  {clock(moment)}  {phase:<8} {key} fehlt jetzt")
            else:
                self.write("poll", phase=phase, age=age)

        self._previous = flat

    def _check_heartbeat(
        self,
        moment: datetime,
        heartbeat: datetime | None,
        age: float | None,
        phase: str,
    ) -> None:
        """Turn a stalled heartbeat into an outage, and back."""
        if age is None:
            return

        if age > self._offline_after and self._offline_since is None:
            self._offline_since = heartbeat
            self.write("offline", phase=phase, since=heartbeat, age=age)
            print(
                f"  {clock(moment)}  {phase:<8} !!! kein Lebenszeichen seit "
                f"{age:.0f}s (seit {clock(heartbeat)})"
            )
        elif age <= self._offline_after and self._offline_since is not None:
            outage = (heartbeat - self._offline_since).total_seconds()
            self._outages.append((self._offline_since, outage, phase))
            self._offline_since = None
            self.write("online", phase=phase, outage=outage)
            print(
                f"  {clock(moment)}  {phase:<8} +++ wieder da, "
                f"Ausfall {outage:.0f}s"
            )

    def summary(self) -> None:
        """Print what the run measured."""
        print("\n=== Zusammenfassung ===")
        for phase in (FAST, QUIET):
            outages = [entry for entry in self._outages if entry[2] == phase]
            print(
                f"  {phase:<8} {self._polls[phase]:>4} Abfragen, "
                f"{len(outages)} Ausfaelle"
            )
        if self._outages:
            print("\n  Ausfaelle:")
            for started, seconds, phase in self._outages:
                print(f"    {clock(started)}  {seconds:>5.0f}s  ({phase})")
        if self._marks:
            print("\n  Beobachtet:")
            for moment, note in self._marks:
                print(f"    {clock(moment)}  {note or 'Einrichtungscode'}")

        fast = sum(1 for entry in self._outages if entry[2] == FAST)
        quiet = sum(1 for entry in self._outages if entry[2] == QUIET)
        print()
        if not self._outages and not self._marks:
            print("  ==> Nichts passiert. Dann liegt es nicht am Abfragen:")
            print("      als Naechstes den Display-Schalter verdaechtigen,")
            print("      er ist das Einzige, was zum Rahmen schreibt.")
        elif fast and not quiet:
            print("  ==> Nur waehrend der schnellen Fenster. Die Abfragerate")
            print("      ist der Ausloeser; das Intervall muss weiter hoch.")
        elif quiet and not fast:
            print("  ==> Ausgerechnet in den stillen Fenstern. Dann haengt es")
            print("      nicht an der Rate -- Logdatei ansehen.")
        else:
            print("  ==> In beiden Fenstern. Die Rate ist es also nicht.")

    def close(self) -> None:
        """Close the log file."""
        self._log.close()


async def read_marks(watcher: Watcher) -> None:
    """Turn every Enter on the keyboard into a marker in the log."""
    while True:
        line = await asyncio.to_thread(sys.stdin.readline)
        if not line:
            return
        watcher.mark(line.strip())


async def watch(args: argparse.Namespace) -> int:
    """Run the watcher. Returns a process exit code."""
    email = os.environ.get("AURA_EMAIL")
    password = os.environ.get("AURA_PASSWORD")
    if not email or not password:
        print("AURA_EMAIL und AURA_PASSWORD muessen gesetzt sein.")
        return 2

    log_path = Path(args.log)
    watcher = Watcher(log_path, args.offline_after)

    async with aiohttp.ClientSession() as session:
        client = AuraClient(session, args.device_id)
        try:
            await client.login(email, password)
        except AuraAuthError as err:
            print(f"Anmeldung fehlgeschlagen: {err}")
            return 1

        frame_id = args.frame_id
        if frame_id is None:
            frames = await client.get_frames()
            frame_id = str(frames[0]["id"])
            print(f"Kein --frame-id angegeben, nehme {frame_id}.")

        print(f"Beobachte Rahmen {frame_id}, Log: {log_path}")
        print(
            f"Fenster von {args.window // 60} Minuten, abwechselnd alle "
            f"{args.fast}s und alle {args.quiet}s."
        )
        print("Es wird NICHTS geschrieben.")
        print("Deaktiviere die Integration, sonst misst du sie mit.")
        print("Enter druecken, sobald du den Einrichtungscode siehst.")
        print("Ctrl-C beendet und fasst zusammen.\n")
        watcher.write("run", frame_id=frame_id, fast=args.fast,
                      quiet=args.quiet, window=args.window)

        marks = asyncio.create_task(read_marks(watcher))
        started = now()
        phase_before: str | None = None
        try:
            while True:
                elapsed = (now() - started).total_seconds()
                phase = FAST if int(elapsed // args.window) % 2 == 0 else QUIET
                if phase != phase_before:
                    print(f"\n--- Fenster: {phase} ---")
                    watcher.write("phase", phase=phase)
                    phase_before = phase

                try:
                    frame = await client.get_frame(
                        frame_id,
                        include_recent_assets=False,
                        ensure_schedule=False,
                    )
                except (AuraApiError, aiohttp.ClientError) as err:
                    watcher.write("error", message=str(err))
                    print(f"  {clock(now())}  Fehler: {err}")
                else:
                    watcher.poll(phase, frame)

                await asyncio.sleep(args.fast if phase == FAST else args.quiet)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            marks.cancel()
            watcher.summary()
            watcher.close()

    return 0


def main() -> int:
    """Parse arguments and run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frame-id", help="sonst wird der erste Rahmen genommen")
    parser.add_argument(
        "--device-id",
        default="AURA-WATCH-0000-0000-000000000000",
        help="Geraetekennung fuer die Anmeldung",
    )
    parser.add_argument(
        "--fast", type=int, default=30, help="Abstand im schnellen Fenster"
    )
    parser.add_argument(
        "--quiet", type=int, default=300, help="Abstand im stillen Fenster"
    )
    parser.add_argument(
        "--window",
        type=int,
        default=1800,
        help="Laenge eines Fensters in Sekunden",
    )
    parser.add_argument(
        "--offline-after",
        type=int,
        default=240,
        help="ab welchem Alter des Lebenszeichens der Rahmen als weg gilt",
    )
    parser.add_argument(
        "--log", default="frame-watch.jsonl", help="Logdatei (JSON Lines)"
    )
    args = parser.parse_args()

    try:
        return asyncio.run(watch(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
