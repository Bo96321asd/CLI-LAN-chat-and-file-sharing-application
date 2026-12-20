"""TCP chat server (acceptor), per-connection receiver threads, and outgoing chat logic"""

import socket
import threading
import config
from typing import Callable, Optional, Tuple
from chat_core.state import AppState, PeerConnection
from network import protocol
from ui_transfer import file_transfer

class ChatManager:
    """Manage the TCP acceptor socket, receiver threads, and active chat sessions"""
    def __init__(self, state: AppState, notify: Callable[[str], None]) -> None:
        """Bind the TCP listening socket and prepare the acceptor thread"""
        self._state = state
        self._notify = notify
        self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_sock.bind(("", state.tcp_port))
        self._server_sock.listen(config.TCP_LISTEN_BACKLOG)
        self._server_sock.settimeout(config.TCP_ACCEPT_TIMEOUT)
        state.tcp_port = self._server_sock.getsockname()[1]
        self._acceptor_thread = threading.Thread(target = self._accept_loop, name = "TCPAcceptor", daemon = True)
    def start(self) -> None:
        """Start the TCP acceptor thread"""
        self._acceptor_thread.start()
    def stop(self) -> None:
        """Send an EXIT frame to all connected peers and close all TCP sockets"""
        for conn in self._state.get_all_connections():
            try:
                conn.send_all(protocol.encode_exit())
            except OSError:
                pass
            conn.close()
        try:
            self._server_sock.close()
        except OSError:
            pass
    def open_chat(self, target: str) -> bool:
        """Open or switch to a chat with a peer by name or list number"""
        peer = self._state.resolve_peer(target)
        if peer is None:
            self._notify(f"[LOG] User {target} is not online")
            return False
        existing = self._state.get_connection(peer.name)
        if self._state.current_partner == peer.name and existing is not None:
            self._notify(f"[LOG] Already chatting with {peer.name}")
            self._flush_unread(peer.name, is_switched = False)
            return True
        if existing is not None:
            self._state.set_current_partner(peer.name)
            if not self._flush_unread(peer.name, is_switched = True):
                self._notify(f"[LOG] Switched to {peer.name} ({peer.ip}:{peer.tcp_port})")
            return True
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(config.TCP_CONNECT_TIMEOUT)
            sock.connect((peer.ip, peer.tcp_port))
            sock.settimeout(None)
            sock.sendall(protocol.encode_join(self._state.name, self._state.tcp_port, role = "chat"))
        except OSError as exc:
            try:
                sock.close()
            except OSError:
                pass
            self._notify(f"[LOG] Failed to connect to {peer.name} ({peer.ip}:{peer.tcp_port}): {exc}")
            return False
        conn = PeerConnection(peer.name, sock)
        self._state.set_connection(peer.name, conn)
        self._state.set_current_partner(peer.name)
        self._spawn_receiver(sock = sock, addr = (peer.ip, peer.tcp_port), peer_name = peer.name, conn = conn, role = "chat")
        self._notify(f"[LOG] Connected to {peer.name} ({peer.ip}:{peer.tcp_port})")
        self._flush_unread(peer.name, is_switched = False)
        return True
    def send_message(self, text: str) -> bool:
        """Send a chat message to the current chat partner"""
        partner = self._state.current_partner
        if partner is None:
            self._notify(f"[LOG] Not in a chat. Use {config.CMD_CHAT} <name|number> first")
            return False
        conn = self._state.get_connection(partner)
        if conn is None:
            self._state.set_current_partner(None)
            self._notify(f"[LOG] Connection to {partner} is closed. Returned to main prompt")
            return False
        try:
            conn.send_all(protocol.encode_chat(text))
        except (OSError, ConnectionError) as exc:
            self._state.remove_connection(partner, expected = conn)
            self._state.set_current_partner(None)
            conn.close()
            self._notify(f"[LOG] Failed to send message to {partner} ({exc}). Returned to main prompt")
            return False
        self._state.record_outgoing(partner, text)
        self._notify(f"[{self._state.name}] {text}")
        return True
    def send_file(self, filepath: str) -> bool:
        """Send a file to the current chat partner on a separate thread"""
        partner = self._state.current_partner
        if partner is None:
            self._notify(f"[LOG] Not in a chat. Use {config.CMD_CHAT} <name|number> first")
            return False
        peer = self._state.get_peer(partner)
        if peer is None:
            self._notify(f"[LOG] Cannot send file because {partner} is offline")
            return False
        return file_transfer.send_file_async(state = self._state, peer = peer, raw_filepath = filepath, notify = self._notify)
    def leave_chat(self) -> None:
        """Close the current chat connection and return to the main prompt"""
        partner = self._state.current_partner
        if partner is None:
            self._notify("[LOG] You are not currently in a chat")
            return
        self._state.set_current_partner(None)
        conn = self._state.remove_connection(partner)
        if conn is not None:
            try:
                conn.send_all(protocol.encode_exit())
            except OSError:
                pass
            conn.close()
        self._notify(f"[LOG] Left chat with {partner}")
    def _flush_unread(self, peer_name: str, is_switched: bool) -> bool:
        """Display and clear all queued unread messages from a peer"""
        unread = self._state.pop_unread(peer_name)
        if not unread:
            return False
        if is_switched:
            self._notify(f"[LOG] Switched to {peer_name}")
        else:
            self._notify(f"[LOG] {len(unread)} unread message(s) from {peer_name}")
        for message in unread:
            self._notify(f"[{message.sender}] {message.text}")
        return True
    def _accept_loop(self) -> None:
        """Continuously accept incoming TCP connections and spawn receiver threads"""
        while not self._state.stop_event.is_set():
            try:
                client_sock, addr = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._state.stop_event.is_set():
                    break
                continue
            client_sock.settimeout(None)
            self._spawn_receiver(sock = client_sock, addr = addr, peer_name = None, conn = None, role = None)
    def _spawn_receiver(self, sock: socket.socket, addr: Tuple[str, int], peer_name: Optional[str], conn: Optional[PeerConnection], role: Optional[str]) -> None:
        """Start a daemon thread to receive frames from a single TCP socket"""
        thread = threading.Thread(target = self._receive_loop, args = (sock, addr, peer_name, conn, role), name = f"TCPReceiver-{peer_name or addr[0]}:{addr[1]}", daemon = True)
        thread.start()
    def _receive_loop(self, sock: socket.socket, addr: Tuple[str, int], peer_name: Optional[str], conn: Optional[PeerConnection], role: Optional[str]) -> None:
        """Read and dispatch LCP1 frames from a peer socket until disconnected"""
        graceful_bye = False
        try:
            while not self._state.stop_event.is_set():
                frame = protocol.read_frame(sock)
                if frame is None:
                    break
                frame_type = frame[0]
                if frame_type == config.TCP_CMD_JOIN:
                    _, ident_name, ident_port, ident_role = frame
                    peer_name = ident_name
                    role = ident_role
                    if self._state.get_peer(peer_name) is None:
                        self._state.update_insert_peer(name = peer_name, ip = addr[0], tcp_port = ident_port, status = "online")
                    if role == "chat":
                        conn = PeerConnection(peer_name, sock)
                        self._state.set_connection(peer_name, conn)
                elif frame_type == config.TCP_CMD_CHAT:
                    _, text = frame
                    if peer_name is None:
                        discovered = self._state.find_peer_by_ip(addr[0])
                        peer_name = (discovered.name if discovered is not None else f"{addr[0]}:{addr[1]}")
                    if role is None:
                        role = "chat"
                        conn = PeerConnection(peer_name, sock)
                        self._state.set_connection(peer_name, conn)
                    is_current, unread_count = self._state.record_incoming(peer_name, text)
                    if is_current:
                        self._notify(f"[{peer_name}] {text}")
                    else:
                        self._notify(f"[LOG] New message from {peer_name} ({unread_count} unread)")
                elif frame_type == config.TCP_CMD_SEND:
                    _, filename, file_size = frame
                    sender = peer_name
                    if sender is None:
                        discovered = self._state.find_peer_by_ip(addr[0])
                        sender = (discovered.name if discovered is not None else addr[0])
                    file_transfer.receive_file(sock = sock, sender_name = sender, filename = filename, file_size = file_size, downloads_directory = self._state.downloads_directory, notify = self._notify, stop_event = self._state.stop_event)
                    if role == "file":
                        break
                elif frame_type == config.TCP_CMD_EXIT:
                    graceful_bye = True
                    break
        except (ConnectionError, OSError, protocol.ProtocolError) as exc:
            if not self._state.stop_event.is_set() and role != "file":
                if isinstance(exc, protocol.ProtocolError):
                    self._notify(f"[LOG] Protocol error from {peer_name or addr[0]}: {exc}")
        finally:
            if conn is not None:
                conn.close()
            else:
                try:
                    sock.close()
                except OSError:
                    pass
            if role == "chat" and peer_name is not None:
                removed = self._state.remove_connection(peer_name, expected = conn)
                if removed is not None and not self._state.stop_event.is_set():
                    if self._state.current_partner == peer_name:
                        self._state.set_current_partner(None)
                        if graceful_bye:
                            self._notify(f"[LOG] {peer_name} closed the chat. Returned to main prompt")
                        else:
                            self._notify(f"[LOG] {peer_name} disconnected. Returned to main prompt")
                    elif graceful_bye:
                        self._notify(f"[LOG] {peer_name} closed the chat")
                    else:
                        self._notify(f"[LOG] Connection with {peer_name} is lost")