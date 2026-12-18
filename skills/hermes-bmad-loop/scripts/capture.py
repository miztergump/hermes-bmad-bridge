#!/usr/bin/env python3
"""Capture structured, redacted Hermes BMad Loop episodes."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
PHASES = {"understand", "plan", "implement", "review", "verify", "promote", "complete"}
KINDS = {"observation", "decision", "command", "user_correction", "evidence", "outcome"}
STATUSES = {"in_progress", "succeeded", "blocked", "cancelled"}
SOURCES = {"bmad-method", "bmad-loop"}

SECRET_PATTERNS = (
    re.compile(
        r"(?i)(api[_-]?key|token|secret|password|authorization)"
        r"(\s*[:=]\s*)(?:bearer\s+)?[^\s,;]+"
    ),
    re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]+"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----.*?-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", re.DOTALL),
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def redact(value: str) -> str:
    result = value
    for pattern in SECRET_PATTERNS:
        if pattern.pattern.startswith("(?i)(api"):
            result = pattern.sub(r"\1\2[REDACTED]", result)
        else:
            result = pattern.sub("[REDACTED]", result)
    return result


def episode_id(goal: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", goal.lower()).strip("-")[:40] or "episode"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{slug}"


def valid_episode_id(value: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value))


def atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_episode(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Episode does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Episode is not valid JSON: {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("Episode root must be a JSON object")
    return payload


def validate_episode(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    required = ("schema_version", "episode_id", "source", "goal", "status", "started_at", "events")
    for key in required:
        if key not in payload:
            errors.append(f"missing required field: {key}")
    if payload.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version must be 1")
    if payload.get("source") not in SOURCES:
        errors.append("source must be bmad-method or bmad-loop")
    if payload.get("status") not in STATUSES:
        errors.append("status is invalid")
    if not isinstance(payload.get("goal"), str) or not payload["goal"].strip():
        errors.append("goal must be a non-empty string")
    events = payload.get("events")
    if not isinstance(events, list):
        errors.append("events must be an array")
        return errors
    for index, event in enumerate(events):
        prefix = f"events[{index}]"
        if not isinstance(event, dict):
            errors.append(f"{prefix} must be an object")
            continue
        for key in ("timestamp", "phase", "kind", "summary"):
            if key not in event:
                errors.append(f"{prefix} missing {key}")
        if event.get("phase") not in PHASES:
            errors.append(f"{prefix}.phase is invalid")
        if event.get("kind") not in KINDS:
            errors.append(f"{prefix}.kind is invalid")
        if not isinstance(event.get("summary"), str) or not event["summary"].strip():
            errors.append(f"{prefix}.summary must be non-empty")
    return errors


def command_start(args: argparse.Namespace) -> int:
    root = Path(args.training_root).expanduser()
    ident = args.episode_id or episode_id(args.goal)
    if not valid_episode_id(ident):
        raise ValueError("episode id must contain only lowercase letters, digits, and hyphens")
    episode_dir = root / "episodes" / ident
    episode_path = episode_dir / "episode.json"
    if episode_path.exists():
        raise ValueError(f"Episode already exists: {episode_path}")
    payload = {
        "schema_version": SCHEMA_VERSION,
        "episode_id": ident,
        "source": args.source,
        "goal": redact(args.goal),
        "status": "in_progress",
        "started_at": utc_now(),
        "events": [],
    }
    atomic_write(episode_path, payload)
    print(episode_path)
    return 0


def command_append(args: argparse.Namespace) -> int:
    path = Path(args.episode).expanduser()
    payload = load_episode(path)
    event = {
        "timestamp": utc_now(),
        "phase": args.phase,
        "kind": args.kind,
        "summary": redact(args.summary),
    }
    for key in ("evidence", "command", "outcome"):
        value = getattr(args, key)
        if value:
            event[key] = redact(value)
    if args.human:
        event["human"] = True
    payload.setdefault("events", []).append(event)
    errors = validate_episode(payload)
    if errors:
        raise ValueError("; ".join(errors))
    atomic_write(path, payload)
    print(f"Appended {args.phase}/{args.kind} to {path}")
    return 0


def command_finish(args: argparse.Namespace) -> int:
    path = Path(args.episode).expanduser()
    payload = load_episode(path)
    payload["status"] = args.status
    payload["finished_at"] = utc_now()
    payload["outcome"] = redact(args.outcome)
    errors = validate_episode(payload)
    if errors:
        raise ValueError("; ".join(errors))
    atomic_write(path, payload)
    print(f"Finished {path} with status {args.status}")
    return 0


def command_validate(args: argparse.Namespace) -> int:
    path = Path(args.episode).expanduser()
    payload = load_episode(path)
    errors = validate_episode(payload)
    if errors:
        raise ValueError("; ".join(errors))
    print(f"Valid episode: {path}")
    return 0


def command_export(args: argparse.Namespace) -> int:
    path = Path(args.episode).expanduser()
    payload = load_episode(path)
    errors = validate_episode(payload)
    if errors:
        raise ValueError("; ".join(errors))
    episode_dir = path.parent
    training_path = episode_dir / "training.jsonl"
    rows = [json.dumps({"episode_id": payload["episode_id"], **event}, ensure_ascii=False) for event in payload["events"]]
    training_path.write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")

    lines = [
        "# Hermes BMad Loop authoring brief",
        "",
        "Create a reusable Hermes skill from this confirmed remediation episode.",
        "Use only the structured events below. Do not invent repository-specific facts.",
        "",
        f"Goal: {payload['goal']}",
        f"Source: {payload['source']}",
        f"Status: {payload['status']}",
        f"Outcome: {payload.get('outcome', '')}",
        "",
        "## Ordered events",
        "",
    ]
    for event in payload["events"]:
        lines.append(f"- **{event['phase']} / {event['kind']}**: {event['summary']}")
        if event.get("evidence"):
            lines.append(f"  - Evidence: {event['evidence']}")
        if event.get("command"):
            lines.append(f"  - Command: `{event['command']}`")
        if event.get("outcome"):
            lines.append(f"  - Outcome: {event['outcome']}")
    lines.extend([
        "",
        "## Required skill shape",
        "",
        "- A lowercase kebab-case skill name.",
        "- A one-sentence description of at most 60 characters.",
        "- When to Use, Prerequisites, How to Run, Quick Reference, Procedure,",
        "  Pitfalls, and Verification sections.",
        "- Generalize the procedure; omit exact repository names and user identifiers.",
        "- Preserve explicit stop conditions and verification gates.",
        "",
    ])
    prompt_path = episode_dir / "authoring_prompt.md"
    prompt_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Exported {training_path}")
    print(f"Exported {prompt_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)

    start = sub.add_parser("start", help="start a structured episode")
    start.add_argument("--training-root", required=True)
    start.add_argument("--goal", required=True)
    start.add_argument("--source", choices=sorted(SOURCES), default="bmad-method")
    start.add_argument("--episode-id")
    start.set_defaults(handler=command_start)

    append = sub.add_parser("append", help="append a structured event")
    append.add_argument("--episode", required=True)
    append.add_argument("--phase", choices=sorted(PHASES), required=True)
    append.add_argument("--kind", choices=sorted(KINDS), required=True)
    append.add_argument("--summary", required=True)
    append.add_argument("--evidence")
    append.add_argument("--command")
    append.add_argument("--outcome")
    append.add_argument("--human", action="store_true")
    append.set_defaults(handler=command_append)

    finish = sub.add_parser("finish", help="finish an episode")
    finish.add_argument("--episode", required=True)
    finish.add_argument("--status", choices=sorted(STATUSES - {"in_progress"}), required=True)
    finish.add_argument("--outcome", required=True)
    finish.set_defaults(handler=command_finish)

    validate = sub.add_parser("validate", help="validate an episode")
    validate.add_argument("--episode", required=True)
    validate.set_defaults(handler=command_validate)

    export = sub.add_parser("export", help="export training data and an authoring brief")
    export.add_argument("--episode", required=True)
    export.set_defaults(handler=command_export)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.handler(args)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

