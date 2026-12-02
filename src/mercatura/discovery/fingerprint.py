import json
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Any

from pydantic import BaseModel

"""
===========================================================================================

SOURCE DISCOVERY CATALOGUE - IDENTITY FINGERPRINTING

===========================================================================================

This is the location of a number of reusable fingerprinting functions for the 
source discovery catalogue, for the purpose of reducing computational resource
use from unecessary rescanning of the source estate.

Hashing between raw source bytes and the structured metadata are kept seperate.
This is done so the raw source files are not canonicalized, as doing so would 
mean that physical changes to raw data would be concealed.

The underlying purpose is to persist previous source discovery observations, and
to verify a new source delivery against those observations withlut needing to 
parse each and every JSON record again.

-------------------------------------------------------------------------------------------

FUNCTIONS AND THEIR PURPOSE:

- sha256_bytes: serves to calculate the SHA256 digest of raw source bytes

- sha256_file: calculates a file digest WITHOUT loading it into memory

- canonical_json_bytes: Serializes metadata using deterministic JSON policy

- fingerprint_model: calculates the content fingerprint of a metadata model

===========================================================================================
"""


def sha256_bytes(content: bytes) -> str:

    return sha256(string=content).hexdigest()


def sha256_file(path: Path) -> str:

    with path.open(mode="rb") as source_file:
        return file_digest(
            source_file,
            "sha256",
        ).hexdigest()


def canonical_json_bytes(model: BaseModel) -> bytes:

    document: dict[str, Any] = model.model_dump(mode="json")

    return json.dumps(
        obj=document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode(encoding="utf-8")


def fingerprint_model(model: BaseModel) -> str:

    return sha256_bytes(content=canonical_json_bytes(model))
