import shutil
import subprocess
import urllib.request

from .base import Capability, HealthReport, NormalizedStream, ProbeResult, StreamDescriptor

MEDIAMTX_RTSP_BASE = "rtsp://mediamtx:8554/mjpeg"


def _slugify(endpoint: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in endpoint).strip("-")[:64]


class MjpegAdapter:
    """HTTP/MJPEG source. open() relays it into our own MediaMTX as RTSP via
    ffmpeg, so the rest of the platform only ever deals with RTSP."""

    vendor_id = "mjpeg"

    def probe(self, endpoint: str, creds: dict | None = None) -> ProbeResult:
        try:
            with urllib.request.urlopen(endpoint, timeout=3) as resp:
                content_type = resp.headers.get("Content-Type", "")
                return ProbeResult(
                    reachable="multipart" in content_type, vendor="mjpeg-http", detail=content_type
                )
        except Exception as exc:
            return ProbeResult(reachable=False, detail=str(exc))

    def discover(self, endpoint: str, creds: dict | None = None) -> list[StreamDescriptor]:
        return [StreamDescriptor(endpoint=endpoint, protocol="mjpeg", vendor_id=self.vendor_id)]

    def open(self, descriptor: StreamDescriptor) -> NormalizedStream:
        if not shutil.which("ffmpeg"):
            raise RuntimeError("ffmpeg not installed in this container")
        internal_url = f"{MEDIAMTX_RTSP_BASE}/{_slugify(descriptor.endpoint)}"
        subprocess.Popen(
            [
                "ffmpeg", "-loglevel", "warning", "-re",
                "-i", descriptor.endpoint,
                "-c:v", "copy", "-an", "-f", "rtsp", internal_url,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return NormalizedStream(internal_rtsp_url=internal_url, source_protocol="mjpeg", descriptor=descriptor)

    def health(self, descriptor: StreamDescriptor) -> HealthReport:
        result = self.probe(descriptor.endpoint)
        return HealthReport(reachable=result.reachable, detail=result.detail)

    def capabilities(self) -> set[Capability]:
        return {Capability.MJPEG}
