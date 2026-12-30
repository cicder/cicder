"""Build and publish a checksummed snapshot. SPDX-License-Identifier: MIT."""

from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from publish import GitHub
from registry import Invalid, encode, git, tree_records, validate


def snapshot(ref):
    commit = git("rev-parse", f"{ref}^{{commit}}").decode().strip()
    records = validate(tree_records(commit), "snapshot")
    return commit, encode({"commit": commit, "records": list(records.values())})


def snapshot_tag(existing, day):
    prefix = f"registry/{day}"
    occupied = set(existing)
    counter = 1
    while True:
        tag = prefix if counter == 1 else f"{prefix}.{counter}"
        if tag not in occupied:
            return tag
        counter += 1


def main():
    api = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"])
    if not api.request("/immutable-releases", missing=True):
        raise Invalid("enable immutable releases before publishing snapshots")
    commit, data = snapshot(os.environ["GITHUB_SHA"])
    day = datetime.now(timezone.utc).date()
    # Drafts are keyed by this dispatch run so a retry never overwrites a release.
    marker = f"CICDER snapshot run {os.environ['GITHUB_RUN_ID']} at {commit}"
    releases = list(api.pages("/releases"))
    matching = [release for release in releases if release["body"] == marker]
    if matching:
        release, = matching
        if not release["draft"]:
            if not release["immutable"]:
                raise Invalid("existing published release is mutable")
            print(f"Snapshot already published: {release['tag_name']}")
            return
        tag = release["tag_name"]
    else:
        tags = {item["name"] for item in api.pages("/tags")}
        tags.update(release["tag_name"] for release in releases)
        tag = snapshot_tag(tags, day)
        release = api.request("/releases", "POST", {
            "tag_name": tag, "target_commitish": commit, "name": tag, "body": marker, "draft": True
        })
    ref = api.request(f"/git/ref/tags/{tag}", missing=True)
    if ref and (ref["object"]["type"], ref["object"]["sha"]) != ("commit", commit):
        raise Invalid(f"snapshot tag already points to a different object: {tag}")
    artifacts = {
        "registry.json": data,
        "SHA256SUMS": f"{sha256(data).hexdigest()}  registry.json\n".encode(),
    }
    assets = {asset["name"]: asset for asset in release["assets"]}
    with TemporaryDirectory() as directory:
        for name, contents in artifacts.items():
            previous = assets.get(name)
            if previous and previous.get("digest") == f"sha256:{sha256(contents).hexdigest()}":
                continue
            if previous:
                api.request(f"/releases/assets/{previous['id']}", "DELETE")
            path = Path(directory) / name
            path.write_bytes(contents)
            subprocess.run(["gh", "release", "upload", tag, str(path),
                            "--repo", api.repository], check=True)
    if not ref:
        api.request("/git/refs", "POST", {"ref": f"refs/tags/{tag}", "sha": commit})
    published = api.request(f"/releases/{release['id']}", "PATCH", {"draft": False})
    if not published["immutable"]:
        raise Invalid("GitHub did not mark the published release immutable")
    print(f"Published {tag} at {commit}")


if __name__ == "__main__":
    main()
