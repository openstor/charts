#!/usr/bin/env python3
"""S3 data-plane checks for the OpenStor Helm chart E2E suite.

Subcommands:
  full    Create a bucket, upload simple/multipart objects, verify reads,
          list, copy and delete everything (complete CRUD lifecycle).
  seed    Create a bucket with a fixed object set and write a manifest.
  verify  Read every object from the manifest, compare content hashes, then
          delete the objects and the bucket.

Connection settings come from the environment:
  E2E_S3_ENDPOINT, E2E_S3_ACCESS_KEY, E2E_S3_SECRET_KEY, optional E2E_S3_CA_FILE.
"""

import argparse
import hashlib
import io
import json
import os
import random
import sys
import uuid

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.config import Config


def required_env(name):
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"[s3_check] missing required environment variable {name}", file=sys.stderr)
        sys.exit(2)
    return value


ENDPOINT = required_env("E2E_S3_ENDPOINT").rstrip("/")
ACCESS_KEY = required_env("E2E_S3_ACCESS_KEY")
SECRET_KEY = required_env("E2E_S3_SECRET_KEY")
CA_FILE = os.environ.get("E2E_S3_CA_FILE", "").strip()

CLIENT = boto3.client(
    "s3",
    endpoint_url=ENDPOINT,
    region_name="us-east-1",
    aws_access_key_id=ACCESS_KEY,
    aws_secret_access_key=SECRET_KEY,
    verify=CA_FILE or True,
    config=Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        retries={"max_attempts": 10, "mode": "standard"},
        connect_timeout=15,
        read_timeout=120,
    ),
)

SMALL = b"hello openstor chart e2e\n"
NESTED = b"nested object payload\n"
BINARY = random.Random(7).randbytes(2 * 1024 * 1024)
MULTIPART = random.Random(11).randbytes(12 * 1024 * 1024)

OBJECTS = {
    "small.txt": SMALL,
    "nested/prefix/object.txt": NESTED,
    "binary.bin": BINARY,
    "multipart.bin": MULTIPART,
}

TRANSFER = TransferConfig(
    multipart_threshold=5 * 1024 * 1024,
    multipart_chunksize=5 * 1024 * 1024,
    max_concurrency=4,
)


def log(message):
    print(f"[s3_check] {message}", flush=True)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_body(resp):
    body = resp["Body"]
    digest = hashlib.sha256()
    size = 0
    try:
        while True:
            chunk = body.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    finally:
        body.close()
    return size, digest.hexdigest()


def list_keys(bucket, prefix=""):
    keys = []
    kwargs = {"Bucket": bucket}
    if prefix:
        kwargs["Prefix"] = prefix
    while True:
        resp = CLIENT.list_objects_v2(**kwargs)
        for item in resp.get("Contents", []):
            keys.append(item["Key"])
        if not resp.get("IsTruncated"):
            break
        kwargs["ContinuationToken"] = resp["NextContinuationToken"]
    return keys


def upload_object(bucket, key, data):
    if key == "multipart.bin":
        CLIENT.upload_fileobj(io.BytesIO(data), bucket, key, Config=TRANSFER)
        head = CLIENT.head_object(Bucket=bucket, Key=key)
        etag = head.get("ETag", "").strip('"')
        if "-" not in etag:
            raise AssertionError(f"expected multipart ETag for {key}, got {etag!r}")
        log(f"multipart uploaded {key} ({len(data)} bytes, etag={etag})")
        return
    CLIENT.put_object(Bucket=bucket, Key=key, Body=data)
    log(f"uploaded {key} ({len(data)} bytes)")


def upload_all(bucket):
    CLIENT.create_bucket(Bucket=bucket)
    log(f"created bucket {bucket}")
    for key, data in OBJECTS.items():
        upload_object(bucket, key, data)


def verify_contents(bucket):
    keys = set(list_keys(bucket))
    expected_keys = set(OBJECTS)
    if keys != expected_keys:
        raise AssertionError(f"bucket listing mismatch: got {sorted(keys)}, want {sorted(expected_keys)}")

    nested = list_keys(bucket, prefix="nested/")
    if nested != ["nested/prefix/object.txt"]:
        raise AssertionError(f"prefix listing mismatch: {nested}")

    for key, data in OBJECTS.items():
        head = CLIENT.head_object(Bucket=bucket, Key=key)
        if head["ContentLength"] != len(data):
            raise AssertionError(f"{key}: head ContentLength {head['ContentLength']} != {len(data)}")
        resp = CLIENT.get_object(Bucket=bucket, Key=key)
        size, digest = read_body(resp)
        if size != len(data) or digest != sha256(data):
            raise AssertionError(f"{key}: content mismatch (size={size}, sha256={digest})")
        log(f"verified {key} ({size} bytes, sha256={digest[:12]}...)")


def cleanup_bucket(bucket):
    keys = list_keys(bucket)
    for start in range(0, len(keys), 1000):
        batch = [{"Key": key} for key in keys[start : start + 1000]]
        CLIENT.delete_objects(Bucket=bucket, Delete={"Objects": batch, "Quiet": True})
    CLIENT.delete_bucket(Bucket=bucket)
    log(f"deleted {len(keys)} objects and bucket {bucket}")


def cmd_full(_args):
    bucket = f"e2e-{uuid.uuid4().hex[:12]}"
    upload_all(bucket)
    verify_contents(bucket)

    CLIENT.copy_object(
        Bucket=bucket,
        Key="copied.txt",
        CopySource={"Bucket": bucket, "Key": "small.txt"},
    )
    copied = CLIENT.get_object(Bucket=bucket, Key="copied.txt")["Body"].read()
    if copied != SMALL:
        raise AssertionError("copy_object produced different content")
    log("verified copy_object small.txt -> copied.txt")

    keys = set(list_keys(bucket))
    expected = set(OBJECTS) | {"copied.txt"}
    if keys != expected:
        raise AssertionError(f"post-copy listing mismatch: {sorted(keys)}")

    cleanup_bucket(bucket)
    remaining = CLIENT.list_buckets().get("Buckets", [])
    if any(item["Name"] == bucket for item in remaining):
        raise AssertionError(f"bucket {bucket} still listed after delete")
    log("full S3 CRUD + multipart + copy + list passed")


def cmd_seed(args):
    bucket = f"e2e-seed-{uuid.uuid4().hex[:12]}"
    upload_all(bucket)
    verify_contents(bucket)
    manifest = {
        "bucket": bucket,
        "objects": [
            {"key": key, "size": len(data), "sha256": sha256(data)}
            for key, data in OBJECTS.items()
        ],
    }
    with open(args.manifest, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2)
        handle.write("\n")
    log(f"wrote manifest {args.manifest}")


def cmd_verify(args):
    with open(args.manifest, encoding="utf-8") as handle:
        manifest = json.load(handle)
    bucket = manifest["bucket"]
    expected_keys = {item["key"] for item in manifest["objects"]}
    keys = set(list_keys(bucket))
    if keys != expected_keys:
        raise AssertionError(f"bucket listing mismatch after restart: {sorted(keys)}")
    for item in manifest["objects"]:
        resp = CLIENT.get_object(Bucket=bucket, Key=item["key"])
        size, digest = read_body(resp)
        if size != item["size"] or digest != item["sha256"]:
            raise AssertionError(
                f"{item['key']}: content mismatch after restart (size={size}, sha256={digest})"
            )
        head = CLIENT.head_object(Bucket=bucket, Key=item["key"])
        if head["ContentLength"] != item["size"]:
            raise AssertionError(f"{item['key']}: head ContentLength mismatch after restart")
        log(f"persisted {item['key']} verified ({size} bytes)")
    cleanup_bucket(bucket)
    log(f"verified {len(manifest['objects'])} persisted objects and cleaned up {bucket}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("full").set_defaults(func=cmd_full)

    seed_parser = subparsers.add_parser("seed")
    seed_parser.add_argument("--manifest", required=True)
    seed_parser.set_defaults(func=cmd_seed)

    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("--manifest", required=True)
    verify_parser.set_defaults(func=cmd_verify)

    args = parser.parse_args()
    log(f"endpoint={ENDPOINT} command={args.command} ca={CA_FILE or 'system'}")
    args.func(args)


if __name__ == "__main__":
    main()
