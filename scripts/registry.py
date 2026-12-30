"""Registry validation and deterministic allocation. SPDX-License-Identifier: MIT."""

import argparse
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker


ROOT = Path(__file__).resolve().parents[1]
PERMANENT = re.compile(r"CICDER-([0-9]{4})-([0-9]{4,})")
PENDING = re.compile(
    r"exposures/(\d{4})/CICDER-PENDING-[0-9a-f]{8}-[0-9a-f]{4}-"
    r"[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.json"
)
INLINE_MEDIA = re.compile(
    r"!\s*\[|<\s*(?:img|picture|video|audio|svg|iframe|object|embed)\b|"
    r"data\s*:", re.I
)
BASE64_TEXT = re.compile(r"(?:^|[^A-Za-z0-9+/])[A-Za-z0-9+/]{120,}={0,2}")


class Invalid(ValueError):
    pass


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def decode(raw):
    def invalid_constant(value):
        raise Invalid(f"invalid JSON constant {value}")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                      parse_constant=invalid_constant)


def tree_records(ref):
    records = {}
    for entry in git("ls-tree", "-rz", ref, "--", "exposures").split(b"\0"):
        if not entry:
            continue
        metadata, raw_path = entry.split(b"\t", 1)
        mode, kind, oid = metadata.decode().split()
        path = raw_path.decode()
        if (mode, kind) != ("100644", "blob"):
            raise Invalid(f"{path}: expected a regular non-executable file")
        raw = git("cat-file", "blob", oid)
        if path == "exposures/.gitkeep" and not raw:
            continue
        records[path] = raw
    return records


def local_records():
    records = {}
    for path in (ROOT / "exposures").rglob("*"):
        if path.is_symlink() or (path.is_dir() and path.suffix):
            raise Invalid(f"{path}: unexpected filesystem entry")
        if path.is_dir():
            continue
        name = path.relative_to(ROOT).as_posix()
        if name == "exposures/.gitkeep" and path.stat().st_size == 0:
            continue
        if not path.is_file() or path.stat().st_mode & 0o111:
            raise Invalid(f"{name}: expected a regular non-executable file")
        records[name] = path.read_bytes()
    return records


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def check_record(path, value):
    for text in strings(value):
        if not text.strip() or INLINE_MEDIA.search(text) or any(
            ord(char) < 32 and char not in "\t\n\r" for char in text
        ):
            raise Invalid("blank text, control character, or embedded media")
        is_url = text.lower().startswith(("http://", "https://")) and not any(
            char.isspace() for char in text
        )
        if is_url:
            url = urlsplit(text)
            if not url.hostname or url.username or url.password or "\\" in text:
                raise Invalid("invalid web URL")
            _ = url.port
        elif BASE64_TEXT.search(text):
            raise Invalid("possible embedded base64 media")

    identifier = value["id"]
    if identifier == "CICDER-PENDING":
        match = PENDING.fullmatch(path)
        if not match or int(match[1]) < 2026:
            raise Invalid("invalid pending path")
    else:
        year, sequence = PERMANENT.fullmatch(identifier).groups()
        number = int(sequence)
        if number == 0 or f"{number:04d}" != sequence:
            raise Invalid("non-canonical permanent sequence")
        if path != f"exposures/{year}/{identifier}.json":
            raise Invalid("path does not match identifier")
        if value["published_date"][:4] != year or year < "2026":
            raise Invalid("identifier year does not match publication")
        if not PENDING.fullmatch(value["provenance"]["submission_path"]):
            raise Invalid("invalid source submission path")

    timeline = [event["date"] for event in value["timeline"]]
    corrections = [event["date"] for event in value.get("corrections", [])]
    for dates in (timeline, corrections):
        if dates != sorted(dates):
            raise Invalid("dates must be chronological")
    reserved = value.get("reserved_date")
    published = value.get("published_date")
    modified = value.get("modified_date")
    if published and (reserved and reserved > published or published > modified):
        raise Invalid("invalid reservation, publication or modification dates")
    if modified and any(day > modified for day in timeline):
        raise Invalid("timeline event after modification")
    if published and any(not published <= day <= modified for day in corrections):
        raise Invalid("correction date outside publication history")
    if "withdrawal" in value and not published <= value["withdrawal"]["date"] <= modified:
        raise Invalid("withdrawal date outside publication history")
    if identifier in value.get("related_ids", []):
        raise Invalid("record refers to itself")
    if value["validation"]["status"] == "verified" and not any(
        item["type"] in {"evidence", "advisory", "fix", "pull_request", "commit"}
        for item in value["references"]
    ):
        raise Invalid("verification requires a public evidence reference")


def validate(records, mode):
    schema = decode((ROOT / "schema/exposure.schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    parsed, seen = {}, {}
    for path, raw in sorted(records.items()):
        try:
            record = decode(raw)
            error = next(validator.iter_errors(record), None)
            if error is not None:
                field = ".".join(map(str, error.absolute_path)) or "record"
                raise Invalid(f"schema violation at {field} ({error.validator})")
            check_record(path, record)
            if mode != "proposal" and record["status"] == "pending":
                raise Invalid("placeholder cannot merge")
            keys = [("alias", alias.casefold()) for alias in record.get("aliases", [])]
            if record["id"] != "CICDER-PENDING":
                keys.append(("id", record["id"]))
                source = record["provenance"]
                keys.append(("submission", (source["submission"], source["submission_path"])))
            else:
                keys.append(("pending filename", Path(path).name))
            if record["status"] != "withdrawn":
                scope = sorted(json.dumps(item, sort_keys=True) for item in record["affected"])
                keys.append(("summary and scope", (" ".join(record["summary"].casefold().split()), tuple(scope))))
            for key in keys:
                if key in seen:
                    raise Invalid(f"duplicate {key[0]} also found in {seen[key]}")
                seen[key] = path
            parsed[path] = record
        except (ValueError, RecursionError) as error:
            raise Invalid(f"{path!r}: {error}") from error
    known = {value["id"] for value in parsed.values()}
    for path, record in parsed.items():
        if set(record.get("related_ids", [])) - known:
            raise Invalid(f"{path}: related identifiers must exist in the registry")
    return parsed


def changes(before, after, mode):
    if before.keys() - after.keys():
        raise Invalid("published records must be preserved at their original paths")
    added = after.keys() - before.keys()
    for path in added:
        status = after[path]["status"]
        if (mode, status) not in {("proposal", "pending"), ("publication", "published")}:
            raise Invalid(f"{path}: new records require the publication workflow")
    for path, old in before.items():
        new = after[path]
        if new == old:
            continue
        if mode in {"proposal", "publication"}:
            raise Invalid(f"{path}: submissions cannot edit existing records")
        for field in ("id", "published_date", "reserved_date", "provenance"):
            if old.get(field) != new.get(field):
                raise Invalid(f"{path}: immutable {field}")
        if old["status"] == "withdrawn" and new["status"] != "withdrawn":
            raise Invalid(f"{path}: withdrawal is permanent")
        if old.get("withdrawal") and old["withdrawal"] != new.get("withdrawal"):
            raise Invalid(f"{path}: withdrawal history is immutable")
        prior = old.get("corrections", [])
        current = new.get("corrections", [])
        if (current[:len(prior)] != prior or len(current) <= len(prior)
                or new["modified_date"] < old["modified_date"]
                or current[len(prior)]["date"] < old["modified_date"]
                or current[-1]["date"] != new["modified_date"]):
            raise Invalid(f"{path}: updates require an appended, dated correction")
    return sorted(added)


def allocate(before, pending, day, provenance):
    if day.year < 2026:
        raise Invalid("allocation starts in 2026")
    sequences = [int(value["id"].rsplit("-", 1)[1]) for value in before.values()
                 if value["id"].startswith(f"CICDER-{day.year}-")]
    number = max(sequences, default=0)
    result = {}
    for path, record in sorted(pending.items()):
        number += 1
        identifier = f"CICDER-{day.year}-{number:04d}"
        result[f"exposures/{day.year}/{identifier}.json"] = dict(
            record, id=identifier, status="published", published_date=day.isoformat(),
            modified_date=day.isoformat(), provenance=dict(provenance, submission_path=path)
        )
    return result


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base")
    parser.add_argument("--candidate")
    parser.add_argument("--mode", choices=["proposal", "publication", "maintenance", "snapshot"],
                        default="proposal")
    args = parser.parse_args()
    records = tree_records(args.candidate) if args.candidate else local_records()
    try:
        candidate = validate(records, args.mode)
        if args.base:
            changes(validate(tree_records(args.base), "snapshot"), candidate, args.mode)
    except Invalid as error:
        parser.exit(1, f"Validation failed: {error}\n")
    print(f"Validated {len(candidate)} records ({args.mode})")


if __name__ == "__main__":
    main()
