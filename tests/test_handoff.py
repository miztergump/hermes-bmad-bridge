import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "hermes-bmad-loop"
    / "scripts"
    / "handoff.py"
)


class HandoffTests(unittest.TestCase):
    def run_handoff(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            check=False,
            capture_output=True,
            text=True,
        )

    def test_plan_handoff_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            created = self.run_handoff(
                "plan",
                "--root",
                temporary,
                "--run-id",
                "plan-permissions",
                "--repository",
                "/repo",
                "--goal",
                "Create permission stories",
                "--acceptance",
                "BMad validates all artifacts",
            )
            self.assertEqual(created.returncode, 0, created.stderr)
            request = Path(created.stdout.strip())
            started = self.run_handoff("start", "--request", str(request))
            self.assertEqual(started.returncode, 0, started.stderr)
            event = self.run_handoff(
                "event",
                "--request",
                str(request),
                "--kind",
                "decision",
                "--summary",
                "Use the existing ticket-tree format",
                "--human",
            )
            self.assertEqual(event.returncode, 0, event.stderr)
            completed = self.run_handoff(
                "complete",
                "--request",
                str(request),
                "--status",
                "succeeded",
                "--outcome",
                "Artifacts committed",
                "--result",
                '{"commit":"abc123"}',
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            validated = self.run_handoff("validate", "--request", str(request))
            self.assertEqual(validated.returncode, 0, validated.stderr)
            payload = json.loads(request.read_text(encoding="utf-8"))
            self.assertEqual(payload["result"]["commit"], "abc123")

    def test_intervention_handoff_redacts_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            created = self.run_handoff(
                "intervene",
                "--root",
                temporary,
                "--run-id",
                "blocked-review",
                "--repository",
                "/repo",
                "--phase",
                "review",
                "--reason",
                "authorization=Bearer abc123",
                "--acceptance",
                "Review passes",
            )
            self.assertEqual(created.returncode, 0, created.stderr)
            request = Path(created.stdout.strip())
            started = self.run_handoff("start", "--request", str(request))
            self.assertEqual(started.returncode, 0, started.stderr)
            payload = json.loads(request.read_text(encoding="utf-8"))
            self.assertNotIn("abc123", json.dumps(payload))

    def test_intervention_result_contract(self) -> None:
        result = json.dumps(
            {
                "schema_version": 1,
                "run_id": "blocked-review",
                "status": "succeeded",
                "skill_selected": "systematic-debugging",
                "skill_reason": "Matches the blocker",
                "skill_fallback": False,
                "changed_files": ["src/parser.py"],
                "commands_run": ["pytest tests/test_parser.py"],
                "tests_run": ["pytest tests/test_parser.py"],
                "evidence": "The focused test passed",
                "user_decisions": [],
                "resume_recommendation": "resume",
                "needs_human": False,
            }
        )
        validated = self.run_handoff(
            "validate-result",
            "--run-id",
            "blocked-review",
            "--result",
            result,
        )
        self.assertEqual(validated.returncode, 0, validated.stderr)

    def test_intervention_result_is_persisted_and_completed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            created = self.run_handoff(
                "intervene",
                "--root",
                temporary,
                "--run-id",
                "persist-result",
                "--repository",
                "/repo",
                "--phase",
                "review",
                "--reason",
                "Review failed",
                "--acceptance",
                "Review passes",
            )
            request = Path(created.stdout.strip())
            self.run_handoff("start", "--request", str(request))
            result = json.dumps(
                {
                    "schema_version": 1,
                    "run_id": "persist-result",
                    "status": "succeeded",
                    "skill_selected": None,
                    "skill_reason": "No installed skill matched; general investigation used",
                    "skill_fallback": True,
                    "changed_files": [],
                    "commands_run": [],
                    "tests_run": [],
                    "evidence": "The focused test passed",
                    "user_decisions": [],
                    "resume_recommendation": "resume",
                    "needs_human": False,
                }
            )
            stored = self.run_handoff(
                "result",
                "--request",
                str(request),
                "--result",
                result,
            )
            self.assertEqual(stored.returncode, 0, stored.stderr)
            completed = self.run_handoff(
                "complete",
                "--request",
                str(request),
                "--status",
                "succeeded",
                "--outcome",
                "Intervention passed",
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_invalid_transition_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            created = self.run_handoff(
                "plan",
                "--root",
                temporary,
                "--run-id",
                "invalid-transition",
                "--repository",
                "/repo",
                "--goal",
                "Plan",
                "--acceptance",
                "Valid",
            )
            request = Path(created.stdout.strip())
            completed = self.run_handoff(
                "complete",
                "--request",
                str(request),
                "--status",
                "succeeded",
                "--outcome",
                "Done",
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("cannot transition", completed.stderr)

    def test_event_idempotency_key_prevents_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            created = self.run_handoff(
                "plan",
                "--root",
                temporary,
                "--run-id",
                "event-idempotency",
                "--repository",
                "/repo",
                "--goal",
                "Plan",
                "--acceptance",
                "Valid",
            )
            request = Path(created.stdout.strip())
            args = (
                "event",
                "--request",
                str(request),
                "--kind",
                "decision",
                "--summary",
                "Use the existing format",
                "--idempotency-key",
                "decision-1",
            )
            first = self.run_handoff(*args)
            second = self.run_handoff(*args)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(second.returncode, 0, second.stderr)
            payload = json.loads(request.read_text(encoding="utf-8"))
            self.assertEqual(len(payload["events"]), 1)

    def test_event_idempotency_key_rejects_conflicting_human_flag(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            created = self.run_handoff(
                "plan",
                "--root",
                temporary,
                "--run-id",
                "event-conflict",
                "--repository",
                "/repo",
                "--goal",
                "Plan",
                "--acceptance",
                "Valid",
            )
            request = Path(created.stdout.strip())
            args = (
                "event",
                "--request",
                str(request),
                "--kind",
                "decision",
                "--summary",
                "Use the existing format",
                "--idempotency-key",
                "decision-1",
            )
            first = self.run_handoff(*args)
            conflict = self.run_handoff(*args, "--human")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertNotEqual(conflict.returncode, 0)
            self.assertIn("different event", conflict.stderr)

    def test_completion_idempotency_key_rejects_conflicting_result(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            created = self.run_handoff(
                "plan",
                "--root",
                temporary,
                "--run-id",
                "completion-conflict",
                "--repository",
                "/repo",
                "--goal",
                "Plan",
                "--acceptance",
                "Valid",
            )
            request = Path(created.stdout.strip())
            self.run_handoff("start", "--request", str(request))
            args = (
                "complete",
                "--request",
                str(request),
                "--status",
                "succeeded",
                "--outcome",
                "Done",
                "--idempotency-key",
                "completion-1",
            )
            first = self.run_handoff(*args, "--result", '{"commit":"abc123"}')
            conflict = self.run_handoff(*args, "--result", '{"commit":"def456"}')
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertNotEqual(conflict.returncode, 0)
            self.assertIn("different completion", conflict.stderr)

    def test_complete_result_is_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            created = self.run_handoff(
                "plan",
                "--root",
                temporary,
                "--run-id",
                "redacted-result",
                "--repository",
                "/repo",
                "--goal",
                "Plan",
                "--acceptance",
                "Valid",
            )
            request = Path(created.stdout.strip())
            started = self.run_handoff("start", "--request", str(request))
            self.assertEqual(started.returncode, 0, started.stderr)
            completed = self.run_handoff(
                "complete",
                "--request",
                str(request),
                "--status",
                "succeeded",
                "--outcome",
                "Done",
                "--result",
                '{"token":"abc123"}',
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            payload = json.loads(request.read_text(encoding="utf-8"))
            self.assertNotIn("abc123", json.dumps(payload))

    def test_run_id_cannot_escape_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = self.run_handoff(
                "plan",
                "--root",
                temporary,
                "--run-id",
                "../escape",
                "--repository",
                "/repo",
                "--goal",
                "Unsafe",
                "--acceptance",
                "Valid",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("run_id", result.stderr)


if __name__ == "__main__":
    unittest.main()
