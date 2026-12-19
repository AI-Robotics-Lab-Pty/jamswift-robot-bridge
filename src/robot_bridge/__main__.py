import logging
import sys
import threading

from robot_bridge.app import BridgeApplication
from robot_bridge.config import BridgeConfig
from robot_bridge.dotenv import DEFAULT_ENV_FILE
from robot_bridge.errors import BridgeError

logger = logging.getLogger("robot_bridge")


def run(env_file: str, stop_event: threading.Event) -> int:
    try:
        config = BridgeConfig.from_env_file(env_file)
    except BridgeError as error:
        print(f"Startup failed: {error}", file=sys.stderr)
        return 2
    logging.basicConfig(
        level=config.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    app = BridgeApplication(config)
    try:
        app.start()
    except OSError as error:
        print(
            f"Startup failed: could not bind the configured address ({error.errno}).",
            file=sys.stderr,
        )
        app.close()
        return 2
    logger.info("Robot Bridge serving with adapter=%s", config.adapter)
    try:
        while not stop_event.wait(0.5):
            pass
    except KeyboardInterrupt:
        logger.info("Shutting down.")
    finally:
        app.close()
    return 0


def main() -> int:
    return run(DEFAULT_ENV_FILE, threading.Event())


if __name__ == "__main__":
    raise SystemExit(main())
