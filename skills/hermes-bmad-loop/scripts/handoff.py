#!/usr/bin/env python3
"""Create and validate structured BMad-to-Hermes handoffs."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
MODES = {"plan", "intervene"}
STATUSES = {"pending", "in_progress", "succeeded", "blocked", "cancelled"}
TRANSITIONS = {
    "pending": {"in_progress", "cancelled"},
    "in_progress": {"succeeded", "blocked", "cancelled"},
    "succeeded": set(),
    "blocked": set(),
    "cancelled": set(),
}
EVENT_KINDS = {
    "observation",
    "decision",
    "user_correction",
    "evidence",
    "outcome",
    "notification",
}
RESULT_STATUSES = {"succeeded", "blocked", "needs-human"}
RESUME_RECOMMENDATIONS = {"resume", "pause", "needs-human", "blocked"}

SECRET_PATTERNS = (
    re.compile(
        r"(?i)(api[_-]?key|token|secret|password|authorization)"
        r"(\s*[:=]\s*)(?:bearer\s+)?[^\s,;]+"
    ),
    re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]+"),
)
SECRET_KEY_PATTERN = re.compile(r"(?i)(api[_-]?key|token|secret|password|authorization)")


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


def redact_structure(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [redact_structure(item) for item in value]
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if SECRET_KEY_PATTERN.search(key) else redact_structure(item)
            for key, item in value.items()
        }
    return value


def valid_run_id(value: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value))


def atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_request(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Request does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Request is not valid JSON: {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("Request root must be a JSON object")
    return payload


def validate_request(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    required = (
        "schema_version",
        "run_id",
        "mode",
        "repository",
        "source",
        "status",
        "created_at",
        "events",
    )
    for key in required:
        if key not in payload:
            errors.append(f"missing required field: {key}")
    if payload.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version must be 1")
    if payload.get("mode") not in MODES:
        errors.append("mode must be plan or intervene")
    if payload.get("status") not in STATUSES:
        errors.append("status is invalid")
    if payload.get("source") not in {"cli", "api"}:
        errors.append("source must be cli or api")
    if not isinstance(payload.get("run_id"), str) or not valid_run_id(payload["run_id"]):
        errors.append("run_id must be lowercase kebab case")
    if not isinstance(payload.get("repository"), str) or not payload["repository"].strip():
        errors.append("repository must be a non-empty string")
    if payload.get("mode") == "plan" and not payload.get("goal"):
        errors.append("plan mode requires goal")
    if payload.get("mode") == "intervene" and not payload.get("reason"):
        errors.append("intervene mode requires reason")
    if payload.get("mode") == "plan" and not payload.get("acceptance"):
        errors.append("plan mode requires acceptance")
    if payload.get("mode") == "intervene" and not payload.get("acceptance"):
        errors.append("intervene mode requires acceptance")
    if "result" in payload and not isinstance(payload["result"], dict):
        errors.append("result must be an object")
    events = payload.get("events")
    if not isinstance(events, list):
        errors.append("events must be an array")
        return errors
    for index, event in enumerate(events):
        prefix = f"events[{index}]"
        if not isinstance(event, dict):
            errors.append(f"{prefix} must be an object")
            continue
        for key in ("timestamp", "kind", "summary"):
            if key not in event:
                errors.append(f"{prefix} missing {key}")
        if event.get("kind") not in EVENT_KINDS:
            errors.append(f"{prefix}.kind is invalid")
        if not isinstance(event.get("summary"), str) or not event["summary"].strip():
            errors.append(f"{prefix}.summary must be non-empty")
    return errors


def validate_intervention_result(payload: dict[str, Any], run_id: str) -> list[str]:
    errors: list[str] = []
    allowed = {
        "schema_version",
        "run_id",
        "status",
        "skill_selected",
        "skill_reason",
        "skill_fallback",
        "changed_files",
        "commands_run",
        "tests_run",
        "evidence",
        "user_decisions",
        "resume_recommendation",
        "needs_human",
    }
    for key in payload:
        if key not in allowed:
            errors.append(f"unexpected field: {key}")
    required = (
        "schema_version",
        "run_id",
        "status",
        "skill_selected",
        "skill_reason",
        "skill_fallback",
        "changed_files",
        "commands_run",
        "tests_run",
        "evidence",
        "user_decisions",
        "resume_recommendation",
        "needs_human",
    )
    for key in required:
        if key not in payload:
            errors.append(f"missing required field: {key}")
    if payload.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version must be 1")
    if payload.get("run_id") != run_id:
        errors.append("run_id does not match the handoff")
    if payload.get("status") not in RESULT_STATUSES:
        errors.append("status must be succeeded, blocked, or needs-human")
    if payload.get("resume_recommendation") not in RESUME_RECOMMENDATIONS:
        errors.append("resume_recommendation is invalid")
    if not isinstance(payload.get("skill_fallback"), bool):
        errors.append("skill_fallback must be boolean")
    selected = payload.get("skill_selected")
    if selected is not None and not isinstance(selected, str):
        errors.append("skill_selected must be a string or null")
    if isinstance(selected, str) and not selected.strip():
        errors.append("skill_selected must not be empty")
    if selected is None and payload.get("skill_fallback") is not True:
        errors.append("skill_selected null requires skill_fallback true")
    if selected is not None and payload.get("skill_fallback") is not False:
        errors.append("skill_selected requires skill_fallback false")
    if not isinstance(payload.get("needs_human"), bool):
        errors.append("needs_human must be boolean")
    for key in ("changed_files", "commands_run", "tests_run", "user_decisions"):
        if not isinstance(payload.get(key), list):
            errors.append(f"{key} must be an array")
        elif any(not isinstance(item, str) for item in payload[key]):
            errors.append(f"{key} items must be strings")
    for key in ("skill_reason", "evidence"):
        if not isinstance(payload.get(key), str):
            errors.append(f"{key} must be a string")
    return errors


def base_request(args: argparse.Namespace, mode: str) -> dict[str, Any]:
    if not valid_run_id(args.run_id):
        raise ValueError("run_id must be lowercase kebab case")
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": args.run_id,
        "mode": mode,
        "repository": redact(args.repository),
        "source": args.source,
        "status": "pending",
        "created_at": utc_now(),
        "events": [],
    }


def command_plan(args: argparse.Namespace) -> int:
    payload = base_request(args, "plan")
    payload.update(
        {
            "goal": redact(args.goal),
            "acceptance": redact(args.acceptance or ""),
            "source": args.source,
        }
    )
    path = Path(args.root).expanduser() / "planning" / args.run_id / "request.json"
    if path.exists():
        raise ValueError(f"Request already exists: {path}")
    errors = validate_request(payload)
    if errors:
        raise ValueError("; ".join(errors))
    atomic_write(path, payload)
    print(path)
    return 0


def command_intervene(args: argparse.Namespace) -> int:
    payload = base_request(args, "intervene")
    payload.update(
        {
            "phase": args.phase,
            "reason": redact(args.reason),
            "acceptance": redact(args.acceptance or ""),
            "evidence": redact(args.evidence or ""),
            "attempted": [redact(item) for item in args.attempted],
            "stop_conditions": [redact(item) for item in args.stop_condition],
            "git_commit": args.git_commit or "",
        }
    )
    path = Path(args.root).expanduser() / "runs" / args.run_id / "request.json"
    if path.exists():
        raise ValueError(f"Request already exists: {path}")
    errors = validate_request(payload)
    if errors:
        raise ValueError("; ".join(errors))
    atomic_write(path, payload)
    print(path)
    return 0


def command_start(args: argparse.Namespace) -> int:
    path = Path(args.request).expanduser()
    payload = load_request(path)
    current = payload["status"]
    if current == "in_progress":
        print(f"Already in progress: {path}")
        return 0
    if "in_progress" not in TRANSITIONS.get(current, set()):
        raise ValueError(f"cannot transition from {current} to in_progress")
    payload["status"] = "in_progress"
    payload["started_at"] = utc_now()
    atomic_write(path, payload)
    print(f"Started {path}")
    return 0


def command_event(args: argparse.Namespace) -> int:
    path = Path(args.request).expanduser()
    payload = load_request(path)
    if args.idempotency_key:
        for existing in payload.get("events", []):
            if existing.get("idempotency_key") == args.idempotency_key:
                if (
                    existing.get("kind") == args.kind
                    and existing.get("summary") == redact(args.summary)
                    and existing.get("human", False) == args.human
                ):
                    print(f"Already appended: {path}")
                    return 0
                raise ValueError("idempotency key was already used for a different event")
    event = {
        "timestamp": utc_now(),
        "kind": args.kind,
        "summary": redact(args.summary),
    }
    if args.idempotency_key:
        event["idempotency_key"] = args.idempotency_key
    if args.human:
        event["human"] = True
    payload.setdefault("events", []).append(event)
    errors = validate_request(payload)
    if errors:
        raise ValueError("; ".join(errors))
    atomic_write(path, payload)
    print(f"Appended {args.kind} to {path}")
    return 0


def command_complete(args: argparse.Namespace) -> int:
    path = Path(args.request).expanduser()
    payload = load_request(path)
    current = payload["status"]
    if args.idempotency_key:
        existing_key = payload.get("completion_idempotency_key")
        if existing_key == args.idempotency_key:
            same_completion = (
                payload["status"] == args.status
                and payload.get("outcome") == redact(args.outcome)
            )
            if args.result:
                try:
                    result = json.loads(args.result)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"--result is not valid JSON: {exc}") from exc
                same_completion = (
                    same_completion
                    and payload.get("result") == redact_structure(result)
                )
            else:
                same_completion = same_completion and "result" not in payload
            if same_completion:
                print(f"Already completed: {path}")
                return 0
            raise ValueError("idempotency key was already used for a different completion")
        if existing_key:
            raise ValueError("completion already has a different idempotency key")
    if args.status not in TRANSITIONS.get(current, set()):
        raise ValueError(f"cannot transition from {current} to {args.status}")
    payload["status"] = args.status
    payload["finished_at"] = utc_now()
    payload["outcome"] = redact(args.outcome)
    if args.result:
        try:
            result = json.loads(args.result)
            if payload["mode"] == "intervene":
                errors = validate_intervention_result(result, payload["run_id"])
                if errors:
                    raise ValueError("; ".join(errors))
                expected = {
                    "succeeded": "succeeded",
                    "blocked": "blocked",
                    "needs-human": "blocked",
                }
                if expected[result["status"]] != args.status:
                    raise ValueError(
                        f"result status {result['status']} does not match handoff status "
                        f"{args.status}"
                    )
            payload["result"] = redact_structure(result)
        except json.JSONDecodeError as exc:
            raise ValueError(f"--result is not valid JSON: {exc}") from exc
    elif payload["mode"] == "intervene" and args.status != "cancelled":
        result = payload.get("result")
        if result is None:
            raise ValueError("intervene handoffs require a validated result")
        errors = validate_intervention_result(result, payload["run_id"])
        if errors:
            raise ValueError("; ".join(errors))
        expected = {
            "succeeded": "succeeded",
            "blocked": "blocked",
            "needs-human": "blocked",
        }
        if expected[result["status"]] != args.status:
            raise ValueError(
                f"result status {result['status']} does not match handoff status "
                f"{args.status}"
            )
    if args.idempotency_key:
        payload["completion_idempotency_key"] = args.idempotency_key
    errors = validate_request(payload)
    if errors:
        raise ValueError("; ".join(errors))
    atomic_write(path, payload)
    print(f"Completed {path} with status {args.status}")
    return 0


def command_result(args: argparse.Namespace) -> int:
    path = Path(args.request).expanduser()
    payload = load_request(path)
    if payload.get("mode") != "intervene":
        raise ValueError("result contract is only valid for intervene handoffs")
    if payload.get("status") != "in_progress":
        raise ValueError("result can only be stored while the handoff is in progress")
    try:
        result = json.loads(args.result)
    except json.JSONDecodeError as exc:
        raise ValueError(f"--result is not valid JSON: {exc}") from exc
    errors = validate_intervention_result(result, payload["run_id"])
    if errors:
        raise ValueError("; ".join(errors))
    payload["result"] = redact_structure(result)
    atomic_write(path, payload)
    print(f"Stored validated result: {path}")
    return 0


def command_validate(args: argparse.Namespace) -> int:
    path = Path(args.request).expanduser()
    payload = load_request(path)
    errors = validate_request(payload)
    if errors:
        raise ValueError("; ".join(errors))
    print(f"Valid handoff: {path}")
    return 0


def command_validate_result(args: argparse.Namespace) -> int:
    try:
        result = json.loads(args.result)
    except json.JSONDecodeError as exc:
        raise ValueError(f"--result is not valid JSON: {exc}") from exc
    errors = validate_intervention_result(result, args.run_id)
    if errors:
        raise ValueError("; ".join(errors))
    print("Valid Hermes intervention result")
    return 0


def command_show(args: argparse.Namespace) -> int:
    path = Path(args.request).expanduser()
    payload = load_request(path)
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)

    plan = sub.add_parser("plan", help="create a planning handoff")
    plan.add_argument("--root", required=True)
    plan.add_argument("--run-id", required=True)
    plan.add_argument("--repository", required=True)
    plan.add_argument("--goal", required=True)
    plan.add_argument("--acceptance", required=True)
    plan.add_argument("--source", choices=["cli", "api"], default="cli")
    plan.set_defaults(handler=command_plan)

    intervene = sub.add_parser("intervene", help="create a blocked-work handoff")
    intervene.add_argument("--root", required=True)
    intervene.add_argument("--run-id", required=True)
    intervene.add_argument("--repository", required=True)
    intervene.add_argument("--phase", required=True)
    intervene.add_argument("--reason", required=True)
    intervene.add_argument("--acceptance", required=True)
    intervene.add_argument("--evidence")
    intervene.add_argument("--attempted", action="append", default=[])
    intervene.add_argument("--stop-condition", action="append", default=[])
    intervene.add_argument("--git-commit")
    intervene.add_argument("--source", choices=["cli", "api"], default="cli")
    intervene.set_defaults(handler=command_intervene)

    event = sub.add_parser("event", help="append a handoff event")
    event.add_argument("--request", required=True)
    event.add_argument("--kind", choices=sorted(EVENT_KINDS), required=True)
    event.add_argument("--summary", required=True)
    event.add_argument("--human", action="store_true")
    event.add_argument("--idempotency-key")
    event.set_defaults(handler=command_event)

    complete = sub.add_parser("complete", help="complete a handoff")
    complete.add_argument("--request", required=True)
    complete.add_argument(
        "--status",
        choices=sorted(STATUSES - {"pending", "in_progress"}),
        required=True,
    )
    complete.add_argument("--outcome", required=True)
    complete.add_argument("--result", help="JSON object returned to BMad")
    complete.add_argument("--idempotency-key")
    complete.set_defaults(handler=command_complete)

    validate = sub.add_parser("validate", help="validate a handoff")
    validate.add_argument("--request", required=True)
    validate.set_defaults(handler=command_validate)

    start = sub.add_parser("start", help="mark a handoff in progress")
    start.add_argument("--request", required=True)
    start.set_defaults(handler=command_start)

    result = sub.add_parser("result", help="store a validated Hermes intervention result")
    result.add_argument("--request", required=True)
    result.add_argument("--result", required=True, help="JSON object returned to BMad")
    result.set_defaults(handler=command_result)

    validate_result = sub.add_parser(
        "validate-result", help="validate a Hermes intervention result"
    )
    validate_result.add_argument("--run-id", required=True)
    validate_result.add_argument("--result", required=True)
    validate_result.set_defaults(handler=command_validate_result)

    show = sub.add_parser("show", help="show a handoff")
    show.add_argument("--request", required=True)
    show.set_defaults(handler=command_show)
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
