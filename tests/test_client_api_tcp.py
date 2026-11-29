import asyncio

from meshtastic.protobuf import mesh_pb2
from src.client_api.tcp import frame, read_frame


def test_tcp_framing():
    async def run():
        request = mesh_pb2.ToRadio(want_config_id=123)
        reader = asyncio.StreamReader()
        reader.feed_data(frame(request))
        reader.feed_eof()
        assert (await read_frame(reader)).want_config_id == 123
    asyncio.run(run())
