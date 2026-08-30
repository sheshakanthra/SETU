import os
import shutil
import subprocess

from .base import Capability, HealthReport, NormalizedStream, ProbeResult, StreamDescriptor

MEDIAMTX_RTSP_BASE = "rtsp://mediamtx:8554/file"


class FileAdapter:
    """A local recorded clip, looped and relayed into our own MediaMTX as RTSP —
    the heterogeneous-source proof: same internal contract as a live camera."""

    vendor_id = "file"

    def probe(self, endpoint: str, creds: dict | None = None) -> ProbeResult:
        exists = os.path.isfile(endpoint)
        return ProbeResult(
            reachable=exists, vendor="local-file", detail="file exists" if exists else "file not found"
        )

    def discover(self, endpoint: str, creds: dict | None = None) -> list[StreamDescriptor]:
        return [StreamDescriptor(endpoint=endpoint, protocol="file", vendor_id=self.vendor_id)]

    def open(self, descriptor: StreamDescriptor) -> NormalizedStream:
        if not shutil.which("ffmpeg"):
            raise RuntimeError("ffmpeg not installed in this container")
        slug = os.path.splitext(os.path.basename(descriptor.endpoint))[0]
        internal_url = f"{MEDIAMTX_RTSP_BASE}/{slug}"
        subprocess.Popen(
            [
                "ffmpeg", "-loglevel", "warning", "-stream_loop", "-1", "-re",
                "-i", descriptor.endpoint,
                "-c", "copy", "-f", "rtsp", internal_url,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return NormalizedStream(internal_rtsp_url=internal_url, source_protocol="file", descriptor=descriptor)

    def health(self, descriptor: StreamDescriptor) -> HealthReport:
        result = self.probe(descriptor.endpoint)
        return HealthReport(reachable=result.reachable, detail=result.detail)

    def capabilities(self) -> set[Capability]:
        return {Capability.FILE_PLAYBACK}
