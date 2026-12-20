"""TCP file transfer"""

import os
import socket
import threading
import config
from typing import Callable
from chat_core.state import AppState, PeerInfo
from network import protocol

def resolve_download_path(downloads_directory: str, filename: str) -> str:
    """Ensure the downloads directory exists and return a non-colliding file path"""
    os.makedirs(downloads_directory, exist_ok = True)
    safe_name = protocol.sanitize_filename(filename)
    candidate = os.path.join(downloads_directory, safe_name)
    if not os.path.exists(candidate):
        return candidate
    stem, ext = os.path.splitext(safe_name)
    counter = 1
    while True:
        candidate = os.path.join(downloads_directory, f"{stem} ({counter}){ext}")
        if not os.path.exists(candidate):
            return candidate
        counter += 1
def receive_file(sock: socket.socket, sender_name: str, filename: str, file_size: int, downloads_directory: str, notify: Callable[[str], None], stop_event: threading.Event) -> bool:
    """Read exactly file_size bytes from sock and write them into downloads_directory"""
    destination_path = resolve_download_path(downloads_directory, filename)
    size_str = protocol.format_file_size(file_size)
    notify(f"[LOG] Receiving {filename} ({size_str}) from {sender_name}...")
    received_bytes = 0
    next_milestone = config.FILE_PROGRESS_STEP
    completed = False
    try:
        sock.settimeout(config.FILE_TRANSFER_TIMEOUT)
        with open(destination_path, "wb") as fp:
            while received_bytes < file_size:
                if stop_event.is_set():
                    raise ConnectionError("Application shutting down during transfer")
                chunk_length = min(config.FILE_CHUNK_SIZE, file_size - received_bytes)
                chunk = sock.recv(chunk_length)
                if not chunk:
                    raise ConnectionError("Sender disconnected before transfer finished")
                fp.write(chunk)
                received_bytes += len(chunk)
                if file_size > 0:
                    percent = int((received_bytes*100)/file_size)
                    if percent >= next_milestone and percent < 100:
                        notify(f"[LOG] Receiving {percent}%...")
                        while next_milestone <= percent:
                            next_milestone += config.FILE_PROGRESS_STEP
        completed = True
        notify(f"[LOG] Received {filename} ({size_str}) from {sender_name}: {destination_path}")
        return True
    except (OSError, ConnectionError) as exc:
        notify(f"[LOG] Faild to receive {filename} from {sender_name}: {exc} .Partial file deleted")
        return False
    finally:
        if not completed and os.path.exists(destination_path):
            try:
                os.remove(destination_path)
            except OSError:
                pass
def send_file_worker(state: AppState, peer: PeerInfo, filepath: str, notify: Callable[[str], None]) -> None:
    """Opens a dedicated TCP connection to send a file without blocking chat"""
    filename = os.path.basename(filepath)
    try:
        file_size = os.path.getsize(filepath)
    except OSError as exc:
        notify(f"[LOG] Cannot read {filepath}: {exc}")
        return
    size_str = protocol.format_file_size(file_size)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(config.TCP_CONNECT_TIMEOUT)
        sock.connect((peer.ip, peer.tcp_port))
        sock.settimeout(config.FILE_TRANSFER_TIMEOUT)
        sock.sendall(protocol.encode_join(state.name, state.tcp_port, role = "file"))
        sock.sendall(protocol.encode_file_header(filename, file_size))
        sent = 0
        next_milestone = config.FILE_PROGRESS_STEP
        multi_chunk = file_size > config.FILE_CHUNK_SIZE
        if multi_chunk:
            notify(f"[LOG] Sending {filename} ({size_str}) to {peer.name} ...")
        with open(filepath, "rb") as fp:
            while True:
                if state.stop_event.is_set():
                    raise ConnectionError("Transfer cancelled on exit")
                chunk = fp.read(config.FILE_CHUNK_SIZE)
                if not chunk:
                    break
                sock.sendall(chunk)
                sent += len(chunk)
                if multi_chunk and file_size > 0:
                    percent = int((sent*100)/file_size)
                    if percent >= next_milestone and percent < 100:
                        notify(f"[LOG] Sending {percent}%")
                        while next_milestone <= percent:
                            next_milestone += config.FILE_PROGRESS_STEP
        notify(f"[LOG] Sent {filename} ({size_str}) to {peer.name}")
    except (OSError, ConnectionError) as exc:
        notify(f"[LOG] Failed to send {filename} to {peer.name}: {exc}")
    finally:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass
def send_file_async(state: AppState, peer: PeerInfo, raw_filepath: str, notify: Callable[[str], None]) -> bool:
    """Validate raw_filepath and start a background thread to send the file"""
    cleaned = raw_filepath.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1]
    filepath = os.path.expanduser(cleaned)
    if not os.path.isfile(filepath):
        notify(f"[LOG] Cannot find {filepath}")
        return False
    thread = threading.Thread(target = send_file_worker, args = (state, peer, filepath, notify), name = f"FileSender-{os.path.basename(filepath)}", daemon = True)
    thread.start()
    return True