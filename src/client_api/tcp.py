"""Meshtastic stream framing and read-only TCP listener."""
import asyncio
import ipaddress
import logging
import os

from meshtastic.protobuf import mesh_pb2
from src.client_api.session import ClientSession

logger = logging.getLogger(__name__)
MAGIC = b"\x94\xc3"
MAX_FRAME = 512


def frame(message):
    data = message.SerializeToString()
    if len(data) > MAX_FRAME:
        raise ValueError("Meshtastic frame too large")
    return MAGIC + len(data).to_bytes(2, "big") + data


async def read_frame(reader):
    while True:
        if await reader.readexactly(1) != MAGIC[:1]:
            continue
        if await reader.readexactly(1) == MAGIC[1:]:
            break
    length = int.from_bytes(await reader.readexactly(2), "big")
    if length > MAX_FRAME:
        raise ValueError("Meshtastic frame too large")
    return mesh_pb2.ToRadio.FromString(await reader.readexactly(length))


class TCPServer:
    def __init__(self, session):
        self.session = session
        self.server = None
        self.clients = set()
        self.ready = set()
        self.tasks = set()

    def on_packet(self, packet):
        if not self.ready:
            return
        try:
            response = self.session.packet_response(packet)
            if response is None:
                return
            data = frame(response)
            for writer in tuple(self.ready):
                if writer.transport.get_write_buffer_size() > 65536:
                    writer.close()
                    self.ready.discard(writer)
                elif not writer.is_closing():
                    writer.write(data)
        except Exception:
            logger.debug("Unable to forward mesh packet", exc_info=True)

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        peer = writer.get_extra_info("peername")
        try:
            address = ipaddress.ip_address(peer[0])
            if not (address.is_loopback or any(address in net for net in (
                ipaddress.ip_network("10.0.0.0/8"),
                ipaddress.ip_network("172.16.0.0/12"),
                ipaddress.ip_network("192.168.0.0/16"),
            ))):
                return
            if len(self.clients) >= 4:
                return
            self.clients.add(writer)
            while True:
                request = await asyncio.wait_for(read_frame(reader), 300)
                if request.WhichOneof("payload_variant") == "disconnect":
                    break
                if request.WhichOneof("payload_variant") == "want_config_id":
                    self.ready.discard(writer)
                if request.WhichOneof("payload_variant") == "packet":
                    if writer in self.ready:
                        response = await self.session.send_packet(request.packet)
                        writer.write(frame(response))
                        await asyncio.wait_for(writer.drain(), 10)
                    continue
                async for response in self.session.responses(request):
                    writer.write(frame(response))
                    await asyncio.wait_for(writer.drain(), 10)
                if request.WhichOneof("payload_variant") == "want_config_id":
                    self.ready.add(writer)
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.TimeoutError):
            pass
        except Exception:
            logger.exception("Meshtastic TCP session failed")
        finally:
            self.ready.discard(writer)
            self.clients.discard(writer)
            self.tasks.discard(task)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    async def stop(self):
        self.ready.clear()
        self.server.close()
        await self.server.wait_closed()
        for writer in list(self.clients):
            writer.close()
        for task in tuple(self.tasks):
            task.cancel()
        await asyncio.gather(*tuple(self.tasks), return_exceptions=True)


async def start_client_api(config, identity, pipeline, tx_service, channel_resolver=None,
                           message_repo=None):
    if tx_service is None or os.getenv("MESHPOINT_CLIENT_TCP", "0") != "1":
        return None
    tx_enabled = os.getenv("MESHPOINT_CLIENT_TCP_TX", "0") == "1"
    service = TCPServer(ClientSession(config, identity, pipeline, tx_service,
                                      channel_resolver, tx_enabled=tx_enabled,
                                      message_repo=message_repo))
    service.server = await asyncio.start_server(
        service.handle, os.getenv("MESHPOINT_CLIENT_TCP_HOST", "0.0.0.0"), 4403)
    pipeline.on_packet(service.on_packet)
    logger.info("Meshtastic TCP API listening on port 4403 (text TX=%s)", tx_enabled)
    return service
