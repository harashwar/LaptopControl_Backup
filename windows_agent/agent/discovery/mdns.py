"""mDNS / DNS-SD local network service advertiser using zeroconf."""

from __future__ import annotations

import socket
from typing import Optional

from zeroconf import ServiceInfo, Zeroconf

from agent.logging_setup import get_logger

logger = get_logger("discovery.mdns")

SERVICE_TYPE = "_laptopcontrol._tcp.local."


def get_local_lan_ip() -> str:
    """Determine the primary local LAN IPv4 address without making external connections."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    try:
        hostname = socket.gethostname()
        ip = socket.gethostbyname(hostname)
        if ip:
            return ip
    except Exception:
        pass
    return "127.0.0.1"


class MdnsAdvertiser:
    """Publishes the LaptopControl agent on the local Wi-Fi network via mDNS."""

    def __init__(
        self,
        agent_id: str,
        agent_name: str,
        port: int,
        protocol_version: str = "1.0.0",
    ) -> None:
        self.agent_id = agent_id
        self.agent_name = agent_name
        self.port = port
        self.protocol_version = protocol_version
        self._zeroconf: Optional[Zeroconf] = None
        self._info: Optional[ServiceInfo] = None

    def start(self) -> None:
        """Start advertising the service on the local network."""
        if self._zeroconf is not None:
            return
        ip = get_local_lan_ip()
        safe_name = "".join(c if c.isalnum() or c in "-_" else "-" for c in self.agent_name)
        service_name = f"{safe_name}-{self.agent_id[:8]}.{SERVICE_TYPE}"
        properties = {
            "version": self.protocol_version,
            "agent_id": self.agent_id,
            "agent_name": self.agent_name,
        }
        self._info = ServiceInfo(
            type_=SERVICE_TYPE,
            name=service_name,
            addresses=[socket.inet_aton(ip)],
            port=self.port,
            properties=properties,
            server=f"{safe_name}.local.",
        )
        self._zeroconf = Zeroconf()
        self._zeroconf.register_service(self._info)
        logger.info(
            "mDNS service registered",
            extra={"extra_data": {"ip": ip, "port": self.port, "service": service_name}},
        )

    def stop(self) -> None:
        """Unregister the service and close zeroconf."""
        if self._zeroconf is None:
            return
        try:
            if self._info is not None:
                self._zeroconf.unregister_service(self._info)
            self._zeroconf.close()
        except Exception as exc:
            logger.warning("Failed to unregister mDNS service: %s", exc)
        finally:
            self._zeroconf = None
            self._info = None
