#!/usr/bin/env python3
"""Exercise the actual C++ UE image policy with a fake Docker executable.

Run on the host: python3 -m unittest discover -s tools -p test_ue_image_build.py -v
No Gazebo libraries or Docker daemon are needed.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HEADER_DIR = ROOT / "phine-plugins/src/phine_plugins/src"


class UEImageBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("c++")
        if not compiler:
            raise unittest.SkipTest("A C++17 compiler is required")
        cls.temporary = tempfile.TemporaryDirectory(prefix="robosim-ue-policy-")
        cls.directory = Path(cls.temporary.name)
        driver = cls.directory / "driver.cc"
        driver.write_text(
            '#include "ue_image_build.hh"\n'
            '#include <iostream>\n'
            'int main(int argc, char **argv) {\n'
            '  if (argc != 2) return 2;\n'
            '  const auto result = phine_plugins::ue_image::ensure(argv[1]);\n'
            '  std::cout << result.message << "\\n";\n'
            '  return result.ready ? 0 : 1;\n'
            '}\n'
        )
        cls.binary = cls.directory / "policy-test"
        subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-I", str(HEADER_DIR), str(driver), "-o", str(cls.binary)],
                       check=True, capture_output=True, text=True)
        cls.bin_directory = cls.directory / "bin"
        cls.bin_directory.mkdir()
        docker = cls.bin_directory / "docker"
        docker.write_text(
            '#!/usr/bin/python3\n'
            'import json, os, sys\n'
            'with open(os.environ["UE_BUILD_TEST_CALLS"], "a") as stream:\n'
            '    stream.write(json.dumps(sys.argv[1:]) + "\\n")\n'
            'if sys.argv[1:] == ["image", "ls", "--quiet", "--filter", '
            '"reference=ue_amr:latest"]:\n'
            '    if os.environ["UE_BUILD_TEST_PRESENT"] == "1":\n'
            '        print("5779884e0e7a")\n'
            '    sys.exit(int(os.environ["UE_BUILD_TEST_LOOKUP_STATUS"]))\n'
            'if sys.argv[1:2] == ["build"]:\n'
            '    sys.exit(int(os.environ["UE_BUILD_TEST_BUILD_STATUS"]))\n'
            'sys.exit(99)\n'
        )
        docker.chmod(0o755)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def run_policy(self, *, policy=None, present=True, lookup_status=0,
                   build_status=0, command=None):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory:
            calls = Path(directory) / "calls.jsonl"
            environment = os.environ.copy()
            environment.pop("ROBOSIM_UE_BUILD_POLICY", None)
            if policy is not None:
                environment["ROBOSIM_UE_BUILD_POLICY"] = policy
            environment.update({
                "PATH": str(self.bin_directory) + os.pathsep + os.defpath,
                "UE_BUILD_TEST_CALLS": str(calls),
                "UE_BUILD_TEST_PRESENT": "1" if present else "0",
                "UE_BUILD_TEST_LOOKUP_STATUS": str(lookup_status),
                "UE_BUILD_TEST_BUILD_STATUS": str(build_status),
            })
            result = subprocess.run(
                [str(self.binary), command or "docker build -t ue_amr:latest /unused"],
                env=environment, capture_output=True, text=True, timeout=5)
            recorded = [json.loads(line) for line in calls.read_text().splitlines()] \
                if calls.exists() else []
            return result, recorded

    def test_default_reuses_existing_image_without_build(self):
        result, calls = self.run_policy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Reusing local ue_amr:latest", result.stdout)
        self.assertEqual([call[0] for call in calls], ["image"])

    def test_explicit_missing_reuses_existing_image(self):
        result, calls = self.run_policy(policy="missing")
        self.assertEqual(result.returncode, 0)
        self.assertEqual([call[0] for call in calls], ["image"])

    def test_missing_image_builds_before_reporting_ready(self):
        result, calls = self.run_policy(present=False)
        self.assertEqual(result.returncode, 0)
        self.assertIn("build completed", result.stdout)
        self.assertEqual([call[0] for call in calls], ["image", "build"])

    def test_always_forces_build_without_lookup(self):
        result, calls = self.run_policy(policy="always")
        self.assertEqual(result.returncode, 0)
        self.assertEqual([call[0] for call in calls], ["build"])

    def test_invalid_or_empty_policy_does_not_run_commands(self):
        for policy in ("", "never", "MISSING"):
            with self.subTest(policy=policy):
                result, calls = self.run_policy(policy=policy)
                self.assertEqual(result.returncode, 1)
                self.assertIn("Invalid ROBOSIM_UE_BUILD_POLICY", result.stdout)
                self.assertEqual(calls, [])

    def test_lookup_failure_does_not_fall_back_to_build(self):
        for present in (False, True):
            with self.subTest(present=present):
                result, calls = self.run_policy(present=present, lookup_status=13)
                self.assertEqual(result.returncode, 1)
                self.assertIn("exit status 13", result.stdout)
                self.assertEqual([call[0] for call in calls], ["image"])

    def test_build_failure_is_not_ready(self):
        for policy in ("missing", "always"):
            with self.subTest(policy=policy):
                result, calls = self.run_policy(policy=policy, present=False,
                                                build_status=23)
                self.assertEqual(result.returncode, 1)
                self.assertIn("build failed (exit status 23)", result.stdout)
                self.assertEqual(calls[-1][0], "build")

    def test_copy_failure_prevents_build_and_reports_failure(self):
        result, calls = self.run_policy(
            present=False, command="cp /this-path-does-not-exist /unused "
            "&& docker build -t ue_amr:latest /unused")
        self.assertEqual(result.returncode, 1)
        self.assertIn("build failed", result.stdout)
        self.assertEqual([call[0] for call in calls], ["image"])


if __name__ == "__main__":
    unittest.main()
