"""Shared application state for peers, conversations, and connections"""

import socket
import threading
import time
import config
from typing import Dict, List, Optional, Tuple, Union
from dataclasses import dataclass, field

@dataclass
class PeerInfo:
    """Peer"""
    name: str
    ip: str
    tcp_port: int
    status: str = "online"
    last_seen: float = field(default_factory=time.monotonic)
@dataclass
class ChatMessage:
    """Chat message"""
    sender: str
    text: str
    timestamp: float = field(default_factory=time.time)
class PeerConnection:
    """Wrapper around a peer's TCP chat socket"""
    def __init__(self, peer_name: str, sock: socket.socket) -> None:
        """Initialize a thread-safe TCP connection wrapper for a peer"""
        self.peer_name = peer_name
        self.sock = sock
        self.send_lock = threading.Lock()
        self.is_closed = False
    def send_all(self, data: bytes) -> None:
        """Send all bytes over the TCP socket"""
        with self.send_lock:
            if self.is_closed:
                raise ConnectionError("Socket is already is_closed")
            self.sock.sendall(data)
    def close(self) -> None:
        """Close the underlying TCP socket"""
        with self.send_lock:
            if self.is_closed:
                return
            self.is_closed = True
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
class AppState:
    """Store for all state shared across threads"""
    def __init__(self, name: str, tcp_port: int, udp_port: int = config.DEFAULT_UDP_PORT, broadcast_addr: Union[str, List[str]] = config.UDP_BROADCAST_ADDRESS, downloads_directory: str = "Downloads") -> None:
        """Initialize shared application configuration, locks, and runtime state"""
        self.name = name
        self.tcp_port = tcp_port
        self.udp_port = udp_port
        self.broadcast_addrs: List[str] = ([broadcast_addr] if isinstance(broadcast_addr, str) else list(broadcast_addr))
        self.downloads_directory = downloads_directory
        self.stop_event = threading.Event()
        self._lock = threading.RLock()
        self._status: str = "online"
        self._peers: Dict[str, PeerInfo] = {}
        self._last_listed_names: List[str] = []
        self._connections: Dict[str, PeerConnection] = {}
        self._current_partner: Optional[str] = None
        self._histories: Dict[str, List[ChatMessage]] = {}
        self._unread: Dict[str, List[ChatMessage]] = {}
    @property
    def status(self) -> str:
        """Status getter"""
        with self._lock:
            return self._status
    def set_status(self, new_status: str) -> None:
        """Set status"""
        with self._lock:
            self._status = new_status
    def update_insert_peer(self, name: str, ip: str, tcp_port: int, status: str = "online") -> Tuple[bool, Optional[str]]:
        """Insert or update a peer"""
        now = time.monotonic()
        with self._lock:
            existing = self._peers.get(name)
            if existing is None:
                self._peers[name] = PeerInfo(name = name, ip = ip, tcp_port = tcp_port, status = status, last_seen = now)
                return True, None
            prev_status = existing.status
            existing.ip = ip
            existing.tcp_port = tcp_port
            existing.status = status
            existing.last_seen = now
            changed_status = prev_status if prev_status != status else None
            return False, changed_status
    def remove_peer(self, name: str) -> Optional[PeerInfo]:
        """Remove peer"""
        with self._lock:
            return self._peers.pop(name, None)
    def expire_stale_peers(self, timeout: float = config.PEER_TIMEOUT) -> List[PeerInfo]:
        """Remove and return peers that have not been seen for more than timeout seconds"""
        now = time.monotonic()
        expired: List[PeerInfo] = []
        with self._lock:
            stale_names = [name for name, peer in self._peers.items() if now - peer.last_seen > timeout]
            for name in stale_names:
                expired.append(self._peers.pop(name))
        return expired
    def list_peers(self) -> List[PeerInfo]:
        """Return a sorted copy of online peers and remember the numbering order"""
        with self._lock:
            peers = sorted(self._peers.values(), key = lambda p: p.name.lower())
            self._last_listed_names = [p.name for p in peers]
            return [PeerInfo(name = p.name, ip = p.ip, tcp_port = p.tcp_port, status = p.status, last_seen = p.last_seen) for p in peers]
    def get_peer(self, name: str) -> Optional[PeerInfo]:
        """Return peer"""
        with self._lock:
            peer = self._peers.get(name)
            if peer is None:
                return None
            return PeerInfo(name = peer.name, ip = peer.ip, tcp_port = peer.tcp_port, status = peer.status, last_seen = peer.last_seen)
    def find_peer_by_ip(self, ip: str) -> Optional[PeerInfo]:
        """Find a unique peer by IP address"""
        with self._lock:
            matches = [p for p in self._peers.values() if p.ip == ip]
            if len(matches) == 1:
                p = matches[0]
                return PeerInfo(p.name, p.ip, p.tcp_port, p.status, p.last_seen)
            return None
    def resolve_peer(self, target: str) -> Optional[PeerInfo]:
        """Look up a peer"""
        with self._lock:
            if target.isdigit():
                index = int(target) - 1
                ordered = self._last_listed_names or sorted(self._peers.keys(), key = str.lower)
                if 0 <= index < len(ordered):
                    peer = self._peers.get(ordered[index])
                    if peer is not None:
                        return PeerInfo(peer.name, peer.ip, peer.tcp_port, peer.status, peer.last_seen)
                return None
            if target in self._peers:
                p = self._peers[target]
                return PeerInfo(p.name, p.ip, p.tcp_port, p.status, p.last_seen)
            target_lower = target.lower()
            for p in self._peers.values():
                if p.name.lower() == target_lower:
                    return PeerInfo(p.name, p.ip, p.tcp_port, p.status, p.last_seen)
            return None
    @property
    def current_partner(self) -> Optional[str]:
        """Return partner"""
        with self._lock:
            return self._current_partner
    def set_current_partner(self, peer_name: Optional[str]) -> None:
        """Set partner"""
        with self._lock:
            self._current_partner = peer_name
    def record_outgoing(self, peer_name: str, text: str) -> None:
        """Record outgoing chat message in peer history"""
        message = ChatMessage(sender = self.name, text = text)
        with self._lock:
            self._histories.setdefault(peer_name, []).append(message)
    def record_incoming(self, peer_name: str, text: str) -> Tuple[bool, int]:
        """Record an incoming message from peer_name"""
        message = ChatMessage(sender = peer_name, text = text)
        with self._lock:
            self._histories.setdefault(peer_name, []).append(message)
            if self._current_partner == peer_name:
                return True, 0
            unread_list = self._unread.setdefault(peer_name, [])
            unread_list.append(message)
            return False, len(unread_list)
    def pop_unread(self, peer_name: str) -> List[ChatMessage]:
        """Pop unread"""
        with self._lock:
            return self._unread.pop(peer_name, [])
    def get_unread_count(self, peer_name: str) -> int:
        """Return unread counter"""
        with self._lock:
            return len(self._unread.get(peer_name, []))
    def get_connection(self, peer_name: str) -> Optional[PeerConnection]:
        """Return the active connection for a peer"""
        with self._lock:
            conn = self._connections.get(peer_name)
            if conn is not None and conn.is_closed:
                self._connections.pop(peer_name, None)
                return None
            return conn
    def set_connection(self, peer_name: str, conn: PeerConnection) -> Optional[PeerConnection]:
        """Register a chat connection for peer_name and return the previous one (if any)"""
        with self._lock:
            previous = self._connections.get(peer_name)
            self._connections[peer_name] = conn
            return previous
    def remove_connection(self, peer_name: str, expected: Optional[PeerConnection] = None) -> Optional[PeerConnection]:
        """Remove the connection for peer_name"""
        with self._lock:
            current = self._connections.get(peer_name)
            if current is None:
                return None
            if expected is not None and current is not expected:
                return None
            return self._connections.pop(peer_name, None)
    def get_all_connections(self) -> List[PeerConnection]:
        """Return all connection"""
        with self._lock:
            return list(self._connections.values())