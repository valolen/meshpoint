"""Bounded RF discovery tracking, adapted from KMX415 #171 (a19dc45, AGPL-3.0)."""
from collections import OrderedDict
import hashlib
import math
import time

from src.models.packet import PacketType, Protocol


def native_discovery(packet):
    return (packet.protocol == Protocol.MESHTASTIC
            and packet.packet_type in (PacketType.NODEINFO, PacketType.POSITION)
            and packet.capture_source == "concentrator"
            and packet.decrypted and not packet.via_mqtt)


def valid_key(key):
    return isinstance(key, bytes) and len(key) in (16, 32) and any(key)


def matched_key(packet, crypto):
    if crypto is None or not packet.channel_hash:
        return None
    index = packet.matched_channel_index
    keys = crypto.get_all_keys()
    if (type(index) is not int or not 0 <= index < len(keys)
            or not valid_key(keys[index])):
        return None
    key = keys[index]
    # Channel reload may have replaced the key at that index since decoding.
    return key if hashlib.sha256(key).digest() == packet.matched_channel_key_digest else None


def valid_payload(packet):
    data = packet.decoded_payload or {}
    if packet.packet_type == PacketType.NODEINFO:
        identity = data.get("id")
        if identity and (not isinstance(identity, str)
                         or identity.lower().lstrip("!") != packet.source_id.lower()):
            return False
        key = data.get("public_key")
        if key:
            try:
                if len(bytes.fromhex(key)) != 32:
                    return False
            except (TypeError, ValueError):
                return False
        return bool(data.get("long_name") or data.get("short_name") or key)
    if not packet.raw_app_payload:
        return False
    # Position's default protobuf values are zero even when no fix was sent.
    try:
        from meshtastic.protobuf import mesh_pb2
        position = mesh_pb2.Position.FromString(packet.raw_app_payload)
        if not (position.HasField("latitude_i") and position.HasField("longitude_i")):
            return False
    except Exception:
        return False
    lat, lon = data.get("latitude"), data.get("longitude")
    return (type(lat) in (int, float) and type(lon) in (int, float)
            and math.isfinite(lat) and math.isfinite(lon)
            and -90 <= lat <= 90 and -180 <= lon <= 180)


class DiscoveryExchanges:
    """Track only our dashboard requests; untracked client exchanges are unchanged."""
    def __init__(self, clock=time.monotonic, timeout=90, capacity=128):
        self.clock, self.timeout, self.capacity = clock, timeout, capacity
        self.requests = OrderedDict()
        self.seen = OrderedDict()
        self.replies = OrderedDict()
        self.reply_ids = OrderedDict()
        self.last_send = float("-inf")

    def prune(self):
        now = self.clock()
        for rid, entry in list(self.requests.items()):
            if entry["status"] == "pending" and now >= entry["deadline"]:
                entry["status"] = "timeout"
            if now - entry["started"] > 600:
                del self.requests[rid]
        for table in (self.seen, self.replies, self.reply_ids):
            while table and (len(table) > self.capacity or now - next(iter(table.values())) > 600):
                table.popitem(last=False)

    def begin(self, rid, destination, kind, channel_hash, key):
        self.prune()
        now = self.clock()
        if now - self.last_send < 10:
            raise ValueError("Discovery cooldown: wait 10 seconds between requests")
        if any(e["destination"] == destination and e["kind"] == kind
               and (e["status"] == "pending" or now - e["started"] < 60)
               for e in self.requests.values()):
            raise ValueError("Discovery cooldown: wait for the current exchange or 60 seconds")
        if rid in self.requests or len(self.requests) >= self.capacity:
            raise ValueError("Discovery request history is full; try again later")
        self.requests[rid] = dict(packet_id=rid, destination=destination, kind=kind,
                                  channel_hash=channel_hash, key_digest=hashlib.sha256(key).digest(),
                                  started=now, deadline=now + self.timeout, status="pending",
                                  newer=False, metadata_accepted=None, error="")
        self.last_send = now

    def fail(self, rid, error):
        entry = self.requests.get(rid)
        if entry and entry["status"] == "pending":
            entry.update(status="transmission_failed", error=error)

    def status(self, rid):
        self.prune()
        entry = self.requests.get(rid)
        if entry is None:
            return None
        return {k: entry[k] for k in ("packet_id", "destination", "kind", "status",
                                      "metadata_accepted", "error")}

    def observe(self, packet, our_id, crypto):
        """Return False only for invalid/stale responses to a tracked local request."""
        if not native_discovery(packet):
            return True
        self.prune()
        data = packet.decoded_payload or {}
        source, kind = packet.source_id.lower(), packet.packet_type.value
        rid = data.get("request_id")
        identity = (source, packet.packet_id, kind)
        entry = (self.requests.get(f"{rid:08x}") if type(rid) is int
                 and 0 < rid <= 0xffffffff and packet.destination_id.lower() == f"{our_id:08x}"
                 else None)
        if entry is not None:
            key = matched_key(packet, crypto)
            if (entry["status"] != "pending" or source != entry["destination"]
                    or kind != entry["kind"] or data.get("want_response")
                    or packet.channel_hash != entry["channel_hash"] or key is None
                    or hashlib.sha256(key).digest() != entry["key_digest"]
                    or identity in self.seen or not valid_payload(packet)):
                return False
            accepted = not entry["newer"]
            entry.update(status="response_received", metadata_accepted=accepted)
            self.seen[identity] = self.clock()
            self.prune()
            return accepted
        # A wrong response ID from the peer during our outstanding request
        # must neither complete it nor replace its metadata. Outside an active
        # dashboard exchange, independent client responses are untouched.
        if (rid and packet.destination_id.lower() == f"{our_id:08x}"
                and any(e["status"] == "pending" and e["destination"] == source
                        and e["kind"] == kind for e in self.requests.values())):
            return False
        # Unrelated announcements remain normal observations. Remember only
        # fresh valid data so delayed replies cannot overwrite it.
        if identity not in self.seen and valid_payload(packet):
            self.seen[identity] = self.clock()
            for e in self.requests.values():
                if e["status"] == "pending" and e["destination"] == source and e["kind"] == kind:
                    e["newer"] = True
        self.prune()
        return True

    def permit_reply(self, packet):
        self.prune()
        now = self.clock()
        source = packet.source_id.lower()
        identity = (source, packet.packet_id)
        if (identity in self.reply_ids or now - self.replies.get(source, float("-inf")) < 60
                or now - self.last_send < 5):
            return False
        self.reply_ids[identity] = now
        self.replies[source] = now
        self.replies.move_to_end(source)
        self.last_send = now
        self.prune()
        return True
