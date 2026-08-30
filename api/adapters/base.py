from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol


class Capability(str, Enum):
    RTSP = "rtsp"
    ONVIF_DISCOVERY = "onvif_discovery"
    MJPEG = "mjpeg"
    FILE_PLAYBACK = "file_playback"
    PTZ = "ptz"


@dataclass
class ProbeResult:
    reachable: bool
    vendor: str | None = None
    detail: str | None = None


@dataclass
class StreamDescriptor:
    endpoint: str
    protocol: str
    vendor_id: str
    extra: dict = field(default_factory=dict)


@dataclass
class NormalizedStream:
    internal_rtsp_url: str
    source_protocol: str
    descriptor: StreamDescriptor


@dataclass
class HealthReport:
    reachable: bool
    detail: str | None = None


class CameraAdapter(Protocol):
    """Every adapter normalises whatever it speaks to a playable internal RTSP URL.
    Adding a vendor is one new file implementing this protocol plus one entry in
    ADAPTER_REGISTRY — no other code changes."""

    vendor_id: str

    def probe(self, endpoint: str, creds: dict | None = None) -> ProbeResult: ...
    def discover(self, endpoint: str, creds: dict | None = None) -> list[StreamDescriptor]: ...
    def open(self, descriptor: StreamDescriptor) -> NormalizedStream: ...
    def health(self, descriptor: StreamDescriptor) -> HealthReport: ...
    def capabilities(self) -> set[Capability]: ...
