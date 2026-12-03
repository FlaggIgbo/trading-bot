import json
from typing import Any, Dict, List, Tuple

from common.metrics import QUEUE_DLQ_SENT, QUEUE_PUBLISHED


class StreamQueue:
    """Simple Redis Streams wrapper with consumer groups and a Dead Letter Queue (DLQ)."""

    def __init__(
        self,
        redis_client: Any,
        stream_name: str = "market_events",
        dlq_name: str = "market_events:dlq",
        max_retries: int = 3,
    ):
        self.redis = redis_client
        self.stream_name = stream_name
        self.dlq_name = dlq_name
        self.max_retries = max_retries

    def publish(self, event: Dict[str, Any]) -> str:
        """Push an event dict onto the main Redis Stream."""
        payload = {"data": json.dumps(event)}
        msg_id = self.redis.xadd(self.stream_name, payload)
        event_type = str(event.get("type", "unknown"))
        QUEUE_PUBLISHED.labels(event_type=event_type).inc()
        return msg_id

    def ensure_group(self, group_name: str) -> None:
        """Create consumer group if it does not exist yet."""
        try:
            self.redis.xgroup_create(self.stream_name, group_name, id="0", mkstream=True)
        except Exception as exc:
            # Ignore BUSYGROUP error when group already exists
            if "BUSYGROUP" not in str(exc):
                raise

    def read_batch(
        self,
        group_name: str,
        consumer_name: str,
        count: int = 20,
        block_ms: int = 1000,
    ) -> List[Tuple[str, Dict[str, Any]]]:
        """Read new messages for a consumer group."""
        response = self.redis.xreadgroup(
            groupname=group_name,
            consumername=consumer_name,
            streams={self.stream_name: ">"},
            count=count,
            block=block_ms,
        )
        if not response:
            return []

        results: List[Tuple[str, Dict[str, Any]]] = []
        for _stream, messages in response:
            for msg_id, fields in messages:
                raw_data = fields.get("data") or fields.get(b"data")
                if isinstance(raw_data, bytes):
                    raw_data = raw_data.decode("utf-8")
                if isinstance(msg_id, bytes):
                    msg_id = msg_id.decode("utf-8")
                parsed = json.loads(raw_data) if raw_data else {}
                results.append((msg_id, parsed))
        return results

    def ack(self, group_name: str, msg_id: str) -> None:
        """Mark a message as processed."""
        self.redis.xack(self.stream_name, group_name, msg_id)

    def handle_failure(
        self,
        group_name: str,
        msg_id: str,
        event: Dict[str, Any],
        error_msg: str,
    ) -> bool:
        """Track retries and move message to DLQ after max_retries. Returns True if moved to DLQ."""
        retry_key = f"retries:{group_name}"
        attempts = int(self.redis.hincrby(retry_key, msg_id, 1))

        if attempts < self.max_retries:
            return False

        dlq_entry = {
            "original_id": msg_id,
            "group": group_name,
            "error": error_msg,
            "payload": json.dumps(event),
        }
        self.redis.xadd(self.dlq_name, dlq_entry)
        self.redis.hdel(retry_key, msg_id)
        self.ack(group_name, msg_id)
        QUEUE_DLQ_SENT.labels(group=group_name).inc()
        return True
