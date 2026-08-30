import socket
from urllib.parse import urlparse

from .base import Capability, HealthReport, NormalizedStream, ProbeResult, StreamDescriptor


class RtspAdapter:
    """Direct RTSP — what the sandbox's own cameras speak. Already our internal
    stream contract, so open() is a passthrough."""

    vendor_id = "rtsp"

    def _tcp_check(self, endpoint: str, timeout: float = 3.0) -> bool:
        parsed = urlparse(endpoint)
        try:
            with socket.create_connection((parsed.hostname, parsed.port or 554), timeout=timeout):
                return True
        except OSError:
            return False

    def probe(self, endpoint: str, creds: dict | None = None) -> ProbeResult:
        reachable = self._tcp_check(endpoint)
        return ProbeResult(
            reachable=reachable,
            vendor="generic-rtsp",
            detail="TCP connect to RTSP port succeeded" if reachable else "TCP connect failed",
        )

    def discover(self, endpoint: str, creds: dict | None = None) -> list[StreamDescriptor]:
        return [StreamDescriptor(endpoint=endpoint, protocol="rtsp", vendor_id=self.vendor_id)]

    def open(self, descriptor: StreamDescriptor) -> NormalizedStream:
        return NormalizedStream(
            internal_rtsp_url=descriptor.endpoint, source_protocol="rtsp", descriptor=descriptor
        )

    def health(self, descriptor: StreamDescriptor) -> HealthReport:
        reachable = self._tcp_check(descriptor.endpoint)
        return HealthReport(reachable=reachable)

    def capabilities(self) -> set[Capability]:
        return {Capability.RTSP}
