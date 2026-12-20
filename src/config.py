UDP_BROADCAST_ADDRESS = "255.255.255.255"
UDP_LOCAL_BROADCAST_ADDRESS = "127.255.255.255"
VALID_CONN_ROLES = ("chat", "file")
VALID_STATUSES = ("online", "away")
ENCODING = "utf-8"
PROTOCOL_VERSION = "LCP1"
PROTOCOL_DELIMITER = "::"
HEADER_TERMINATOR = "\n"
HEADER_TERMINATOR_BYTES = b"\n"
UDP_CMD_ALIVE = "ALIVE"
UDP_CMD_QUIT = "QUIT"
TCP_CMD_JOIN = "JOIN"
TCP_CMD_CHAT = "CHAT"
TCP_CMD_SEND = "SEND"
TCP_CMD_EXIT = "EXIT"
PROMPT = "> "
CLEAR_LINE = "\r\033[K"
CMD_PREFIX = "/"
UI_MODE_AUTO = "auto"
UI_MODE_PROMPT_TOOLKIT = "prompt_toolkit"
UI_MODE_MANUAL = "manual"
VALID_UI_MODES = (UI_MODE_AUTO, UI_MODE_PROMPT_TOOLKIT, UI_MODE_MANUAL)
CMD_LIST = "/list"
CMD_CHAT = "/chat"
CMD_SEND = "/send"
CMD_LEAVE = "/leave"
CMD_STATUS = "/status"
CMD_HELP = "/help"
CMD_QUIT = "/quit"
COMMAND_HELP = (
    (CMD_LIST, "Show online users with number, name, IP and status"),
    (f"{CMD_CHAT} <name|number>", "Open a chat with the selected user"),
    ("<any text>", "Send a message to the current partner"),
    (f"{CMD_SEND} <file>", "Send a file to the current partner"),
    (CMD_LEAVE, "Close the current chat"),
    (f"{CMD_STATUS} <online|away>", "Change your status"),
    (CMD_QUIT, "Exit the program"),
)

DEFAULT_TCP_PORT = 5000
DEFAULT_UDP_PORT = 9999
TCP_LISTEN_BACKLOG = 16 # Maximum connection in listen queue

# (seconds)
UDP_BROADCAST_INTERVAL = 3.0
PEER_TIMEOUT = 10.0
UDP_RECEIVE_TIMEOUT = 1.0
TCP_ACCEPT_TIMEOUT = 1.0
TCP_CONNECT_TIMEOUT = 5.0
FILE_TRANSFER_TIMEOUT = 30.0

# (bytes)
UDP_BUFFER_SIZE = 4096
FILE_CHUNK_SIZE = 65536
MAX_HEADER_LEN = 1024
MAX_MESSAGE_SIZE = 10*1024*1024

# (percent)
FILE_PROGRESS_STEP = 25