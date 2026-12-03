from common.stream_queue import StreamQueue


class FakeRedis:
    def __init__(self):
        self.streams = {}
        self.groups = set()
        self.hashes = {}
        self.acked = []
        self._seq = 0

    def xadd(self, stream, fields):
        self._seq += 1
        msg_id = f"{self._seq}-0"
        self.streams.setdefault(stream, []).append((msg_id, fields))
        return msg_id

    def xgroup_create(self, stream, group, id="0", mkstream=True):
        if (stream, group) in self.groups:
            raise Exception("BUSYGROUP Consumer Group name already exists")
        self.groups.add((stream, group))
        if mkstream:
            self.streams.setdefault(stream, [])

    def xreadgroup(self, groupname, consumername, streams, count=10, block=1000):
        stream_name = list(streams.keys())[0]
        items = self.streams.get(stream_name, [])[:count]
        if not items:
            return []
        return [(stream_name, items)]

    def xack(self, stream, group, msg_id):
        self.acked.append((stream, group, msg_id))

    def hincrby(self, key, field, amount=1):
        bucket = self.hashes.setdefault(key, {})
        bucket[field] = bucket.get(field, 0) + amount
        return bucket[field]

    def hdel(self, key, field):
        if key in self.hashes:
            self.hashes[key].pop(field, None)


def test_publish_and_read_batch():
    fake = FakeRedis()
    q = StreamQueue(fake, stream_name="events", dlq_name="events:dlq", max_retries=2)
    q.ensure_group("trading_group")

    msg_id = q.publish({"type": "coinbase_tick", "symbol": "BTC-USD", "price": 90000})
    assert msg_id == "1-0"

    batch = q.read_batch("trading_group", "c1")
    assert len(batch) == 1
    assert batch[0][1]["symbol"] == "BTC-USD"

    q.ack("trading_group", msg_id)
    assert ("events", "trading_group", "1-0") in fake.acked


def test_dlq_after_max_retries():
    fake = FakeRedis()
    q = StreamQueue(fake, stream_name="events", dlq_name="events:dlq", max_retries=2)
    event = {"type": "bad_event"}

    moved_first = q.handle_failure("timescale_group", "1-0", event, "bad data")
    assert moved_first is False
    assert len(fake.streams.get("events:dlq", [])) == 0

    moved_second = q.handle_failure("timescale_group", "1-0", event, "bad data")
    assert moved_second is True
    assert len(fake.streams["events:dlq"]) == 1
    assert ("events", "timescale_group", "1-0") in fake.acked
