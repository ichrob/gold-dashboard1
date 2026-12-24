"""CI-only, exact audited display release blobs. All health checks stay in force."""
import sys
from tools import bob_post_deploy_check as check

PINS = {
    ".github/workflows/bob-post-deploy-verification.yml": "5b000b1e9d9010c936fbfd7c133169bb9cf67c20",
    ".github/workflows/bob-self-healing.yml": "2db76c35fbcba213064c8f43971572d6b04033a0",
    "android_companion/app/src/main/AndroidManifest.xml": "3eee5dea69793f86b9dee2a9d0bdf59fe17bf83f",
    "android_companion/app/src/main/java/ch/bob/degirocompanion/BobDisplayV2.java": "54aa4d1b978e2da714da55641aa3ade30e1f5c73",
    "android_companion/app/src/main/java/ch/bob/degirocompanion/BobDisplayV2Protocol.java": "32c2e91e304880a020504d8a3dd9eb332505e76f",
    "android_companion/app/src/main/java/ch/bob/degirocompanion/BobUiBridgeActivity.java": "61ec1aba8417067bebfdb8202d5f80b0009bee23",
    "android_companion/app/src/test/java/ch/bob/degirocompanion/BobDisplayV2ProtocolTest.java": "bd97706303d2497da762345388f8178c6c71e7ab",
    "android_companion/app/src/main/java/ch/bob/degirocompanion/BobDisplayV3.java": "79af5d1bf27100d1b0e9394b305f6c4dd51ff259",
    "android_companion/app/src/main/java/ch/bob/degirocompanion/BobDisplayV3Protocol.java": "43bb78ca8846b69a294c38d5864675d5c4715561",
    "android_companion/app/src/test/java/ch/bob/degirocompanion/BobDisplayV3ProtocolTest.java": "28fe1f43f55053f2c95b131cbd3d0d745483c898"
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
