"""
Chat SSE (Server-Sent Events) Connection Manager

Manages real-time chat list update notifications via SSE.
Connections are identified by organization_id and user_id.

Event Types:
- chat_list_updated: Sent when chat list cache is invalidated
  - event: "chat_list_updated"
  - type: "public" | "private"
  - timestamp: ISO format timestamp
  - chat_ids: List of chat UUIDs that were updated/created (accumulated during throttle window)
  - event_types: List of event types that triggered these updates (e.g., ["message_add", "chat_update"])

Throttling Strategy:
- Global Enable/Disable: ENABLE_SSE_NOTIFICATIONS flag to turn notifications on/off
  - True: Notifications are sent according to throttle configuration
  - False: All notifications are completely disabled (events are skipped)
- Initial Delay: First event (ever) waits INITIAL_DELAY seconds before sending
  - Allows accumulating multiple rapid events during startup/initialization
  - Reduces notification spam when system first starts or reconnects
- Event-type-specific throttle windows (configurable per event type and visibility)
- Sends immediately if throttle window passed since last event
- Within window: accumulates chat_ids and sends once at end of window
- Prevents event spam while ensuring all updates are captured
"""
import asyncio
import logging
from typing import Dict, Set, Optional
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)


# ==================== Throttle Configuration ====================
# Enable/disable SSE notifications globally
# True: SSE notifications are sent according to throttle configuration
# False: SSE notifications are completely disabled (no events sent)
ENABLE_SSE_NOTIFICATIONS = True

# Initial delay (in seconds) before sending the very first notification
# When the first event arrives (no previous events), wait this long before sending
# This allows accumulating multiple rapid events at startup/initialization
INITIAL_DELAY = 1

# Configure throttle window (in seconds) per event type and visibility
# Lower values = more real-time but more events
# Higher values = less events but more batching delay
THROTTLE_CONFIG = {
    "message_add": {
        "public": 1,   # New message in public chat → notify quickly (2s)
        "private": 1,  # New message in private chat → notify quickly (2s)
    },
    "message_update": {
        "public": 15,   # Message updated (AI streaming) → notify quickly (2s)
        "private": 15,
    },
    "chat_create": {
        "public": 1,   # New chat created → moderate delay (5s)
        "private": 1,
    },
    "chat_update": {
        "public": 30,  # Chat metadata updated (title, folder) → long delay (30s)
        "private": 30,
    },
    "chat_delete": {
        "public": 1,  # Chat deleted → moderate delay (10s)
        "private": 1,
    },
    "chat_running": {
        "public": 1,   # Chat running state changed → moderate delay (5s)
        "private": 1,
    },
    "default": {
        "public": 15,  # Unknown event type → conservative (30s)
        "private": 15,
    }
}
# ================================================================


@dataclass
class SSEConnection:
    """SSE connection metadata"""
    organization_id: str
    user_id: str
    queue: asyncio.Queue
    connected_at: datetime


class ChatSSEManager:
    """
    Manages SSE connections for chat list updates.

    Connection Structure:
    - Public updates: Broadcast to all users in organization
    - Private updates: Send to specific user in organization
    """

    def __init__(self):
        # organization_id -> List[SSEConnection]
        self._org_connections: Dict[str, list] = {}

        # (organization_id, user_id) -> SSEConnection
        self._user_connections: Dict[tuple, SSEConnection] = {}

        # Throttling state: org_id -> {"last_sent": timestamp, "pending": bool, "task": Task, "chat_ids": Set[str]}
        self._org_throttle: Dict[str, Dict] = {}

        # Throttling state: (org_id, user_id) -> {"last_sent": timestamp, "pending": bool, "task": Task, "chat_ids": Set[str]}
        self._user_throttle: Dict[tuple, Dict] = {}

        self._lock = asyncio.Lock()

    @staticmethod
    def _get_throttle_window(event_type: Optional[str], visibility: str) -> float:
        """
        Get throttle window duration for given event type and visibility.

        Args:
            event_type: Event type (e.g., "message_add", "chat_update")
            visibility: "public" or "private"

        Returns:
            Throttle window in seconds
        """
        # Default to "default" if event_type not found
        event_config = THROTTLE_CONFIG.get(event_type, THROTTLE_CONFIG["default"])
        return event_config.get(visibility, THROTTLE_CONFIG["default"][visibility])

    async def add_connection(
        self,
        organization_id: str,
        user_id: str
    ) -> asyncio.Queue:
        """
        Add a new SSE connection.

        Args:
            organization_id: Organization UUID as string
            user_id: User UUID as string

        Returns:
            asyncio.Queue for sending events to this connection
        """
        async with self._lock:
            # Create connection
            queue = asyncio.Queue(maxsize=100)
            connection = SSEConnection(
                organization_id=organization_id,
                user_id=user_id,
                queue=queue,
                connected_at=datetime.utcnow()
            )

            # Add to organization connections
            if organization_id not in self._org_connections:
                self._org_connections[organization_id] = []
            self._org_connections[organization_id].append(connection)

            # Add to user connections
            key = (organization_id, user_id)
            self._user_connections[key] = connection

            logger.info(
                f"[SSE] Added connection for org: {organization_id[:8]}... "
                f"user: {user_id[:8]}... (total org connections: {len(self._org_connections[organization_id])})"
            )

            return queue

    async def remove_connection(
        self,
        organization_id: str,
        user_id: str
    ) -> None:
        """
        Remove an SSE connection.

        Args:
            organization_id: Organization UUID as string
            user_id: User UUID as string
        """
        async with self._lock:
            key = (organization_id, user_id)
            connection = self._user_connections.pop(key, None)

            if connection:
                # Remove from organization connections
                if organization_id in self._org_connections:
                    try:
                        self._org_connections[organization_id].remove(connection)
                    except ValueError:
                        pass  # Connection already removed

                    # Clean up empty organization lists
                    if not self._org_connections[organization_id]:
                        del self._org_connections[organization_id]

                logger.info(
                    f"[SSE] Removed connection for org: {organization_id[:8]}... "
                    f"user: {user_id[:8]}..."
                )

    async def notify_organization(
        self,
        organization_id: str,
        chat_id: str = None,
        event_type: str = None
    ) -> int:
        """
        Notify all users in organization about chat list update.

        Throttling: Sends based on event type throttle window (configurable in THROTTLE_CONFIG).
        - First event (ever) → Wait INITIAL_DELAY, accumulate events, then send
        - Subsequent events after throttle window → Send immediately
        - Events within throttle window → Mark as pending, send at end of window

        Used when public chat cache is invalidated.

        Args:
            organization_id: Organization UUID as string
            chat_id: Chat UUID as string (optional, for tracking which chats were updated)
            event_type: Event type (e.g., "message_add", "chat_update") for throttle config

        Returns:
            Number of connections notified (0 if throttled or disabled)
        """
        # Check if SSE notifications are globally disabled
        if not ENABLE_SSE_NOTIFICATIONS:
            logger.debug(
                f"[SSE] Notifications disabled, skipping org notification for {organization_id[:8]}... "
                f"(event_type: {event_type})"
            )
            return 0

        async with self._lock:
            now = datetime.utcnow().timestamp()

            # Get throttle window for this event type
            throttle_window = self._get_throttle_window(event_type, "public")

            # Initialize throttle state if needed
            if organization_id not in self._org_throttle:
                self._org_throttle[organization_id] = {
                    "last_sent": 0,
                    "pending": False,
                    "task": None,
                    "chat_ids": set(),
                    "event_types": set()
                }

            state = self._org_throttle[organization_id]

            # Add chat_id to pending updates if provided
            if chat_id:
                state["chat_ids"].add(chat_id)

            # Add event_type if provided
            if event_type:
                state["event_types"].add(event_type)

            # Check if this is the very first event (no previous sends)
            is_first_event = (state["last_sent"] == 0)

            if is_first_event:
                # First event ever - apply initial delay
                state["pending"] = True

                # Schedule task if not already scheduled
                if not state["task"]:
                    state["task"] = asyncio.create_task(
                        self._org_throttle_timer(organization_id, INITIAL_DELAY)
                    )
                    logger.info(
                        f"[SSE Throttle] First event for org: {organization_id[:8]}... "
                        f"(will send in {INITIAL_DELAY}s with initial delay, {len(state['chat_ids'])} chats accumulated, event_type: {event_type})"
                    )

                return 0  # Not sent yet

            # Check if throttle window has passed
            if now - state["last_sent"] >= throttle_window:
                # Send immediately with accumulated chat_ids and event_types
                chat_ids_to_send = list(state["chat_ids"])
                event_types_to_send = list(state["event_types"])
                notified = await self._send_org_notification(organization_id, chat_ids_to_send, event_types_to_send)
                state["last_sent"] = now
                state["pending"] = False
                state["chat_ids"].clear()  # Clear accumulated chat_ids
                state["event_types"].clear()  # Clear accumulated event_types

                # Cancel any pending task
                if state["task"]:
                    state["task"].cancel()
                    state["task"] = None

                logger.info(
                    f"[SSE Throttle] Sent immediately to org: {organization_id[:8]}... "
                    f"({notified} connections, {len(chat_ids_to_send)} chats, event_types: {event_types_to_send}, window: {throttle_window}s)"
                )
                return notified
            else:
                # Within throttle window - mark as pending
                state["pending"] = True

                # Schedule task if not already scheduled
                if not state["task"]:
                    delay = throttle_window - (now - state["last_sent"])
                    state["task"] = asyncio.create_task(
                        self._org_throttle_timer(organization_id, delay)
                    )
                    logger.debug(
                        f"[SSE Throttle] Pending for org: {organization_id[:8]}... "
                        f"(will send in {delay:.1f}s if still pending, {len(state['chat_ids'])} chats accumulated, event_type: {event_type})"
                    )

                return 0  # Not sent yet

    async def _org_throttle_timer(self, organization_id: str, delay: float):
        """Wait for throttle window, then send if still pending"""
        try:
            await asyncio.sleep(delay)

            async with self._lock:
                state = self._org_throttle.get(organization_id)
                if state and state["pending"]:
                    # Still pending, send now with accumulated chat_ids and event_types
                    chat_ids_to_send = list(state["chat_ids"])
                    event_types_to_send = list(state["event_types"])
                    notified = await self._send_org_notification(organization_id, chat_ids_to_send, event_types_to_send)
                    state["last_sent"] = datetime.utcnow().timestamp()
                    state["pending"] = False
                    state["task"] = None
                    state["chat_ids"].clear()  # Clear accumulated chat_ids
                    state["event_types"].clear()  # Clear accumulated event_types

                    logger.info(
                        f"[SSE Throttle] Sent after delay to org: {organization_id[:8]}... "
                        f"({notified} connections, {len(chat_ids_to_send)} chats, event_types: {event_types_to_send})"
                    )
                else:
                    logger.debug(
                        f"[SSE Throttle] Timer expired but nothing pending for org: {organization_id[:8]}..."
                    )

        except asyncio.CancelledError:
            logger.debug(f"[SSE Throttle] Timer cancelled for org: {organization_id[:8]}...")

    async def _send_org_notification(self, organization_id: str, chat_ids: list = None, event_types: list = None) -> int:
        """Actually send notification to all org connections (must be called with lock held)"""
        connections = self._org_connections.get(organization_id, [])

        if not connections:
            logger.debug(
                f"[SSE] No connections to notify for org: {organization_id[:8]}..."
            )
            return 0

        event_data = {
            "event": "chat_list_updated",
            "type": "public",
            "timestamp": datetime.utcnow().isoformat(),
            "chat_ids": chat_ids or [],
            "event_types": event_types or []
        }

        notified = 0
        for connection in list(connections):  # Copy to avoid modification during iteration
            try:
                await connection.queue.put(event_data)
                notified += 1
            except asyncio.QueueFull:
                logger.warning(
                    f"[SSE] Queue full for user {connection.user_id[:8]}... "
                    f"in org {organization_id[:8]}..."
                )

        return notified

    async def notify_user(
        self,
        organization_id: str,
        user_id: str,
        chat_id: str = None,
        event_type: str = None
    ) -> bool:
        """
        Notify specific user about chat list update.

        Throttling: Sends based on event type throttle window (configurable in THROTTLE_CONFIG).
        - First event (ever) → Wait INITIAL_DELAY, accumulate events, then send
        - Subsequent events after throttle window → Send immediately
        - Events within throttle window → Mark as pending, send at end of window

        Used when private chat cache is invalidated.

        Args:
            organization_id: Organization UUID as string
            user_id: User UUID as string
            chat_id: Chat UUID as string (optional, for tracking which chats were updated)
            event_type: Event type (e.g., "message_add", "chat_update") for throttle config

        Returns:
            True if user was notified, False if throttled, disabled, or not connected
        """
        # Check if SSE notifications are globally disabled
        if not ENABLE_SSE_NOTIFICATIONS:
            logger.debug(
                f"[SSE] Notifications disabled, skipping user notification for {user_id[:8]}... "
                f"in org {organization_id[:8]}... (event_type: {event_type})"
            )
            return False

        async with self._lock:
            key = (organization_id, user_id)
            now = datetime.utcnow().timestamp()

            # Get throttle window for this event type
            throttle_window = self._get_throttle_window(event_type, "private")

            # Initialize throttle state if needed
            if key not in self._user_throttle:
                self._user_throttle[key] = {
                    "last_sent": 0,
                    "pending": False,
                    "task": None,
                    "chat_ids": set(),
                    "event_types": set()
                }

            state = self._user_throttle[key]

            # Add chat_id to pending updates if provided
            if chat_id:
                state["chat_ids"].add(chat_id)

            # Add event_type if provided
            if event_type:
                state["event_types"].add(event_type)

            # Check if this is the very first event (no previous sends)
            is_first_event = (state["last_sent"] == 0)

            if is_first_event:
                # First event ever - apply initial delay
                state["pending"] = True

                # Schedule task if not already scheduled
                if not state["task"]:
                    state["task"] = asyncio.create_task(
                        self._user_throttle_timer(organization_id, user_id, INITIAL_DELAY)
                    )
                    logger.info(
                        f"[SSE Throttle] First event for user {user_id[:8]}... "
                        f"in org {organization_id[:8]}... (will send in {INITIAL_DELAY}s with initial delay, {len(state['chat_ids'])} chats accumulated, event_type: {event_type})"
                    )

                return False  # Not sent yet

            # Check if throttle window has passed
            if now - state["last_sent"] >= throttle_window:
                # Send immediately with accumulated chat_ids and event_types
                chat_ids_to_send = list(state["chat_ids"])
                event_types_to_send = list(state["event_types"])
                sent = await self._send_user_notification(organization_id, user_id, chat_ids_to_send, event_types_to_send)
                if sent:
                    state["last_sent"] = now
                    state["pending"] = False
                    state["chat_ids"].clear()  # Clear accumulated chat_ids
                    state["event_types"].clear()  # Clear accumulated event_types

                    # Cancel any pending task
                    if state["task"]:
                        state["task"].cancel()
                        state["task"] = None

                    logger.info(
                        f"[SSE Throttle] Sent immediately to user {user_id[:8]}... "
                        f"in org {organization_id[:8]}... ({len(chat_ids_to_send)} chats, event_types: {event_types_to_send}, window: {throttle_window}s)"
                    )
                return sent
            else:
                # Within throttle window - mark as pending
                state["pending"] = True

                # Schedule task if not already scheduled
                if not state["task"]:
                    delay = throttle_window - (now - state["last_sent"])
                    state["task"] = asyncio.create_task(
                        self._user_throttle_timer(organization_id, user_id, delay)
                    )
                    logger.debug(
                        f"[SSE Throttle] Pending for user {user_id[:8]}... "
                        f"in org {organization_id[:8]}... (will send in {delay:.1f}s if still pending, {len(state['chat_ids'])} chats accumulated, event_type: {event_type})"
                    )

                return False  # Not sent yet

    async def _user_throttle_timer(self, organization_id: str, user_id: str, delay: float):
        """Wait for throttle window, then send if still pending"""
        try:
            await asyncio.sleep(delay)

            async with self._lock:
                key = (organization_id, user_id)
                state = self._user_throttle.get(key)
                if state and state["pending"]:
                    # Still pending, send now with accumulated chat_ids and event_types
                    chat_ids_to_send = list(state["chat_ids"])
                    event_types_to_send = list(state["event_types"])
                    sent = await self._send_user_notification(organization_id, user_id, chat_ids_to_send, event_types_to_send)
                    if sent:
                        state["last_sent"] = datetime.utcnow().timestamp()
                        state["pending"] = False
                        state["task"] = None
                        state["chat_ids"].clear()  # Clear accumulated chat_ids
                        state["event_types"].clear()  # Clear accumulated event_types

                        logger.info(
                            f"[SSE Throttle] Sent after delay to user {user_id[:8]}... "
                            f"in org {organization_id[:8]}... ({len(chat_ids_to_send)} chats, event_types: {event_types_to_send})"
                        )
                else:
                    logger.debug(
                        f"[SSE Throttle] Timer expired but nothing pending for user {user_id[:8]}... "
                        f"in org {organization_id[:8]}..."
                    )

        except asyncio.CancelledError:
            logger.debug(
                f"[SSE Throttle] Timer cancelled for user {user_id[:8]}... "
                f"in org {organization_id[:8]}..."
            )

    async def _send_user_notification(self, organization_id: str, user_id: str, chat_ids: list = None, event_types: list = None) -> bool:
        """Actually send notification to user (must be called with lock held)"""
        key = (organization_id, user_id)
        connection = self._user_connections.get(key)

        if not connection:
            logger.debug(
                f"[SSE] No connection to notify for org: {organization_id[:8]}... "
                f"user: {user_id[:8]}..."
            )
            return False

        event_data = {
            "event": "chat_list_updated",
            "type": "private",
            "timestamp": datetime.utcnow().isoformat(),
            "chat_ids": chat_ids or [],
            "event_types": event_types or []
        }

        try:
            await connection.queue.put(event_data)
            return True
        except asyncio.QueueFull:
            logger.warning(
                f"[SSE] Queue full for user {user_id[:8]}... "
                f"in org {organization_id[:8]}..."
            )
            return False

    async def get_stats(self) -> Dict:
        """
        Get connection statistics.

        Returns:
            Dictionary with connection stats
        """
        async with self._lock:
            return {
                "total_organizations": len(self._org_connections),
                "total_connections": len(self._user_connections),
                "organizations": {
                    org_id: len(connections)
                    for org_id, connections in self._org_connections.items()
                }
            }


# Global singleton
chat_sse_manager = ChatSSEManager()
