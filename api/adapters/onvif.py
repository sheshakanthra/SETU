import socket
import urllib.request
import uuid
import xml.etree.ElementTree as ET

from .base import Capability, HealthReport, NormalizedStream, ProbeResult, StreamDescriptor

WSD_MULTICAST_ADDR = ("239.255.255.250", 3702)
WSD_NS = {"d": "http://schemas.xmlsoap.org/ws/2005/04/discovery"}

WSD_PROBE = """<?xml version="1.0" encoding="UTF-8"?>
<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"
            xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing"
            xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
            xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
  <e:Header>
    <w:MessageID>uuid:{msg_id}</w:MessageID>
    <w:To e:mustUnderstand="1">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>
    <w:Action e:mustUnderstand="1">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>
  </e:Header>
  <e:Body>
    <d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe>
  </e:Body>
</e:Envelope>"""

GET_DATE_TIME = """<?xml version="1.0" encoding="UTF-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">
  <s:Body>
    <GetSystemDateAndTime xmlns="http://www.onvif.org/ver10/device/wsdl"/>
  </s:Body>
</s:Envelope>"""


def _extract_xaddrs(data: bytes) -> list[str]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    xaddrs_el = root.find(".//d:XAddrs", WSD_NS)
    if xaddrs_el is None or not xaddrs_el.text:
        return []
    return xaddrs_el.text.split()


class OnvifAdapter:
    """WS-Discovery (UDP multicast) + device SOAP calls, per the ONVIF core spec.
    Untested against the sandbox, which only exposes plain RTSP — no ONVIF
    device is available here to discover or resolve a stream URI from."""

    vendor_id = "onvif"

    def probe(self, endpoint: str, creds: dict | None = None) -> ProbeResult:
        try:
            req = urllib.request.Request(
                endpoint,
                data=GET_DATE_TIME.encode(),
                method="POST",
                headers={"Content-Type": "application/soap+xml"},
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                reachable = resp.status == 200
            return ProbeResult(reachable=reachable, vendor="onvif", detail="GetSystemDateAndTime responded")
        except Exception as exc:
            return ProbeResult(reachable=False, detail=str(exc))

    def discover(self, endpoint: str, creds: dict | None = None) -> list[StreamDescriptor]:
        msg = WSD_PROBE.format(msg_id=uuid.uuid4())
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(3)
        descriptors: list[StreamDescriptor] = []
        try:
            sock.sendto(msg.encode(), WSD_MULTICAST_ADDR)
            while True:
                data, _addr = sock.recvfrom(65535)
                for xaddr in _extract_xaddrs(data):
                    descriptors.append(
                        StreamDescriptor(endpoint=xaddr, protocol="onvif", vendor_id=self.vendor_id)
                    )
        except OSError:
            pass
        finally:
            sock.close()
        return descriptors

    def open(self, descriptor: StreamDescriptor) -> NormalizedStream:
        # A real device: call the media service's GetStreamUri to resolve its RTSP URI.
        raise NotImplementedError("no ONVIF media service available to resolve a stream URI")

    def health(self, descriptor: StreamDescriptor) -> HealthReport:
        result = self.probe(descriptor.endpoint)
        return HealthReport(reachable=result.reachable, detail=result.detail)

    def capabilities(self) -> set[Capability]:
        return {Capability.ONVIF_DISCOVERY, Capability.PTZ}
