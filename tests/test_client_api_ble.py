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


def test_ble_pairing_window():
    async def run():
        from dbus_next import Variant
        class Adapter:
            def __init__(self):
                self.values = {"Pairable": False, "Discoverable": False}
                self.calls = []
            async def call_set(self, interface, key, value):
                self.calls.append((key, value.value))
                self.values[key] = value.value
            async def call_get_all(self, interface):
                return {k: Variant("b", self.values[k]) for k in ("Pairable", "Discoverable")}
        server = BLEServer(SimpleNamespace())
        server.adapter_props = Adapter()
        await server.enable_discovery()
        assert await server.adapter_state() == {"Pairable": False, "Discoverable": True}
        assert server.adapter_props.values["DiscoverableTimeout"] == 0
        await server.open_window()
        assert server.window_open
        assert all((await server.adapter_state()).values())
        task = server.window_task
        calls = list(server.adapter_props.calls)
        await server.open_window()
        assert server.window_task is task
        assert server.adapter_props.calls == calls
        await server.close_window()
        assert not server.window_open
        assert await server.adapter_state() == {"Pairable": False, "Discoverable": True}
        assert server.adapter_props.values["PairableTimeout"] == 120
        assert server.window_task is None
        await asyncio.sleep(0)
        assert task.cancelled()
    asyncio.run(run())
