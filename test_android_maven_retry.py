import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / "ops/ci/retry-maven-central.sh"
RATE_LIMIT = ("Could not resolve org.jetbrains.kotlinx:kotlinx-coroutines-core:1.6.4.\n"
              "Could not GET 'https://repo.maven.apache.org/maven2/example.pom'. "
              "Received status code 429 from server: Too Many Requests\n")


class MavenRetryTests(unittest.TestCase):
    def run_case(self, output, failures, exit_code=17):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            count = root / "attempts"
            fake = root / "gradle"
            fake.write_text(
                '#!/bin/sh\n'
                'n=0; if [ -f "$COUNT" ]; then n=$(cat "$COUNT"); fi\n'
                'n=$((n+1)); printf "%s" "$n" > "$COUNT"\n'
                'if [ "$n" -le "$FAILURES" ]; then printf "%s" "$OUTPUT"; exit "$RC"; fi\n'
                'exit 0\n'
            )
            fake.chmod(0o700)
            sleep = root / "sleep"
            sleep.write_text('#!/bin/sh\nexit 0\n')
            sleep.chmod(0o700)
            env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"],
                       COUNT=str(count), FAILURES=str(failures), OUTPUT=output, RC=str(exit_code))
            result = subprocess.run(["bash", str(SCRIPT), str(fake)], env=env,
                                    capture_output=True, text=True, timeout=5)
            return result.returncode, int(count.read_text())

    def test_recovers_from_transient_429(self):
        self.assertEqual(self.run_case(RATE_LIMIT, 1), (0, 2))

    def test_persistent_limit_fails_after_three_attempts(self):
        self.assertEqual(self.run_case(RATE_LIMIT, 4), (17, 3))

    def test_test_failure_is_not_retried(self):
        self.assertEqual(self.run_case("There were failing tests\n", 1), (17, 1))
        self.assertEqual(self.run_case(RATE_LIMIT + "AssertionError\n", 1), (17, 1))

    def test_other_host_or_http_error_is_not_retried(self):
        self.assertEqual(self.run_case(RATE_LIMIT.replace("repo.maven.apache.org", "other.example"), 1), (17, 1))
        self.assertEqual(self.run_case(RATE_LIMIT.replace("429", "404").replace("Too Many Requests", "Not Found"), 1), (17, 1))

    def test_success_not_retried(self):
        self.assertEqual(self.run_case("", 0), (0, 1))
