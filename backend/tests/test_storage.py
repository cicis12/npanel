from io import BytesIO

import boto3
import pytest
from botocore.stub import Stubber

from app.auth.security import AuthError
from app.storage import FileObjectStore, S3ObjectStore

KEY = "project-icons/" + "a" * 32 + ".png"


def test_s3_put_get_delete_use_the_sdk_contract_without_public_acl():
    client = boto3.client(
        "s3", region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test"
    )
    with Stubber(client) as stub:
        stub.add_response(
            "put_object",
            {},
            {"Bucket": "private-icons", "Key": KEY, "Body": b"pixels", "ContentType": "image/png"},
        )
        stub.add_response(
            "get_object", {"Body": BytesIO(b"pixels")}, {"Bucket": "private-icons", "Key": KEY}
        )
        stub.add_response("delete_object", {}, {"Bucket": "private-icons", "Key": KEY})
        store = S3ObjectStore("private-icons", client)
        store.put(KEY, b"pixels", "image/png")
        assert store.get(KEY) == b"pixels"
        store.delete(KEY)
        stub.assert_no_pending_responses()


def test_s3_denial_is_reported_without_exposing_provider_details():
    client = boto3.client(
        "s3", region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test"
    )
    with Stubber(client) as stub:
        stub.add_client_error(
            "get_object",
            service_error_code="AccessDenied",
            expected_params={"Bucket": "private-icons", "Key": KEY},
        )
        with pytest.raises(AuthError) as error:
            S3ObjectStore("private-icons", client).get(KEY)
        assert error.value.code == "storage_unavailable" and error.value.status == 503


def test_local_store_rejects_paths_and_round_trips_valid_private_objects(tmp_path):
    store = FileObjectStore(tmp_path)
    with pytest.raises(ValueError):
        store.put("../../outside.png", b"pixels", "image/png")
    store.put(KEY, b"pixels", "image/png")
    assert store.get(KEY) == b"pixels"
    assert (tmp_path / KEY).stat().st_mode & 0o777 == 0o600
    store.delete(KEY)
    with pytest.raises(AuthError) as error:
        store.get(KEY)
    assert error.value.status == 404


def test_bank_evidence_uses_private_document_limits_and_strict_keys(tmp_path):
    from app.storage import MAX_DOCUMENT_STORED_BYTES, checked_key, object_limit

    key = "bank-evidence/" + "b" * 32 + ".bin"
    assert checked_key(key) == key and object_limit(key) == MAX_DOCUMENT_STORED_BYTES
    content = b"e" * (300 * 1024)
    store = FileObjectStore(tmp_path)
    store.put(key, content, "application/octet-stream")
    assert store.get(key) == content
    with pytest.raises(ValueError):
        store.put("bank-evidence/../../original.bin", content, "application/octet-stream")
