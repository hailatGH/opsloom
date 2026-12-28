#!/usr/bin/env python3
"""Delete all objects from one or more S3-compatible buckets.

S3-compatible object stores do not have real folders. What looks like a folder is
just a key prefix, so this script deletes object keys only from the provided buckets.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import warnings

import boto3
import urllib3
from botocore.exceptions import ClientError
from urllib3.exceptions import InsecureRequestWarning

logger = logging.getLogger("s3-cleaner")

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
MAGENTA = "\033[35m"
CYAN = "\033[36m"
BRIGHT_RED = "\033[91m"
BRIGHT_GREEN = "\033[92m"
BRIGHT_YELLOW = "\033[93m"
BRIGHT_CYAN = "\033[96m"

LEVEL_COLORS = {
    logging.DEBUG: DIM,
    logging.INFO: CYAN,
    logging.WARNING: BRIGHT_YELLOW,
    logging.ERROR: BRIGHT_RED + BOLD,
    logging.CRITICAL: BRIGHT_RED + BOLD,
}


def color_enabled():
    if os.getenv("NO_COLOR"):
        return False
    if os.getenv("FORCE_COLOR", "").lower() in {"1", "true", "yes"}:
        return True
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def paint(text, *styles):
    value = str(text)
    if not styles or not color_enabled():
        return value
    return f"{''.join(styles)}{value}{RESET}"


class ColorFormatter(logging.Formatter):
    def format(self, record):
        created = self.formatTime(record, self.datefmt)
        message = record.getMessage()
        if not color_enabled():
            return f"{created}  {record.levelname:<7}  {message}"
        level_color = LEVEL_COLORS.get(record.levelno, "")
        return (
            f"{paint(created, DIM)}  "
            f"{paint(f'{record.levelname:<7}', level_color)}  "
            f"{message}"
        )


def configure_logging():
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(ColorFormatter("%(asctime)s  %(levelname)-7s  %(message)s", "%H:%M:%S"))
    handler.flush = sys.stdout.flush

    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.addHandler(handler)
    logger.propagate = False


def silence_insecure_request_warnings():
    warnings.filterwarnings("ignore", category=InsecureRequestWarning)
    urllib3.disable_warnings(InsecureRequestWarning)


def resolve_env_value(*names, default=None):
    for name in names:
        value = os.getenv(name)
        if value not in (None, ""):
            return value
    return default


def build_s3_client(
    *,
    endpoint_url=None,
    region_name=None,
    profile_name=None,
    access_key=None,
    secret_key=None,
    session_token=None,
    verify_ssl=True,
):
    endpoint_url = endpoint_url or resolve_env_value("AWS_ENDPOINT_URL", "S3_ENDPOINT_URL")
    region_name = region_name or resolve_env_value("AWS_REGION", "AWS_DEFAULT_REGION")
    profile_name = profile_name or resolve_env_value("AWS_PROFILE")
    access_key = access_key or resolve_env_value("AWS_ACCESS_KEY_ID")
    secret_key = secret_key or resolve_env_value("AWS_SECRET_ACCESS_KEY")
    session_token = session_token or resolve_env_value("AWS_SESSION_TOKEN")

    env_verify_ssl = resolve_env_value("AWS_VERIFY_SSL", "S3_VERIFY_SSL", default="true")
    if verify_ssl is True and env_verify_ssl.lower() in {"0", "false", "no"}:
        verify_ssl = False

    if verify_ssl is False:
        silence_insecure_request_warnings()

    session_kwargs = {}
    if profile_name:
        session_kwargs["profile_name"] = profile_name
    if region_name:
        session_kwargs["region_name"] = region_name

    session = boto3.Session(**session_kwargs)

    client_kwargs = {"service_name": "s3"}
    if endpoint_url:
        client_kwargs["endpoint_url"] = endpoint_url
    if region_name:
        client_kwargs["region_name"] = region_name
    if access_key:
        client_kwargs["aws_access_key_id"] = access_key
    if secret_key:
        client_kwargs["aws_secret_access_key"] = secret_key
    if session_token:
        client_kwargs["aws_session_token"] = session_token
    if verify_ssl is False:
        client_kwargs["verify"] = False

    return session.client(**client_kwargs)


def delete_bucket_objects(
    bucket_name,
    *,
    endpoint_url=None,
    region_name=None,
    profile_name=None,
    access_key=None,
    secret_key=None,
    session_token=None,
    verify_ssl=True,
    progress_label=None,
):
    s3_client = build_s3_client(
        endpoint_url=endpoint_url,
        region_name=region_name,
        profile_name=profile_name,
        access_key=access_key,
        secret_key=secret_key,
        session_token=session_token,
        verify_ssl=verify_ssl,
    )

    label = progress_label or bucket_name
    total_deleted = 0
    total_failed = 0
    page_number = 0
    paginator = s3_client.get_paginator("list_objects_v2")

    for page in paginator.paginate(Bucket=bucket_name):
        keys = page.get("Contents", [])
        if not keys:
            continue

        page_number += 1
        delete_payload = {
            "Objects": [{"Key": obj["Key"]} for obj in keys],
            "Quiet": True,
        }

        response = s3_client.delete_objects(Bucket=bucket_name, Delete=delete_payload)
        errors = response.get("Errors", [])
        deleted_count = len(keys) - len(errors)
        total_deleted += deleted_count
        total_failed += len(errors)

        logger.info(
            "%s  page %s  deleted %s  running total %s",
            label,
            paint(page_number, BOLD),
            paint(f"{deleted_count:,}", GREEN, BOLD),
            paint(f"{total_deleted:,}", BRIGHT_GREEN, BOLD),
        )

        for error in errors:
            logger.error(
                "%s  failed to delete '%s': %s",
                label,
                paint(error.get("Key", "<unknown>"), BRIGHT_RED, BOLD),
                paint(error.get("Message", "Unknown error"), RED),
            )

    if total_deleted == 0 and total_failed == 0:
        logger.info("%s  %s", label, paint("empty, nothing to delete", YELLOW))
    elif total_failed:
        logger.warning(
            "%s  %s  deleted %s  failed %s",
            label,
            paint("finished", BRIGHT_YELLOW, BOLD),
            paint(f"{total_deleted:,}", GREEN, BOLD),
            paint(f"{total_failed:,}", BRIGHT_RED, BOLD),
        )
    else:
        logger.info(
            "%s  %s  deleted %s  failed %s",
            label,
            paint("finished", BRIGHT_GREEN, BOLD),
            paint(f"{total_deleted:,}", BRIGHT_GREEN, BOLD),
            paint(f"{total_failed:,}", DIM),
        )

    return total_deleted


def build_parser():
    parser = argparse.ArgumentParser(
        description="Delete all object keys from the provided S3-compatible buckets."
    )
    parser.add_argument(
        "buckets",
        nargs="+",
        help="One or more bucket names to clean up. Folders are not deleted because S3 has no real directories.",
    )
    parser.add_argument(
        "--endpoint-url",
        help="S3-compatible endpoint URL, such as http://localhost:9000 for MinIO.",
    )
    parser.add_argument(
        "--region",
        help="AWS or S3-compatible region. Optional if your environment provides it.",
    )
    parser.add_argument(
        "--profile",
        help="AWS profile name. Useful when using AWS credentials or a local shared config file.",
    )
    parser.add_argument(
        "--access-key",
        help="Access key for S3-compatible storage.",
    )
    parser.add_argument(
        "--secret-key",
        help="Secret key for S3-compatible storage.",
    )
    parser.add_argument(
        "--session-token",
        help="Optional session token when using temporary credentials.",
    )
    parser.add_argument(
        "--no-verify-ssl",
        action="store_true",
        help="Disable TLS certificate verification for self-signed S3-compatible endpoints.",
    )
    return parser


def normalize_bucket_args(argv):
    if argv and argv[0] == "buckets" and len(argv) > 1:
        return argv[1:]
    return argv


def main(argv=None):
    configure_logging()
    parser = build_parser()
    args = parser.parse_args(normalize_bucket_args(sys.argv[1:] if argv is None else argv))

    if args.no_verify_ssl:
        silence_insecure_request_warnings()

    bucket_count = len(args.buckets)
    endpoint = args.endpoint_url or resolve_env_value("AWS_ENDPOINT_URL", "S3_ENDPOINT_URL") or "default AWS endpoint"
    logger.info(
        "%s %s bucket(s) at %s",
        paint("Starting cleanup of", CYAN, BOLD),
        paint(bucket_count, BRIGHT_CYAN, BOLD),
        paint(endpoint, BRIGHT_CYAN),
    )

    grand_total = 0
    failed_buckets = []

    for index, bucket_name in enumerate(args.buckets, start=1):
        label = f"{paint(f'[{index}/{bucket_count}]', MAGENTA, BOLD)} {paint(bucket_name, BRIGHT_CYAN, BOLD)}"
        logger.info("%s  %s", label, paint("cleaning", CYAN))
        try:
            grand_total += delete_bucket_objects(
                bucket_name,
                endpoint_url=args.endpoint_url,
                region_name=args.region,
                profile_name=args.profile,
                access_key=args.access_key,
                secret_key=args.secret_key,
                session_token=args.session_token,
                verify_ssl=not args.no_verify_ssl,
                progress_label=label,
            )
        except ClientError as exc:
            failed_buckets.append(bucket_name)
            logger.error("%s  %s %s", label, paint("could not clean bucket:", BRIGHT_RED, BOLD), paint(exc, RED))

    if failed_buckets:
        logger.error(
            "%s Deleted %s object(s). Failed buckets: %s",
            paint("Finished with errors.", BRIGHT_RED, BOLD),
            paint(f"{grand_total:,}", BRIGHT_GREEN, BOLD),
            paint(", ".join(failed_buckets), BRIGHT_RED, BOLD),
        )
        return 1

    logger.info(
        "%s Deleted %s object(s) across %s bucket(s)",
        paint("Done.", BRIGHT_GREEN, BOLD),
        paint(f"{grand_total:,}", BRIGHT_GREEN, BOLD),
        paint(bucket_count, BRIGHT_CYAN, BOLD),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
