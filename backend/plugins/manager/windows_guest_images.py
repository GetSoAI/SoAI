"""SoAI - Public registry blob downloads for Windows guests [backend/plugins/manager/windows_guest_images.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import SecurityError
from core.errors.external_service_exception import ExternalServiceError
from core.network.http_transport import build_pinned_host_extensions
from core.serialization.json_parsing import parse_json_dict
from core.serialization.sha256_hexdigest import require_canonical_sha256_hexdigest
from core.streaming.bounded_stream import bounded_byte_stream
from core.types.protocols import HttpClientProtocol

if TYPE_CHECKING:
    from core.network.http_download import URLAddressValidator

__all__ = ("RegistryBlob",)

_REPOSITORY = r"[a-z0-9]+(?:[._-][a-z0-9]+)*/[a-z0-9]+(?:[._-][a-z0-9]+)*"


@dataclass(frozen=True, slots=True)
class RegistryBlob:
    repository: str
    digest: str
    size: int

    def __post_init__(self) -> None:
        if not re.fullmatch(_REPOSITORY, self.repository) or len(self.repository) > 255:
            raise SecurityError("Invalid public image repository.")
        require_canonical_sha256_hexdigest(self.digest, label="Registry blob")

    async def download_request(
        self, client: HttpClientProtocol, validate_url: URLAddressValidator
    ) -> tuple[str, dict[str, str]]:
        url = (
            "https://auth.docker.io/token?service=registry.docker.io&scope=repository:"
            f"{self.repository}:pull"
        )
        addresses = await validate_url(url)
        async with client.stream(
            "GET",
            url,
            headers={"Accept-Encoding": "identity"},
            follow_redirects=False,
            timeout=30,
            extensions=(
                build_pinned_host_extensions(addresses, "auth.docker.io") if addresses else None
            ),
        ) as response:
            if response.status_code != 200:
                raise ExternalServiceError(
                    "The public container registry could not authorize the download."
                )
            payload = bytearray()
            async for chunk in bounded_byte_stream(response.aiter_raw(), maximum_bytes=65536):
                payload.extend(chunk)
        authorization = parse_json_dict(
            bytes(payload), field="registry authorization", reject_duplicate_keys=True
        )
        token = authorization.get("token")
        if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9._~+/-]+=*", token):
            raise SecurityError("Invalid public image download authorization.")
        return (
            f"https://registry-1.docker.io/v2/{self.repository}/blobs/sha256:{self.digest}",
            {"Authorization": f"Bearer {token}"},
        )
