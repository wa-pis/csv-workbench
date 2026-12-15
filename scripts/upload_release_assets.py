"""Upload only the original, verified v0.2.1 CI archives to its existing draft."""

import hashlib
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO = "wa-pis/csv-workbench"
SHA = "7356f186178dbb8f7f306c097b0ec806970a75d7"
RUN_ID = 49567698038
RELEASE_ID = 483436907
TAG = "v0.2.1"
API = f"https://api.github.com/repos/{REPO}"
ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATHS = (
    ROOT / "openspec/changes/release-v0-2-1/package-provenance.json",
    ROOT / "openspec/changes/archive/2026-12-15-release-v0-2-1/package-provenance.json",
)
# These hashes lock the reviewed release even if a future manifest is changed.
# platform: artifact ID, wrapper bytes/hash, inner archive, release bytes/hash, architecture
PACKAGES = {
    "windows-x64": (
        16895426253, 109284767,
        "52f9b1dc36a083725eb87634eb44ee62c4cb29c590037e24b02dc2b1ced1dc9b",
        "csv-workbench-Windows-AMD64.zip", 109804518,
        "23a7b4f016af18de1d1fb768565c6ca63973820717c079e6de0441efd02e8141", "AMD64",
    ),
    "linux-x64": (
        16895670374, 133817163,
        "5600b0edcd408d65f5506bfaf4edf62ec4ebeb40c4ace33dcf124cffdfb2df9f",
        "csv-workbench-Linux-x86_64.tar.gz", 134720781,
        "bc5df036fb054ead40dc8f092a48eae0cf4234dd6ae6c71497b6cbac619642c3", "x86_64",
    ),
    "macos-x64": (
        16896036013, 101953787,
        "057de37ae211f62748a52dd3d2fba2e23c17a55ad91c44d9386f9c7cc27d0742",
        "csv-workbench-Darwin-x86_64.zip", 102475319,
        "6546de6ae79bdd890a7fa92d0003075198c72c67a0ef0392accfe969fedc04b4", "x86_64",
    ),
    "macos-arm64": (
        16893843177, 89352283,
        "d25225740dadfd72d41d69ad7ea24adf80396684bf6ea0150f92465d46eddf27",
        "csv-workbench-Darwin-arm64.zip", 89901222,
        "e0dc78c3fd61d2a4b869dd51a4ad252ec00a5188a15842cdf2983ad894807bad", "arm64",
    ),
}
SUMS_HASH = "18212c135788fa604868ba4d3d486cf08fb05209d23a3bd120d611943496078e"


class VerificationError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def api(path):
    separator = "&" if "?" in path else "?"
    request = urllib.request.Request(
        API + path + separator + f"verification={time.time_ns()}",
        headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                 "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read(4 * 1024 * 1024 + 1)
    require(len(body) <= 4 * 1024 * 1024, "GitHub metadata exceeded bound")
    return json.loads(body)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_manifest():
    paths = [path for path in MANIFEST_PATHS if path.is_file()]
    require(len(paths) == 1, "Expected one active or archived release manifest")
    manifest = json.loads(paths[0].read_text())
    require(manifest["source_commit"] == SHA and manifest["ci"]["id"] == RUN_ID
            and manifest["ci"]["conclusion"] == "success", "Manifest CI identity mismatch")
    packages = manifest["packages"]
    require(len(packages) == 4 and {item["platform"] for item in packages} == set(PACKAGES),
            "Manifest must contain the four reviewed platforms")
    expected = {}
    for package in packages:
        platform = package["platform"]
        artifact_id, _, outer_hash, inner, size, digest, arch = PACKAGES[platform]
        extension = "tar.gz" if platform == "linux-x64" else "zip"
        name = f"csv-workbench-{TAG}-{platform}.{extension}"
        require(package["artifact_id"] == artifact_id
                and package["artifact_digest"] == "sha256:" + outer_hash
                and package["wrapper_sha256_verified"] == outer_hash
                and package["inner_archive"] == inner and package["release_asset"] == name
                and package["bytes"] == size and package["sha256"] == digest,
                "Manifest package differs from the reviewed immutable record")
        evidence = package["static_evidence"]
        require(evidence["architecture"]["architecture"] == arch
                and evidence["bundled_versions"]["csv_workbench"] == "0.2.1",
                "Manifest static architecture or version mismatch")
        expected[name] = (size, digest)
    sums = "".join(f"{digest}  {name}\n" for name, (_, digest) in sorted(expected.items())).encode()
    require(hashlib.sha256(sums).hexdigest() == SUMS_HASH
            and manifest["checksum_file"] == {"name": "SHA256SUMS", "bytes": len(sums), "sha256": SUMS_HASH},
            "Checksum file differs from reviewed manifest")
    expected["SHA256SUMS"] = (len(sums), SUMS_HASH)
    return packages, expected, sums


def verify_source():
    run = api(f"/actions/runs/{RUN_ID}")
    require(run["head_sha"] == SHA and run["status"] == "completed"
            and run["conclusion"] == "success" and run["event"] == "push"
            and run["head_branch"] == "main"
            and run["head_repository"]["full_name"] == REPO
            and run["repository"]["full_name"] == REPO
            and run["path"] == ".github/workflows/desktop.yml", "Untrusted source CI run")
    target = api(f"/git/ref/tags/{TAG}")["object"]
    for _ in range(4):
        if target["type"] == "commit":
            break
        require(target["type"] == "tag", "Unexpected release tag object")
        target = api("/git/tags/" + target["sha"])["object"]
    require(target["type"] == "commit" and target["sha"] == SHA, "Release tag target mismatch")


def draft_assets(expected):
    release = api(f"/releases/{RELEASE_ID}")
    require(release["id"] == RELEASE_ID and release["tag_name"] == TAG
            and release["draft"] is True and release["prerelease"] is False
            and release["target_commitish"] == SHA, "Existing release draft identity mismatch")
    releases = api("/releases?per_page=100")
    matching = [item["id"] for item in releases if item["tag_name"] == TAG]
    require(matching == [RELEASE_ID], "Release tag does not identify a unique existing draft")
    assets = api(f"/releases/{RELEASE_ID}/assets?per_page=100")
    require(len({asset["name"] for asset in assets}) == len(assets), "Duplicate release asset names")
    for asset in assets:
        require(asset["name"] in expected, "Unexpected existing release asset")
        size, digest = expected[asset["name"]]
        require(asset["state"] == "uploaded" and asset["size"] == size
                and asset["digest"] == "sha256:" + digest,
                "Existing asset differs from the reviewed package; refusing overwrite")
    return {asset["name"] for asset in assets}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


def download_wrapper(artifact_id, expected_size, digest, destination):
    request = urllib.request.Request(
        f"{API}/actions/artifacts/{artifact_id}/zip?verification={time.time_ns()}",
        headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"]},
    )
    try:
        response = urllib.request.build_opener(NoRedirect).open(request, timeout=60)
    except urllib.error.HTTPError as error:
        if error.code != 302:
            raise
        target = error.headers.get("Location", "")
        error.close()
        require(target.startswith("https://"), "Artifact download did not redirect to HTTPS")
    else:
        response.close()
        raise VerificationError("Expected GitHub artifact redirect")
    # Never forward the GitHub credential to the signed storage URL.
    with urllib.request.urlopen(target, timeout=60) as source, destination.open("wb") as output:
        total = 0
        while chunk := source.read(1024 * 1024):
            total += len(chunk)
            require(total <= expected_size, "Artifact exceeded its reviewed byte count")
            output.write(chunk)
    require(total == expected_size and sha256(destination) == digest, "Full artifact digest mismatch")


def main():
    require(os.environ.get("GITHUB_REPOSITORY") == REPO
            and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and os.environ.get("GH_TOKEN"), "Run only through the repository's manual main workflow")
    packages, expected, sums = load_manifest()
    verify_source()
    draft_assets(expected)
    with tempfile.TemporaryDirectory(prefix="csv-release-v021-") as temporary:
        directory = Path(temporary)
        paths = {"SHA256SUMS": directory / "SHA256SUMS"}
        paths["SHA256SUMS"].write_bytes(sums)
        for package in packages:
            platform = package["platform"]
            artifact_id, wrapper_size, wrapper_hash, inner, size, digest, _ = PACKAGES[platform]
            artifact = api(f"/actions/artifacts/{artifact_id}")
            require(artifact["id"] == artifact_id and artifact["name"] == package["artifact_name"]
                    and artifact["size_in_bytes"] == wrapper_size and not artifact["expired"]
                    and artifact["digest"] == "sha256:" + wrapper_hash
                    and artifact["workflow_run"]["id"] == RUN_ID
                    and artifact["workflow_run"]["head_sha"] == SHA, "Original artifact metadata mismatch")
            wrapper = directory / f"artifact-{artifact_id}.zip"
            download_wrapper(artifact_id, wrapper_size, wrapper_hash, wrapper)
            destination = directory / package["release_asset"]
            with zipfile.ZipFile(wrapper) as archive:
                require(archive.namelist() == [inner] and archive.getinfo(inner).file_size == size,
                        "Unexpected artifact wrapper contents")
                with archive.open(inner) as source, destination.open("wb") as output:
                    while chunk := source.read(1024 * 1024):
                        output.write(chunk)
            require(destination.stat().st_size == size and sha256(destination) == digest,
                    "Inner archive digest mismatch")
            paths[destination.name] = destination
            print(f"Verified original {platform} archive", flush=True)
        # Recheck the still-existing draft immediately before the only write operation.
        existing = draft_assets(expected)
        missing = [str(paths[name]) for name in expected if name not in existing]
        if missing:
            subprocess.run(["gh", "release", "upload", TAG, *missing, "--repo", REPO],
                           check=True, capture_output=True, timeout=600)
        require(draft_assets(expected) == set(expected), "Final five release assets are incomplete")
        print("Verified all five server-side asset digests; release remains a draft", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 - prevent signed URLs in workflow failures.
        # HTTP errors can contain signed URLs, and subprocess output may expose URLs.
        reason = str(error) if isinstance(error, VerificationError) else type(error).__name__
        print("Release asset upload stopped: " + reason, flush=True)
        raise SystemExit(1) from None
