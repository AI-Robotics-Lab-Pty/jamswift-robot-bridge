import re
from typing import Final

PROTOCOL_NAME: Final = "jamswift.robot-bridge"
PROTOCOL_VERSION: Final = "0.1"
HEADER_BYTES: Final = 4
MAX_FRAME_BYTES: Final = 65536
MIN_TTL_MS: Final = 1
MAX_TTL_MS: Final = 10000
ID_PATTERN: Final = re.compile(r"[A-Za-z0-9._-]{1,64}")
RESPONSE_TYPE: Final = "response"
