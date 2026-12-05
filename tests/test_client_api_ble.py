import asyncio
from types import SimpleNamespace
from meshtastic.protobuf import mesh_pb2
from src.client_api.ble import BLEServer, UUID, TO, FROM, NUM

def test_ble_config_snapshot():
    async def run():
        async def responses(request):
            yield mesh_pb2.FromRadio(config_complete_id=request.want_config_id)
        server = BLEServer(SimpleNamespace(responses=responses))
        await server.receive(mesh_pb2.ToRadio(want_config_id=42).SerializeToString())
        assert len(server.queue) == 1
        assert mesh_pb2.FromRadio.FromString(server.queue.popleft()).config_complete_id == 42
        assert server.counter == 1
        assert [x.uuid for _, x in server.objects[1:]] == [TO, FROM, NUM]
        await server.receive(mesh_pb2.ToRadio(disconnect=True).SerializeToString())
        assert not server.queue
    asyncio.run(run())
