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
    / "capture.py"
)


class CaptureTests(unittest.TestCase):
    def run_capture(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            check=False,
            capture_output=True,
            text=True,
        )

    def test_episode_lifecycle_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            started = self.run_capture(
                "start",
                "--training-root",
                str(root),
                "--goal",
                "Fix the failing parser",
                "--episode-id",
                "test-parser",
            )
            self.assertEqual(started.returncode, 0, started.stderr)
            episode = Path(started.stdout.strip())
            appended = self.run_capture(
                "append",
                "--episode",
                str(episode),
                "--phase",
                "understand",
                "--kind",
                "observation",
                "--summary",
                "The parser rejected valid input",
                "--evidence",
                "test_parser.py::test_valid",
            )
            self.assertEqual(appended.returncode, 0, appended.stderr)
            finished = self.run_capture(
                "finish",
                "--episode",
                str(episode),
                "--status",
                "succeeded",
                "--outcome",
                "The focused test passed",
            )
            self.assertEqual(finished.returncode, 0, finished.stderr)
            validated = self.run_capture("validate", "--episode", str(episode))
            self.assertEqual(validated.returncode, 0, validated.stderr)
            exported = self.run_capture("export", "--episode", str(episode))
            self.assertEqual(exported.returncode, 0, exported.stderr)
            self.assertTrue((episode.parent / "training.jsonl").exists())
            self.assertTrue((episode.parent / "authoring_prompt.md").exists())

    def test_secrets_are_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            started = self.run_capture(
                "start",
                "--training-root",
                str(root),
                "--goal",
                "Fix auth",
                "--episode-id",
                "secret-test",
            )
            episode = Path(started.stdout.strip())
            self.run_capture(
                "append",
                "--episode",
                str(episode),
                "--phase",
                "implement",
                "--kind",
                "command",
                "--summary",
                "Used authorization=Bearer abc123",
            )
            payload = json.loads(episode.read_text(encoding="utf-8"))
            self.assertNotIn("abc123", json.dumps(payload))
            self.assertIn("[REDACTED]", json.dumps(payload))

    def test_episode_id_cannot_escape_training_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = self.run_capture(
                "start",
                "--training-root",
                temporary,
                "--goal",
                "Unsafe id",
                "--episode-id",
                "../escape",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("episode id", result.stderr)


if __name__ == "__main__":
    unittest.main()
