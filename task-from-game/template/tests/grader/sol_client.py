"""Runner-provided IAM route. This file contains neither a provider key nor an endpoint."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import quote

POLICY = Path(__file__).with_name("sol_policy.json")
_seen = set()


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def metadata(path):
    host = os.environ.get("SOL_METADATA_HOST", "metadata.google.internal")
    conn = http.client.HTTPConnection(host, timeout=10)
    try:
        conn.request("GET", "/computeMetadata/v1/instance/service-accounts/default/" + path,
                     headers={"Metadata-Flavor": "Google"})
        res = conn.getresponse()
        if res.status != 200:
            raise RuntimeError("Grade VM identity unavailable")
        return res.read()
    finally:
        conn.close()


def transfer(bucket, obj, body=None):
    path = f"/storage/v1/b/{bucket}/o"
    if body is None:
        url = path + "/" + quote(obj, safe="") + "?alt=media"
    else:
        url = "/upload" + path + "?uploadType=media&ifGenerationMatch=0&name=" + quote(obj, safe="")
    conn = http.client.HTTPSConnection("storage.googleapis.com", timeout=90)
    try:
        token = json.loads(metadata("token"))["access_token"]
        conn.request("GET" if body is None else "POST", url, body,
                     {"Content-Type":"application/json", "Authorization":"Bearer " + token})
        res = conn.getresponse()
        if res.status == 404 and body is None:
            return None
        if res.status != 200:
            raise RuntimeError(f"Judge exchange unavailable ({res.status})")
        return res.read()
    finally:
        conn.close()


def post(bucket, body, deadline):
    if not re.fullmatch("[a-z0-9][a-z0-9-]+", bucket):
        raise ValueError("Invalid exchange bucket")
    obj = json.loads(body)
    run, key = obj["run"], obj["item"]
    if not re.fullmatch("[0-9a-f]{32}",run) or not re.fullmatch("R[0-9]+",key):
        raise ValueError("Invalid judge request")
    prefix = os.environ.get("SOL_BROKER_AUDIENCE_PREFIX", "urn:visual-judge:v1:")
    audience = prefix + hashlib.sha256(body).hexdigest()
    proof = metadata("identity?format=full&audience=" + quote(audience,safe="")).decode("ascii")
    # The broker checks the VM identity before processing this request. The identity assertion is bound to these exact bytes.
    transfer(bucket, f"requests/{run}/{key}.json", proof.encode("ascii") + b"\n" + body)
    while time.time() < deadline:
        receipt = transfer(bucket, f"receipts/{run}/{key}.json")
        if receipt is not None:
            return json.loads(receipt)
        if transfer(bucket, f"receipts/{run}/{key}.error") is not None:
            raise RuntimeError("Sol returned no verified decision")
        time.sleep(5)
    raise TimeoutError("Verifier deadline expired waiting for Sol")


def allowed_models(policy):
    models = {policy["model"]}
    for name in policy.get("allowed_models", ()):
        if isinstance(name, str) and name.strip():
            models.add(name.strip())
    for name in os.environ.get("SOL_ALLOWED_MODELS", "").split(","):
        if name.strip():
            models.add(name.strip())
    return models


def invoke(item, request, images, folder):
    if not os.environ.get("SOL_RUNNER_CONFIG"):
        raise RuntimeError("Sol required. No approved judge connection. No grade.")
    config = json.loads(os.environ["SOL_RUNNER_CONFIG"])
    policy = json.loads(POLICY.read_bytes())
    key = item["id"]
    check(policy["protocol"] == 2, "Three-reading Sol policy required")
    envelope = dict(protocol=2, run=config["run"], package=config["package"], item=key,
                    request=request, images=[base64.b64encode(data).decode("ascii") for data in images])
    body = encode(envelope)
    batch = post(config["bucket"], body, config["deadline"])
    (folder / "provider.json").write_bytes(encode(batch))
    check(batch.get("protocol") == 2 and isinstance(batch.get("readings"), list)
          and len(batch["readings"]) == 3, "Sol receipt mismatch")
    models = allowed_models(policy)
    records = []
    for receipt in batch["readings"]:
        check(receipt["digest"] == hashlib.sha256(body).hexdigest()
              and receipt["effort"] == policy["effort"]
              and receipt["policy"] == hashlib.sha256(encode(policy)).hexdigest()
              and receipt["model"] in models
              and receipt["request_id"] not in _seen and receipt["protocol"] == 2
              and receipt["output_limit"] == "provider-default"
              and re.fullmatch("[a-f0-9]{64}", receipt["wire_sha256"])
              and receipt["wire_sha256"] == batch["readings"][0]["wire_sha256"]
              and receipt["model"] == batch["readings"][0]["model"], "Sol receipt mismatch")
        _seen.add(receipt["request_id"])
        decision = json.loads(receipt["original_decision"])
        check(set(decision) == {"sufficient", "level", "reason"}, "Invalid Sol response")
        records.append(dict(model=request["model"], request_id=receipt["request_id"], **decision))
    return records
