"""Thin wrapper around the S3 API used for the landing zone."""

from __future__ import annotations

import boto3
from botocore.exceptions import ClientError

from ingestion.config import IngestionSettings

def make_client(settings: IngestionSettings):
    return boto3.client(
        "s3",
        endpoint_url=settings.landing_endpoint,
        aws_access_key_id=settings.landing_access_key,
        aws_secret_access_key=settings.landing_secret_key,
        region_name=settings.landing_region,
    )


def ensure_bucket(client, bucket: str, region: str) -> None:
    """Create the bucket if it does not exist yet. Safe to call on every run."""
    try:
        client.head_bucket(Bucket=bucket)
        return
    except ClientError as err:
        if err.response["Error"]["Code"] not in ("404", "NoSuchBucket"):
            raise
    if region == "us-east-1":
        client.create_bucket(Bucket=bucket)
    else:
        client.create_bucket(
            Bucket=bucket,
            CreateBucketConfiguration={"LocationConstraint": region},
        )


def object_exists(client, bucket: str, key: str) -> bool:
    try:
        client.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as err:
        if err.response["Error"]["Code"] in ("404", "NoSuchKey"):
            return False
        raise
    

def put_bytes(client, bucket: str, key: str, data: bytes) -> None:
    client.put_object(Bucket=bucket, Key=key, Body=data)


def get_bytes(client, bucket: str, key: str) -> bytes:
    return client.get_object(Bucket=bucket, Key=key)["Body"].read()


def list_keys(client, bucket: str, prefix: str) -> list[str]:
    keys = []
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            keys.append(obj["Key"])
    return keys


 