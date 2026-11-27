"""-"""
import socket
import logging

logger = logging.getLogger(__name__)


def network_available():
    """Check if a network connection is available"""
    try:
        # connect to the host -- tells us if the host is actually reachable
        socket.create_connection(("8.8.8.8", 53))
        return True
    except OSError:
        pass
    logger.info("No network available.")
    return False
