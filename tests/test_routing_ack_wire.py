"""Wire-format regression: Routing ACK must select the NONE oneof variant."""
import struct
import unittest
from unittest.mock import Mock

from src.transmit.meshtastic_builder import MeshtasticPacketBuilder


class RoutingAckWireTest(unittest.TestCase):
    def test_ack_explicit_none_for_channel_and_pki(self):
        for pki in (False, True):
            with self.subTest(pki=pki):
                crypto = Mock()
                crypto.has_pki.return_value = pki
                crypto.encrypt_meshtastic.return_value = b"ciphertext"
                crypto.encrypt_meshtastic_pki.return_value = b"ciphertext"
                builder = MeshtasticPacketBuilder(crypto)
                source, dest, packet_id, request = 0x12345678, 0x87654321, 99, 0x715ffa6a
                public_key = bytes(range(32)) if pki else None
                key = b"k" * 16
                hash_byte = 0 if pki else 0x9D
                raw = builder.build_routing_ack(
                    source, dest, packet_id, request, channel_key=key,
                    channel_hash=hash_byte, recipient_public_key=public_key,
                )
                # Data.portnum=ROUTING_APP, Data.payload=Routing(error_reason=NONE),
                # Data.request_id (fixed32), Data.bitfield=0.
                expected = b"\x08\x05\x12\x02\x18\x00\x35" + struct.pack("<I", request) + b"\x48\x00"
                if pki:
                    crypto.encrypt_meshtastic_pki.assert_called_once_with(
                        expected, packet_id, source, public_key,
                    )
                    crypto.encrypt_meshtastic.assert_not_called()
                else:
                    crypto.encrypt_meshtastic.assert_called_once_with(
                        expected, packet_id, source, key=key,
                    )
                    crypto.encrypt_meshtastic_pki.assert_not_called()
                self.assertEqual(struct.unpack("<III", raw[:12]), (dest, source, packet_id))
                self.assertEqual(raw[13], hash_byte)
                self.assertFalse(raw[12] & 0x08)  # no ACK-of-ACK
                self.assertEqual(raw[16:], b"ciphertext")
