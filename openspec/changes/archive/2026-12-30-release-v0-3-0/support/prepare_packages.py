"""Read-only extraction of exact candidate CI packages, with complete hashes."""
import concurrent.futures
import hashlib
import importlib.util
import json
import os
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
SHA = "dfe90fd4e5b9e193b1cc42709e5a0aa2d47cc521"
RUN = 52713682823
MAPPING = {
    "windows-x64": ("csv-workbench-Windows-X64", "csv-workbench-Windows-AMD64.zip", "zip"),
    "linux-x64": ("csv-workbench-Linux-X64", "csv-workbench-Linux-x86_64.tar.gz", "tar.gz"),
    "macos-x64": ("csv-workbench-macOS-X64", "csv-workbench-Darwin-x86_64.zip", "zip"),
    "macos-arm64": ("csv-workbench-macOS-ARM64", "csv-workbench-Darwin-arm64.zip", "zip"),
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    os.chdir(ROOT)
    run = json.loads((BASE / "ci-run-current.json").read_text())
    jobs = json.loads((BASE / "ci-jobs-current.json").read_text())["jobs"]
    artifacts = json.loads((BASE / "ci-artifacts-current.json").read_text())["artifacts"]
    assert run["id"] == RUN and run["head_sha"] == SHA and run["run_attempt"] == 1
    assert run["status"] == "completed" and run["conclusion"] == "success"
    assert run["event"] == "push" and run["head_branch"] == "main"
    assert len(jobs) == 4 and all(j["head_sha"] == SHA and j["run_id"] == RUN
                                  and j["run_attempt"] == 1 and j["conclusion"] == "success" for j in jobs)
    assert len(artifacts) == 4 and {a["name"] for a in artifacts} == {x[0] for x in MAPPING.values()}
    for a in artifacts:
        assert a["workflow_run"]["id"] == RUN and a["workflow_run"]["head_sha"] == SHA
        assert a["id"] > 0 and a["size_in_bytes"] > 0 and not a["expired"]
        assert datetime.fromisoformat(a["expires_at"].replace("Z", "+00:00")) > datetime.now(timezone.utc)
    spec = importlib.util.spec_from_file_location("read_only_download", ROOT / "scripts/upload_release_assets.py")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    # Only this parameterized read-only function is reused, never old pinned
    # main/source/draft/upload functions or their v0.2.1 identities.
    os.environ["GH_TOKEN"] = subprocess.check_output(["gh", "auth", "token"], text=True).strip()
    (BASE / "wrappers").mkdir(exist_ok=True)
    (BASE / "assets").mkdir(exist_ok=True)

    def prepare(item):
        platform, (name, inner, extension) = item
        a = next(a for a in artifacts if a["name"] == name)
        wrapper = BASE / "wrappers" / f"artifact-{a['id']}.zip"
        expected = a["digest"].removeprefix("sha256:")
        if wrapper.exists():
            assert wrapper.stat().st_size == a["size_in_bytes"] and digest(wrapper) == expected
        else:
            partial = wrapper.with_suffix(".part")
            for attempt in range(1, 4):
                try:
                    helper.download_wrapper(a["id"], a["size_in_bytes"], expected, partial)
                except Exception as error:
                    print(f"{platform}: attempt {attempt}: {type(error).__name__}", flush=True)
                    if attempt == 3:
                        raise RuntimeError(f"{platform}: bounded download attempts failed") from None
                else:
                    partial.replace(wrapper)
                    break
        asset = BASE / "assets" / f"csv-workbench-v0.3.0-{platform}.{extension}"
        with zipfile.ZipFile(wrapper) as archive:
            assert archive.namelist() == [inner], archive.namelist()
            info = archive.getinfo(inner)
            assert not info.is_dir() and 0 < info.file_size < 2 * 1024 ** 3
            if not asset.exists():
                partial = asset.with_suffix(asset.suffix + ".part")
                with archive.open(inner) as source, partial.open("wb") as target:
                    while chunk := source.read(1024 * 1024):
                        target.write(chunk)
                assert partial.stat().st_size == info.file_size
                partial.replace(asset)
            assert asset.stat().st_size == info.file_size
            with archive.open(inner) as stream:
                inner_hash = hashlib.file_digest(stream, "sha256").hexdigest()
            assert digest(asset) == inner_hash
        record = {"platform": platform, "artifact_id": a["id"], "artifact_name": name,
                  "artifact": a, "wrapper_path": str(wrapper.relative_to(ROOT)),
                  "wrapper_bytes": wrapper.stat().st_size, "wrapper_sha256_verified": expected,
                  "artifact_digest": a["digest"], "inner_archive": inner,
                  "release_asset": asset.name, "path": str(asset.relative_to(ROOT)),
                  "bytes": asset.stat().st_size, "sha256": inner_hash,
                  "inner_bytes_extracted_unchanged": True, "rebuilt_or_repacked": False}
        (BASE / f"download-{platform}.json").write_text(json.dumps(record, indent=2) + "\n")
        print(f"{platform}: complete wrapper and unchanged inner verified", flush=True)
        return record

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            packages = list(pool.map(prepare, MAPPING.items()))
    finally:
        os.environ.pop("GH_TOKEN", None)
    report = {"source_commit": SHA, "version": "0.3.0", "ci": run, "packages": packages,
              "finished_utc": datetime.now(timezone.utc).isoformat(),
              "scope": "Complete wrapper/inner integrity only; binary inspection follows. No tag, draft, upload, publication or app launch."}
    (BASE / "download-provenance.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
