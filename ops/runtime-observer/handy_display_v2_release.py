"""CI-only, exact audited display release blobs. All health checks stay in force."""
import sys
from tools import bob_post_deploy_check as check

PINS = {
    ".github/workflows/bob-post-deploy-verification.yml": "5b000b1e9d9010c936fbfd7c133169bb9cf67c20",
    ".github/workflows/bob-self-healing.yml": "455e61ec45b8440b49efa7ff7af9834b295019ee",
    "android_companion/app/src/main/AndroidManifest.xml": "d670b8c7ed0f41a19021d46c77d60db39d255790",
    "android_companion/app/src/main/java/ch/bob/degirocompanion/BobDisplayV2.java": "54aa4d1b978e2da714da55641aa3ade30e1f5c73",
    "android_companion/app/src/main/java/ch/bob/degirocompanion/BobDisplayV2Protocol.java": "32c2e91e304880a020504d8a3dd9eb332505e76f",
    "android_companion/app/src/main/java/ch/bob/degirocompanion/BobUiBridgeActivity.java": "2c34c4b137b1489ded4fba8344580a4706e72f99",
    "android_companion/app/src/test/java/ch/bob/degirocompanion/BobDisplayV2ProtocolTest.java": "bd97706303d2497da762345388f8178c6c71e7ab"
}


def run(github_actions=False):
    original = check.RENDER_MARKED_PINNED_BLOBS
    try:
        check.RENDER_MARKED_PINNED_BLOBS = {**original, **PINS}
        return check.run(github_actions=github_actions)
    finally:
        check.RENDER_MARKED_PINNED_BLOBS = original


if __name__ == "__main__":
    sys.exit(run("--github-actions" in sys.argv[1:]))
