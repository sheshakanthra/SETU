from .base import Capability, CameraAdapter, HealthReport, NormalizedStream, ProbeResult, StreamDescriptor
from .file import FileAdapter
from .mjpeg import MjpegAdapter
from .onvif import OnvifAdapter
from .rtsp import RtspAdapter

# One entry per vendor/protocol — adding a camera type means one new adapter
# file plus one line here, nothing else in the platform changes.
ADAPTER_REGISTRY: dict[str, CameraAdapter] = {
    "rtsp": RtspAdapter(),
    "onvif": OnvifAdapter(),
    "mjpeg": MjpegAdapter(),
    "file": FileAdapter(),
}
