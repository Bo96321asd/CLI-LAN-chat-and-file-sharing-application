"""Entry point"""

import argparse
import os
import sys
import config
from chat_core.chat import ChatManager
from chat_core.state import AppState
from network import protocol
from network.discovery import PeerDiscovery
from ui_transfer.ui import CommandHandler, ConsoleUI

_SRC_DIR = os.path.dirname(os.path.abspath(__file__))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

def parse_args() -> argparse.Namespace:
    """Parse command-line arguments for the application"""
    parser = argparse.ArgumentParser(description = "CLI LAN chat and file sharing application using TCP and UDP sockets")
    parser.add_argument("--name", default = "", help = "Your display name on the LAN")
    parser.add_argument("--port", type = int, default = config.DEFAULT_TCP_PORT, help = f"TCP port for incoming chat/file connections (default: {config.DEFAULT_TCP_PORT})")
    parser.add_argument("--udp-port", type = int, default = config.DEFAULT_UDP_PORT, help = f"UDP port for peer discovery broadcast (default: {config.DEFAULT_UDP_PORT})")
    parser.add_argument("--bcast", action = "append", default = None, help = f"UDP broadcast/target address. It can be repeated multiple times (default: {config.UDP_BROADCAST_ADDRESS}. Use {config.UDP_LOCAL_BROADCAST_ADDRESS} when offline on one machine)")
    parser.add_argument("--downloads", default = "Downloads", help = f"Directory to save received files (default: Downloads)")
    parser.add_argument("--ui", choices = config.VALID_UI_MODES, default = config.UI_MODE_AUTO, help = f"Console UI backend (default: {config.UI_MODE_AUTO})")
    return parser.parse_args()
def resolve_username(raw_name: str) -> str:
    """Validate the --name argument or prompt the user for a name if omitted"""
    name = protocol.sanitize_field(raw_name)
    while not name:
        try:
            entered = input("Enter your name: ")
        except (KeyboardInterrupt, EOFError):
            sys.exit(0)
        name = protocol.sanitize_field(entered)
        if not name:
            print("[LOG] Name cannot be empty")
    return name
def main() -> None:
    """Initialize state, networking, and UI, then run the main CLI loop"""
    args = parse_args()
    name = resolve_username(args.name)
    bcast_addrs = args.bcast if args.bcast else [config.UDP_BROADCAST_ADDRESS]
    state = AppState(name = name, tcp_port = args.port, udp_port = args.udp_port, broadcast_addr = bcast_addrs, downloads_directory = args.downloads)
    ui = ConsoleUI(mode = args.ui)
    try:
        chat = ChatManager(state = state, notify = ui.display)
    except OSError as exc:
        print(
            f"[LOG] Failed to bind TCP port {args.port}: {exc}\n"
            "[LOG] Tip: When running multiple instances on one machine, pass a different port with --port <number>"
        )
        sys.exit(1)
    try:
        discovery = PeerDiscovery(state = state, notify = ui.display)
    except OSError as exc:
        chat.stop()
        print(f"[LOG] Failed to bind UDP port {args.udp_port}: {exc}")
        sys.exit(1)
    ui.display(f"[LOG] Listening on TCP port {state.tcp_port}")
    ui.display(f"[LOG] Broadcasting presence on UDP port {state.udp_port}")
    chat.start()
    discovery.start()
    handler = CommandHandler(state = state, discovery = discovery, chat = chat, ui = ui)
    try:
        ui.run_loop(handler.handle_line)
    finally:
        state.stop_event.set()
        discovery.stop()
        chat.stop()
        print("[LOG] Thank for your experience")

if __name__ == "__main__":
    main()