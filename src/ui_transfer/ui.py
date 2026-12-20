"""Console UI (typing-safe output) and CLI command dispatcher"""

import os
import sys
import threading
import config
from typing import Callable, Optional
from chat_core.chat import ChatManager
from chat_core.state import AppState
from network.discovery import PeerDiscovery

try:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.patch_stdout import patch_stdout
    HAS_PROMPT_TOOLKIT = True
except ImportError:
    HAS_PROMPT_TOOLKIT = False

if os.name == "nt":
    import msvcrt
    def _get_key() -> Optional[str]:
        """Read a single keypress on Windows, ignoring extended special keys"""
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            msvcrt.getwch()
            return None
        return ch
    def _setup_terminal():
        """Enable ANSI escape sequence processing on the Windows console"""
        os.system("")
        return None
    def _restore_terminal(_) -> None:
        """Restore terminal settings on Windows (no-op)"""
        pass
else:
    import termios
    import tty
    def _get_key() -> Optional[str]:
        """Read a single keypress on POSIX terminals, ignoring ANSI escape sequences"""
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            sys.stdin.read(2)
            return None
        return ch
    def _setup_terminal():
        """Switch stdin to cbreak mode and return the previous terminal settings"""
        old = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())
        return old
    def _restore_terminal(old) -> None:
        """Restore previously saved POSIX terminal settings"""
        if old is not None:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)

class ConsoleUI:
    """Thread-safe console UI that prevents incoming messages from corrupting the input line"""
    def __init__(self, mode: str = config.UI_MODE_AUTO) -> None:
        """Initialize the console UI state and select the active input backend"""
        self._screen_lock = threading.Lock()
        self._buffer = ""
        self._prompt_active = False
        self._mode = self._resolve_mode(mode)
    @property
    def mode(self) -> str:
        """Return the active console UI backend mode"""
        return self._mode
    @staticmethod
    def _resolve_mode(requested: str) -> str:
        """Resolve the effective UI backend based on TTY availability and user preference"""
        if not sys.stdin.isatty():
            return "plain"
        if requested == config.UI_MODE_MANUAL:
            return config.UI_MODE_MANUAL
        if requested == config.UI_MODE_PROMPT_TOOLKIT:
            return config.UI_MODE_PROMPT_TOOLKIT if HAS_PROMPT_TOOLKIT else config.UI_MODE_MANUAL
        return config.UI_MODE_PROMPT_TOOLKIT if HAS_PROMPT_TOOLKIT else config.UI_MODE_MANUAL
    def display(self, line: str) -> None:
        """Print a line above the user's current input line (thread-safe)"""
        with self._screen_lock:
            if self._mode == config.UI_MODE_MANUAL and self._prompt_active:
                sys.stdout.write(config.CLEAR_LINE)
                sys.stdout.write(line + "\n")
                sys.stdout.write(config.PROMPT + self._buffer)
                sys.stdout.flush()
            else:
                print(line, flush = True)
    def run_loop(self, on_line: Callable[[str], bool]) -> None:
        """Run the keyboard input loop until on_line returns False"""
        if self._mode == config.UI_MODE_PROMPT_TOOLKIT:
            self._run_prompt_toolkit_loop(on_line)
        elif self._mode == config.UI_MODE_MANUAL:
            self._run_manual_loop(on_line)
        else:
            self._run_plain_loop(on_line)
    def _run_prompt_toolkit_loop(self, on_line: Callable[[str], bool]) -> None:
        """Run the input loop using prompt_toolkit with patched stdout"""
        session = PromptSession()
        with patch_stdout():
            while True:
                try:
                    text = session.prompt(config.PROMPT)
                except (KeyboardInterrupt, EOFError):
                    break
                if not on_line(text):
                    break
    def _run_manual_loop(self, on_line: Callable[[str], bool]) -> None:
        """Run a raw single-key input loop with manual ANSI prompt redrawing"""
        old_settings = _setup_terminal()
        with self._screen_lock:
            self._prompt_active = True
            sys.stdout.write(config.PROMPT)
            sys.stdout.flush()
        try:
            while True:
                ch = _get_key()
                if ch is None:
                    continue
                submitted: Optional[str] = None
                should_break = False
                with self._screen_lock:
                    if ch in ("\r", "\n"):
                        submitted = self._buffer
                        self._buffer = ""
                        sys.stdout.write(config.CLEAR_LINE)
                        if submitted.strip().startswith(config.CMD_PREFIX):
                            sys.stdout.write(f"{config.PROMPT}{submitted}\n")
                        self._prompt_active = False
                        sys.stdout.flush()
                    elif ch in ("\b", "\x7f"):
                        if self._buffer:
                            self._buffer = self._buffer[:-1]
                            sys.stdout.write("\b \b")
                            sys.stdout.flush()
                    elif ch == "\x03":
                        sys.stdout.write("\n")
                        sys.stdout.flush()
                        self._prompt_active = False
                        should_break = True
                    elif ch.isprintable():
                        self._buffer += ch
                        sys.stdout.write(ch)
                        sys.stdout.flush()
                if should_break:
                    break
                if submitted is not None:
                    if not on_line(submitted):
                        break
                    with self._screen_lock:
                        self._prompt_active = True
                        sys.stdout.write(config.CLEAR_LINE + config.PROMPT + self._buffer)
                        sys.stdout.flush()
        finally:
            with self._screen_lock:
                self._prompt_active = False
            _restore_terminal(old_settings)
    def _run_plain_loop(self, on_line: Callable[[str], bool]) -> None:
        """Run a simple line-buffered stdin loop for non-TTY environments"""
        while True:
            line = sys.stdin.readline()
            if not line:
                break
            if not on_line(line.rstrip("\r\n")):
                break
class CommandHandler:
    """Parse user input lines and dispatch / commands or chat messages"""
    def __init__(self, state: AppState, discovery: PeerDiscovery, chat: ChatManager, ui: ConsoleUI) -> None:
        """Initialize the command handler with shared state, network managers, and UI"""
        self._state = state
        self._discovery = discovery
        self._chat = chat
        self._ui = ui
    def handle_line(self, raw_line: str) -> bool:
        """Process a single user input line and return False to exit the program"""
        stripped = raw_line.strip()
        if not stripped:
            return True
        if not stripped.startswith(config.CMD_PREFIX):
            self._chat.send_message(raw_line)
            return True
        parts = stripped.split(None, 1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        if cmd == config.CMD_LIST:
            self._cmd_list()
        elif cmd == config.CMD_CHAT:
            self._cmd_chat(arg)
        elif cmd == config.CMD_SEND:
            self._cmd_send(arg)
        elif cmd == config.CMD_LEAVE:
            self._chat.leave_chat()
        elif cmd == config.CMD_STATUS:
            self._cmd_status(arg)
        elif cmd == config.CMD_HELP:
            self._cmd_help()
        elif cmd == config.CMD_QUIT:
            return False
        else:
            self._ui.display(f"[LOG] Unknown command '{cmd}'. Type {config.CMD_HELP} to see available commands")
        return True
    def _cmd_list(self) -> None:
        """Display all currently discovered online peers with numbering and tags"""
        peers = self._state.list_peers()
        if not peers:
            self._ui.display("[LOG] Nobody online")
            return
        current = self._state.current_partner
        for idx, peer in enumerate(peers, start = 1):
            unread = self._state.get_unread_count(peer.name)
            tags = []
            if peer.name == current:
                tags.append("active")
            if unread > 0:
                tags.append(f"{unread} unread")
            suffix = f"  [{', '.join(tags)}]" if tags else ""
            addr_str = f"({peer.ip}:{peer.tcp_port})"
            self._ui.display(f" {idx}. {peer.name:<12} {addr_str:<22} {peer.status}{suffix}")
    def _cmd_chat(self, arg: str) -> None:
        """Handle the /chat command to open or switch to a peer conversation"""
        if not arg:
            self._ui.display(f"[LOG] Usage: {config.CMD_CHAT} <name|number>")
            return
        self._chat.open_chat(arg)
    def _cmd_send(self, arg: str) -> None:
        """Handle the /send command to initiate an asynchronous file transfer"""
        if not arg:
            self._ui.display(f"[LOG] Usage: {config.CMD_SEND} <file_directory>")
            return
        self._chat.send_file(arg)
    def _cmd_status(self, arg: str) -> None:
        """Handle the /status command to update local status and broadcast immediately"""
        new_status = arg.lower()
        if new_status not in config.VALID_STATUSES:
            choices = "|".join(config.VALID_STATUSES)
            self._ui.display(f"[LOG] Usage: {config.CMD_STATUS} <{choices}>")
            return
        self._state.set_status(new_status)
        self._discovery.broadcast_now()
        self._ui.display(f"[LOG] Status changed to {new_status}")
    def _cmd_help(self) -> None:
        """Display the list of available CLI commands and their descriptions"""
        self._ui.display("[LOG] Available commands:")
        for command, desc in config.COMMAND_HELP:
            self._ui.display(f"  {command:<24} {desc}")