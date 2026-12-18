"""Rule-based parsing of pasted WhatsApp diesel messages (no AI)."""

from __future__ import annotations

import re

from destinations import DestinationMatcher
from models import DriverBlock, Norm, Trip, UnmatchedLine
from textutils import WAIT_RE, is_backload_line

EXTRA_WORDS = re.compile(r"\b(received|return|mrv|miv|oct)\b", re.I)
DRIVER_LINE = re.compile(
    r"^(?P<name>[A-Za-z][A-Za-z .'\-]*?)\s+"
    r"(?P<liters>\d+(?:\.\d+)?)\s*(?:liters?|litres?|ltrs?|l)\b",
    re.I,
)


def match_route(destination: str, norms: list[Norm]) -> str | None:
    """Match a destination to a route via exact name, alias, then fuzzy match."""
    match = DestinationMatcher.from_norms(norms).match(destination)
    return match.route if match else None


def parse_local(
    raw_text: str, norms: list[Norm]
) -> tuple[list[DriverBlock], list[str], list[UnmatchedLine]]:
    """
    Parse pasted WhatsApp text using rules only.

    Returns (driver blocks, extra-info lines, unmatched trip lines).
    """
    drivers: list[DriverBlock] = []
    extras: list[str] = []
    unmatched: list[UnmatchedLine] = []
    current: DriverBlock | None = None
    last_trip: Trip | None = None
    matcher = DestinationMatcher.from_norms(norms)

    for raw_line in str(raw_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue

        lower = line.lower()

        # Extra info is shown in the UI but never used in the calculation.
        if EXTRA_WORDS.search(lower):
            if current:
                current.extras.append(line)
            else:
                extras.append(line)
            continue

        # A Back Load line is not a separate trip; mark the trip above it.
        if is_backload_line(line):
            if last_trip is not None:
                last_trip.has_backload = True
            continue

        # Waiting time is attached to the trip above it.
        wait_match = WAIT_RE.search(line)
        if wait_match:
            if last_trip is not None:
                last_trip.wait_hours += float(wait_match.group(1))
            else:
                extras.append(line)  # no trip above: show it, but do not calculate
            continue

        # A "Name <liters> liter" line starts a new driver block.
        driver_match = DRIVER_LINE.match(line)
        if driver_match:
            current = DriverBlock(
                name=driver_match.group("name").strip(),
                actual=float(driver_match.group("liters")),
            )
            drivers.append(current)
            last_trip = None  # never attach a back load across two drivers
            continue

        # Trip lines: "<place> to <destination>" (including "Alain ... to ...").
        if " to " in lower:
            destination = re.split(r"\s+to\s+", line, flags=re.I, maxsplit=1)[-1].strip()
            trip = Trip(raw_line=line, destination=destination)
            last_trip = trip  # later back-load / wait lines attach here
            match = matcher.match(destination)
            if match:
                trip.route = match.route
                trip.match_method = match.method
            else:
                unmatched.append(
                    UnmatchedLine(
                        line=line,
                        destination=destination,
                        driver=current.name if current else "",
                        trip=trip if current else None,
                    )
                )
            if current:
                current.trips.append(trip)
            continue

        # Anything else we don't understand is offered for manual fixing.
        unmatched.append(
            UnmatchedLine(line=line, destination=line, driver=current.name if current else "")
        )

    return drivers, extras, unmatched
