"""Encoding and decoding for the LCP1 application-layer protocol"""

import os
import socket
import config
from typing import Optional, Tuple

class ProtocolError(Exception):
    """Raised when a TCP frame or UDP packet does not conform to the LCP1 format"""
def sanitize_field(value: str) -> str:
    """Strip protocol delimiters and newline characters from a header field"""
    return value.replace(config.PROTOCOL_DELIMITER, "_").replace("\r", "").replace("\n", "").strip()
def sanitize_filename(filename: str) -> str:
    """Strip directory components and unsafe characters from a filename"""
    base = os.path.basename(filename.replace("\\", "/"))
    safe = sanitize_field(base)
    return safe or "unnamed_file"
def format_file_size(num_bytes: int) -> str:
    """Format a byte count as a human-readable string"""
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"
def encode_udp_alive(name: str, tcp_port: int, status: str) -> bytes:
    """Encode a UDP presence and online-status announcement packet"""
    clean_name = sanitize_field(name)
    message = config.PROTOCOL_DELIMITER.join((config.PROTOCOL_VERSION, config.UDP_CMD_ALIVE, clean_name, str(tcp_port), status))
    return message.encode(config.ENCODING)
def encode_udp_quit(name: str, tcp_port: int) -> bytes:
    """Encode a UDP graceful-exit notification packet"""
    clean_name = sanitize_field(name)
    message = config.PROTOCOL_DELIMITER.join((config.PROTOCOL_VERSION, config.UDP_CMD_QUIT, clean_name, str(tcp_port)))
    return message.encode(config.ENCODING)
def decode_udp_packet(data: bytes) -> Optional[dict]:
    """Decode an LCP1 UDP packet and return None if invalid"""
    try:
        text = data.decode(config.ENCODING).strip()
    except UnicodeDecodeError:
        return None
    parts = text.split(config.PROTOCOL_DELIMITER)
    if len(parts) < 4 or parts[0] != config.PROTOCOL_VERSION:
        return None
    cmd = parts[1]
    if cmd == config.UDP_CMD_ALIVE and len(parts) == 5:
        name = parts[2].strip()
        status = parts[4].strip().lower()
        try:
            tcp_port = int(parts[3])
        except ValueError:
            return None
        if not name or not (1 <= tcp_port <= 65535):
            return None
        if status not in config.VALID_STATUSES:
            status = "online"
        return {"cmd": config.UDP_CMD_ALIVE, "name": name, "tcp_port": tcp_port, "status": status}
    if cmd == config.UDP_CMD_QUIT and len(parts) == 4:
        name = parts[2].strip()
        try:
            tcp_port = int(parts[3])
        except ValueError:
            return None
        if not name or not (1 <= tcp_port <= 65535):
            return None
        return {"cmd": config.UDP_CMD_QUIT, "name": name, "tcp_port": tcp_port}
    return None
def encode_join(name: str, tcp_port: int, role: str = "chat") -> bytes:
    """Encode a connection identification frame (JOIN)"""
    clean_name = sanitize_field(name)
    if role not in config.VALID_CONN_ROLES:
        raise ValueError(f"Invalid connection role: {role}")
    line = config.PROTOCOL_DELIMITER.join((config.PROTOCOL_VERSION, config.TCP_CMD_JOIN, clean_name, str(tcp_port), role))
    return (line + config.HEADER_TERMINATOR).encode(config.ENCODING)
def encode_chat(text: str) -> bytes:
    """Encode a UTF-8 chat message frame with its byte length in the header"""
    payload = text.encode(config.ENCODING)
    header = config.PROTOCOL_DELIMITER.join((config.PROTOCOL_VERSION, config.TCP_CMD_CHAT, str(len(payload)))) + config.HEADER_TERMINATOR
    return header.encode(config.ENCODING) + payload
def encode_file_header(filename: str, file_size: int) -> bytes:
    """Encode a file transfer header line (SEND)"""
    safe_name = sanitize_filename(filename)
    header = config.PROTOCOL_DELIMITER.join((config.PROTOCOL_VERSION, config.TCP_CMD_SEND, safe_name, str(file_size))) + config.HEADER_TERMINATOR
    return header.encode(config.ENCODING)
def encode_exit() -> bytes:
    """Encode a graceful session-close frame (EXIT)"""
    line = config.PROTOCOL_DELIMITER.join((config.PROTOCOL_VERSION, config.TCP_CMD_EXIT))
    return (line + config.HEADER_TERMINATOR).encode(config.ENCODING)
def recv_exact(sock: socket.socket, num_bytes: int) -> bytes:
    """Read exactly num_bytes bytes from a TCP socket"""
    if num_bytes == 0:
        return b""
    chunks = bytearray()
    remaining = num_bytes
    while remaining > 0:
        chunk = sock.recv(min(remaining, config.FILE_CHUNK_SIZE))
        if not chunk:
            raise ConnectionError("Connection closed before all expected bytes arrived")
        chunks.extend(chunk)
        remaining -= len(chunk)
    return bytes(chunks)
def recv_header_line(sock: socket.socket, max_len: int = config.MAX_HEADER_LEN) -> Optional[str]:
    """Read one byte at a time until the newline terminating a TCP header line"""
    buf = bytearray()
    while True:
        byte = sock.recv(1)
        if not byte:
            if not buf:
                return None
            raise ConnectionError("Connection closed mid-header")
        if byte == config.HEADER_TERMINATOR_BYTES:
            if not buf:
                continue
            return buf.decode(config.ENCODING, errors = "replace").rstrip("\r")
        buf.extend(byte)
        if len(buf) > max_len:
            raise ProtocolError("TCP header line exceeded maximum allowed length")
def read_frame(sock: socket.socket) -> Optional[Tuple]:
    """Read the next LCP1 frame or file header from a TCP socket"""
    header_line = recv_header_line(sock)
    if header_line is None:
        return None
    parts = header_line.split(config.PROTOCOL_DELIMITER)
    if len(parts) < 2 or parts[0] != config.PROTOCOL_VERSION:
        raise ProtocolError(f"Invalid LCP1 header: {header_line!r}")
    cmd = parts[1]
    if cmd == config.TCP_CMD_JOIN:
        if len(parts) != 5:
            raise ProtocolError(f"Malformed JOIN header: {header_line!r}")
        name = parts[2].strip()
        role = parts[4].strip()
        try:
            tcp_port = int(parts[3])
        except ValueError as exc:
            raise ProtocolError(f"Invalid TCP port in JOIN: {parts[3]!r}") from exc
        if not name or not (1 <= tcp_port <= 65535) or role not in config.VALID_CONN_ROLES:
            raise ProtocolError(f"Invalid fields in JOIN header: {header_line!r}")
        return (config.TCP_CMD_JOIN, name, tcp_port, role)
    if cmd == config.TCP_CMD_CHAT:
        if len(parts) != 3:
            raise ProtocolError(f"Malformed CHAT header: {header_line!r}")
        try:
            length = int(parts[2])
        except ValueError as exc:
            raise ProtocolError(f"Invalid CHAT length: {parts[2]!r}") from exc
        if length < 0 or length > config.MAX_MESSAGE_SIZE:
            raise ProtocolError(f"CHAT length out of bounds: {length}")
        payload = recv_exact(sock, length)
        return (config.TCP_CMD_CHAT, payload.decode(config.ENCODING, errors = "replace"))
    if cmd == config.TCP_CMD_SEND:
        if len(parts) != 4:
            raise ProtocolError(f"Malformed SEND header: {header_line!r}")
        try:
            file_size = int(parts[3])
        except ValueError as exc:
            raise ProtocolError(f"Invalid SEND file size: {parts[3]!r}") from exc
        if file_size < 0:
            raise ProtocolError(f"Negative SEND file size: {file_size}")
        return (config.TCP_CMD_SEND, sanitize_filename(parts[2]), file_size)
    if cmd == config.TCP_CMD_EXIT:
        return (config.TCP_CMD_EXIT,)
    raise ProtocolError(f"Unknown LCP1 command: {cmd!r}")