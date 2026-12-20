"""LAN peer discovery and presence broadcasting over UDP"""

import socket
import threading
import time
import config
from typing import Callable, List
from chat_core.state import AppState
from network import protocol

def create_udp_listener_socket(udp_port: int) -> socket.socket:
    """Create and bind a shared UDP listener socket"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(("", udp_port))
    sock.settimeout(config.UDP_RECEIVE_TIMEOUT)
    return sock
def get_local_ipv4_addresses() -> List[str]:
    """Return the list of active IPv4 addresses on this machine"""
    ips: List[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            primary_ip = probe.getsockname()[0]
            if primary_ip and not primary_ip.startswith(("127.", "169.254.")):
                ips.append(primary_ip)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips
def create_udp_broadcast_socket() -> socket.socket:
    """Create a UDP socket configured for sending broadcast packets"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    return sock
class PeerDiscovery:
    """Manage the UDP broadcaster and listener threads for LAN peer discovery"""
    def __init__(self, state: AppState, notify: Callable[[str], None]) -> None:
        """Initialize UDP sockets and background discovery threads"""
        self._state = state
        self._notify = notify
        self._wake_broadcaster = threading.Event()
        self._recv_sock = create_udp_listener_socket(state.udp_port)
        self._send_sock = create_udp_broadcast_socket()
        self._broadcaster_thread = threading.Thread(target = self._broadcaster_loop, name = "UDPBroadcaster", daemon = True)
        self._listener_thread = threading.Thread(target = self._listener_loop, name = "UDPListener", daemon = True)
    def start(self) -> None:
        """Start both the UDP listener and broadcaster threads"""
        self._listener_thread.start()
        self._broadcaster_thread.start()
    def broadcast_now(self) -> None:
        """Trigger an immediate presence broadcast"""
        self._wake_broadcaster.set()
    def stop(self) -> None:
        """Send a graceful quit notification packet and close the UDP sockets"""
        self._send_packet(protocol.encode_udp_quit(self._state.name, self._state.tcp_port))
        self._wake_broadcaster.set()
        for sock in (self._recv_sock, self._send_sock):
            try:
                sock.close()
            except OSError:
                pass
    def _send_packet(self, payload: bytes) -> None:
        """Send a UDP presence payload to all configured broadcast addresses"""
        for bcast_addr in self._state.broadcast_addrs:
            if bcast_addr == config.UDP_BROADCAST_ADDRESS:
                sent_any = False
                for local_ip in get_local_ipv4_addresses():
                    try:
                        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                            sock.bind((local_ip, 0))
                            sock.sendto(payload, (bcast_addr, self._state.udp_port))
                            sent_any = True
                    except OSError:
                        pass
                if not sent_any:
                    try:
                        self._send_sock.sendto(payload, (config.UDP_LOCAL_BROADCAST_ADDRESS, self._state.udp_port))
                    except OSError:
                        pass
            else:
                try:
                    self._send_sock.sendto(payload, (bcast_addr, self._state.udp_port))
                except OSError:
                    pass
    def _broadcaster_loop(self) -> None:
        """Periodically broadcast ALIVE packets until shutdown is signaled"""
        while not self._state.stop_event.is_set():
            self._wake_broadcaster.clear()
            payload = protocol.encode_udp_alive(self._state.name, self._state.tcp_port, self._state.status)
            self._send_packet(payload)
            self._wake_broadcaster.wait(timeout = config.UDP_BROADCAST_INTERVAL)
    def _listener_loop(self) -> None:
        """Listen for incoming UDP datagrams and periodically expire stale peers"""
        last_timeout_check = time.monotonic()
        while not self._state.stop_event.is_set():
            try:
                data, addr = self._recv_sock.recvfrom(config.UDP_BUFFER_SIZE)
                self._handle_datagram(data, addr[0])
            except socket.timeout:
                pass
            except OSError:
                if self._state.stop_event.is_set():
                    break
                time.sleep(0.1)
            now = time.monotonic()
            if now - last_timeout_check >= config.UDP_RECEIVE_TIMEOUT:
                last_timeout_check = now
                self._check_peer_timeouts()
    def _handle_datagram(self, data: bytes, sender_ip: str) -> None:
        """Decode and process an incoming UDP presence packet from a peer"""
        pkt = protocol.decode_udp_packet(data)
        if pkt is None:
            return
        peer_name = pkt["name"]
        peer_port = pkt["tcp_port"]
        if peer_name == self._state.name and peer_port == self._state.tcp_port:
            return
        if pkt["cmd"] == config.UDP_CMD_ALIVE:
            is_new, prev_status = self._state.update_insert_peer(name = peer_name, ip = sender_ip, tcp_port = peer_port, status = pkt["status"])
            if is_new:
                self._notify(f"[LOG] {peer_name} ({sender_ip}:{peer_port}) is now {pkt['status']}")
            elif prev_status is not None:
                self._notify(f"[LOG] {peer_name} is now {pkt['status']}")
        elif pkt["cmd"] == config.UDP_CMD_QUIT:
            removed = self._state.remove_peer(peer_name)
            if removed is not None:
                self._notify(f"[LOG] {removed.name} went offline")
    def _check_peer_timeouts(self) -> None:
        """Remove peers that have exceeded the timeout threshold and notify the user"""
        expired = self._state.expire_stale_peers(config.PEER_TIMEOUT)
        for peer in expired:
            self._notify(f"[LOG] {peer.name} went offline (timeout)")