"""Authentication for the simpleAPI HTTP server: openWB's own user management, nothing else.

Without user management no credentials are needed. With it, `username` and `password` are the normal openWB
credentials; they are checked against the MQTT broker (see broker_access), which keeps applying its roles.
"""
import logging
from typing import Callable, Dict, Optional

from .broker_access import Principal

log = logging.getLogger("simpleAPI")


class Authenticator:
    def __init__(self, credential_tester: Callable[[str, str], bool]):
        self._credential_tester = credential_tester

    def authenticate(self, params: Dict[str, str]) -> Optional[Principal]:
        """Returns who is calling, or None if the request is not authenticated."""
        username = params.get('username')
        password = params.get('password')
        if username is not None and password is not None:
            # supplied credentials are never silently downgraded to anonymous access
            return Principal(username=username, password=password) if self._credential_tester(
                username, password) else None

        # no credentials: whatever the broker grants an anonymous client
        return Principal() if self._credential_tester('', '') else None
