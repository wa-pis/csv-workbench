"""Verify fresh anonymous v0.3.0 public downloads after publication.

Run only after publication, with reviewed expected identities:
  python verify_public_downloads.py --manifest EXPECTED.json \
      --prepared-sums PREPARED/SHA256SUMS --output-dir NEW_DIRECTORY

Manifest: {repository, source_commit, tag, release_id, assets: [
  {id, name, bytes, sha256, url}, ... five entries ...], ci_run_id?: int}.
The directory must not exist. Failed runs retain owned partial files and a failed
report; use another fresh directory for a new run. This does not inspect or launch
applications. Run the separate static package inspector on the verified archives.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPOSITORY = "wa-pis/csv-workbench"
TAG = "v0.3.0"
API = f"https://api.github.com/repos/{REPOSITORY}"
READ_BYTES = 1024 * 1024
MAX_METADATA = 4 * 1024 * 1024
MAX_SUMS = 64 * 1024
ARCHIVES = {
    f"csv-workbench-{TAG}-windows-x64.zip",
    f"csv-workbench-{TAG}-linux-x64.tar.gz",
    f"csv-workbench-{TAG}-macos-x64.zip",
    f"csv-workbench-{TAG}-macos-arm64.zip",
}


class VerificationError(RuntimeError):
    pass


class IncompleteTransferError(RuntimeError):
    """A clean short EOF is transient transport failure, not bad identity."""


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def safe_error(error):
    # Never use HTTP/URL exception strings: they may contain signed redirects.
    if isinstance(error, VerificationError):
        return str(error)
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTPError {error.code}"
    return type(error).__name__


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def integer(value):
    return type(value) is int and value > 0


def load_expected(path, sums_path):
    with path.open("rb") as stream:
        raw = stream.read(READ_BYTES + 1)
    require(len(raw) <= READ_BYTES, "Expected manifest exceeds bound")
    manifest = json.loads(raw)
    require(manifest["repository"] == REPOSITORY and manifest["tag"] == TAG,
            "Unexpected repository or release tag")
    require(re.fullmatch(r"[0-9a-f]{40}", manifest["source_commit"]) is not None,
            "Expected full candidate SHA")
    require(integer(manifest["release_id"]), "Expected positive release ID")
    require("ci_run_id" not in manifest or integer(manifest["ci_run_id"]),
            "Expected positive CI run ID when provided")
    assets = manifest["assets"]
    require(isinstance(assets, list) and len(assets) == 5,
            "Expected exactly five assets")
    require({a["name"] for a in assets} == ARCHIVES | {"SHA256SUMS"},
            "Expected four v0.3.0 archives and SHA256SUMS")
    require(len({a["id"] for a in assets}) == 5, "Duplicate expected asset IDs")
    for asset in assets:
        require(integer(asset["id"]) and integer(asset["bytes"]),
                "Expected positive asset ID and byte count")
        require(re.fullmatch(r"[0-9a-f]{64}", asset["sha256"]) is not None,
                "Expected complete lowercase SHA-256")
        url = f"https://github.com/{REPOSITORY}/releases/download/{TAG}/{asset['name']}"
        require(asset["url"] == url, "Expected pinned canonical public asset URL")
    with sums_path.open("rb") as stream:
        prepared_sums = stream.read(MAX_SUMS + 1)
    require(len(prepared_sums) <= MAX_SUMS, "Prepared SHA256SUMS exceeds bound")
    archive_assets = sorted((a for a in assets if a["name"] in ARCHIVES),
                            key=lambda a: a["name"])
    expected_sums = "".join(f"{a['sha256']}  {a['name']}\n" for a in archive_assets).encode("ascii")
    require(prepared_sums == expected_sums,
            "Prepared SHA256SUMS differs from expected archive names and hashes")
    sums_asset = next(a for a in assets if a["name"] == "SHA256SUMS")
    require(sums_asset["bytes"] == len(prepared_sums)
            and sums_asset["sha256"] == hashlib.sha256(prepared_sums).hexdigest(),
            "Prepared SHA256SUMS identity differs from manifest")
    return manifest, prepared_sums, hashlib.sha256(raw).hexdigest()


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, records):
        self.records = records

    def redirect_request(self, request, response, code, message, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        host = target.hostname or ""
        require(target.scheme == "https" and target.username is None
                and target.password is None and target.port in (None, 443)
                and (host in {"github.com", "api.github.com"}
                     or host.endswith(".githubusercontent.com")),
                "Refused non-HTTPS or non-GitHub redirect")
        self.records.append({"status": code, "target_host": host})
        redirected = super().redirect_request(request, response, code, message, headers, newurl)
        if redirected is not None:
            require(not any(k.lower() in {"authorization", "proxy-authorization", "cookie", "cookie2"}
                            for k, _ in redirected.header_items()),
                    "Unexpected credential header on redirect")
        return redirected


class AnonymousHTTP:
    def __init__(self, attempts):
        self.attempts = attempts
        self.redirects = []
        self.metadata_requests = []
        context = ssl.create_default_context()
        require(context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED,
                "TLS verification must remain enabled")
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context),
            SafeRedirect(self.redirects))

    def open(self, url, headers=None):
        # No cookie processor, authentication handler, token, or ambient opener.
        request_headers = {
            "User-Agent": "csv-workbench-public-release-verifier/0.3.0",
            "Accept-Encoding": "identity",
            "Cache-Control": "no-cache, no-store",
            "Pragma": "no-cache",
            **(headers or {}),
        }
        require(not any(k.lower() in {"authorization", "proxy-authorization", "cookie", "cookie2"}
                        for k in request_headers), "Anonymous requests only")
        separator = "&" if "?" in url else "?"
        request = urllib.request.Request(url + separator + f"verification={time.time_ns()}",
                                         headers=request_headers)
        return self.opener.open(request, timeout=45)

    def api(self, path):
        for attempt in range(1, self.attempts + 1):
            record = {"path": path, "attempt": attempt}
            self.metadata_requests.append(record)
            try:
                with self.open(API + path, {"Accept": "application/vnd.github+json"}) as response:
                    record["http_status"] = response.status
                    require(response.status == 200, "Metadata response must be HTTP 200")
                    require(response.headers.get("Content-Encoding", "identity") == "identity",
                            "Unexpected metadata content encoding")
                    raw = response.read(MAX_METADATA + 1)
                    require(len(raw) <= MAX_METADATA, "Metadata response exceeds bound")
                record["bytes"] = len(raw)
                record["sha256"] = hashlib.sha256(raw).hexdigest()
                return json.loads(raw)
            except Exception as error:
                record["error"] = safe_error(error)
                if isinstance(error, urllib.error.HTTPError):
                    error.close()
                if isinstance(error, VerificationError) or attempt == self.attempts:
                    raise VerificationError("Anonymous metadata request failed: " + safe_error(error)) from None
                time.sleep(min(2 ** (attempt - 1), 8))
        raise AssertionError("unreachable")


def verify_metadata(http, expected):
    release_id = expected["release_id"]
    release = http.api(f"/releases/{release_id}")
    by_tag = http.api(f"/releases/tags/{TAG}")
    latest = http.api("/releases/latest")
    for item in (release, by_tag, latest):
        require(item["id"] == release_id and item["tag_name"] == TAG
                and item["target_commitish"] == expected["source_commit"]
                and item["draft"] is False and item["prerelease"] is False,
                "Public release/tag/latest identity mismatch")
    target = http.api(f"/git/ref/tags/{TAG}")["object"]
    tag_objects = []
    for _ in range(5):
        tag_objects.append({"type": target["type"], "sha": target["sha"]})
        if target["type"] == "commit":
            break
        require(target["type"] == "tag"
                and re.fullmatch(r"[0-9a-f]{40}", target["sha"]) is not None,
                "Unexpected public tag object")
        target = http.api("/git/tags/" + target["sha"])["object"]
    require(target["type"] == "commit" and target["sha"] == expected["source_commit"],
            "Public tag resolves to a different candidate")
    actual = http.api(f"/releases/{release_id}/assets?per_page=100")
    require(isinstance(actual, list) and len(actual) == 5,
            "Public release must have exactly five assets")
    require(len({a["name"] for a in actual}) == len({a["id"] for a in actual}) == 5,
            "Duplicate public asset identity")
    asset_records = []
    for asset in expected["assets"]:
        matches = [a for a in actual if a["name"] == asset["name"]]
        require(len(matches) == 1, "Expected public asset missing")
        item = matches[0]
        require(item["id"] == asset["id"] and item["state"] == "uploaded"
                and item["size"] == asset["bytes"]
                and item["digest"] == "sha256:" + asset["sha256"]
                and item["browser_download_url"] == asset["url"],
                "Public asset ID/state/size/digest/URL mismatch")
        asset_records.append({k: item[k] for k in (
            "id", "name", "state", "size", "digest", "browser_download_url")})
    return {
        "checked_at_utc": utc_now(),
        "release": {k: release[k] for k in (
            "id", "html_url", "tag_name", "target_commitish", "draft", "prerelease", "published_at")},
        "tag_resolved_commit": target["sha"], "tag_objects": tag_objects,
        "is_latest": True, "assets": asset_records,
    }


def header_length(headers):
    value = headers.get("Content-Length")
    if value is None:
        return None
    require(re.fullmatch(r"[0-9]{1,20}", value) is not None,
            "Invalid response Content-Length")
    return int(value)


def download(http, asset, directory, range_bytes, record):
    destination = directory / asset["name"]
    partial = directory / (asset["name"] + ".part")
    require(not destination.exists() and not partial.exists(),
            "Refusing existing download path")
    offset = 0
    with partial.open("xb") as output:
        while offset < asset["bytes"]:
            requested_end = min(offset + range_bytes, asset["bytes"]) - 1
            for attempt in range(1, http.attempts + 1):
                observation = {"attempt": attempt, "offset": offset,
                               "requested_end": requested_end, "accepted": False}
                record["responses"].append(observation)
                redirect_start = len(http.redirects)
                try:
                    with http.open(asset["url"], {
                        "Range": f"bytes={offset}-{requested_end}",
                        "Accept": "application/octet-stream",
                    }) as response:
                        observation["http_status"] = response.status
                        require(response.headers.get("Content-Encoding", "identity") == "identity",
                                "Unexpected asset content encoding")
                        length = header_length(response.headers)
                        if response.status == 200:
                            require(offset == 0 and response.headers.get("Content-Range") is None,
                                    "HTTP 200 cannot append or contain Content-Range")
                            wanted = asset["bytes"]
                            observation["mode"] = "complete-200"
                        elif response.status == 206:
                            match = re.fullmatch(r"bytes ([0-9]{1,20})-([0-9]{1,20})/([0-9]{1,20})",
                                                 response.headers.get("Content-Range", ""))
                            require(match is not None, "Missing or invalid response Content-Range")
                            start, end, total = map(int, match.groups())
                            require(start == offset and start <= end == requested_end
                                    and end < total == asset["bytes"],
                                    "Response range offset/end/total mismatch")
                            wanted = end - start + 1
                            observation["mode"] = "validated-206"
                            observation["content_range"] = {"start": start, "end": end, "total": total}
                        else:
                            raise VerificationError("Asset response must be HTTP 200 or 206")
                        require(length is None or length == wanted,
                                "Response Content-Length differs from accepted body size")
                        observation["content_length"] = length
                        received = 0
                        while chunk := response.read(min(READ_BYTES, wanted - received + 1)):
                            received += len(chunk)
                            observation["bytes_received"] = received
                            require(received <= wanted, "Asset response exceeded accepted body size")
                            output.write(chunk)
                        if received != wanted:
                            raise IncompleteTransferError("Incomplete asset response body")
                    offset += received
                    observation["accepted"] = True
                    observation["next_offset"] = offset
                    break
                except Exception as error:
                    observation["error"] = safe_error(error)
                    if isinstance(error, urllib.error.HTTPError):
                        observation["http_status"] = error.code
                        error.close()
                    output.seek(offset)
                    output.truncate()
                    if isinstance(error, VerificationError) or attempt == http.attempts:
                        raise VerificationError("Public download failed: " + asset["name"]
                                                + ": " + safe_error(error)) from None
                    time.sleep(min(2 ** (attempt - 1), 8))
                finally:
                    observation["redirects"] = http.redirects[redirect_start:]
        output.flush()
        os.fsync(output.fileno())
    actual_hash = sha256(partial)
    require(partial.stat().st_size == asset["bytes"] and actual_hash == asset["sha256"],
            "Complete public asset byte count or SHA-256 mismatch")
    # Exclusive same-directory publication: never replace a file that appeared later.
    os.link(partial, destination)
    partial.unlink()
    record.update({"bytes": offset, "sha256": actual_hash, "path": str(destination),
                   "matches_uploaded_asset": True, "download_authenticated": False})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--prepared-sums", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--range-bytes", type=int, default=8 * 1024 * 1024)
    parser.add_argument("--attempts", type=int, default=4)
    args = parser.parse_args()
    require(READ_BYTES <= args.range_bytes <= 64 * READ_BYTES,
            "Range size must be between 1 and 64 MiB")
    require(1 <= args.attempts <= 5, "Attempts must be between 1 and 5")
    expected, prepared_sums, manifest_hash = load_expected(args.manifest, args.prepared_sums)
    args.output_dir.mkdir(parents=True, exist_ok=False)
    http = None
    report = {
        "started_at_utc": utc_now(), "status": "running", "source_commit": expected["source_commit"],
        "ci_run_id": expected.get("ci_run_id"), "expected_manifest_sha256": manifest_hash,
        "ci_run_id_source": "Reviewed expected manifest; CI is not re-queried by this downloader",
        "downloads_authenticated": False, "public_assets": [], "application_execution": False,
        "static_archive_inspection": "Separate required inspector; not performed by this downloader",
    }
    failed = False
    try:
        http = AnonymousHTTP(args.attempts)
        report["pre_download_metadata"] = verify_metadata(http, expected)
        for asset in sorted(expected["assets"], key=lambda a: a["name"]):
            record = {"asset_id": asset["id"], "name": asset["name"], "url": asset["url"], "responses": []}
            report["public_assets"].append(record)
            download(http, asset, args.output_dir, args.range_bytes, record)
        require((args.output_dir / "SHA256SUMS").read_bytes() == prepared_sums,
                "Published SHA256SUMS is not byte-equal to prepared file")
        report["checksum_file_byte_equal_to_prepared"] = True
        final = verify_metadata(http, expected)
        report.update({"post_download_metadata": final, "post_download_metadata_rechecked": True,
                       "release": final["release"], "tag_resolved_commit": final["tag_resolved_commit"],
                       "is_latest": True, "status": "passed", "verified_at_utc": utc_now()})
    except (Exception, KeyboardInterrupt) as error:
        failed = True
        report.update({"status": "failed", "failed_at_utc": utc_now(), "error": safe_error(error)})
    finally:
        report["metadata_requests"] = http.metadata_requests if http is not None else []
        with (args.output_dir / "public-verification.json").open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2)
            stream.write("\n")
    print(json.dumps({"status": report["status"],
                      "evidence": str(args.output_dir / "public-verification.json")}))
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Exception, KeyboardInterrupt) as error:
        print("Public verification stopped: " + safe_error(error), file=sys.stderr)
        raise SystemExit(1) from None
