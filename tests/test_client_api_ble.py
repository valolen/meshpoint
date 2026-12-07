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
        await server.close_window("startup")
        assert await server.adapter_state() == {"Pairable": False, "Discoverable": False}
        await server.open_window()
        assert server.window_open
        assert all((await server.adapter_state()).values())
        assert server.adapter_props.values["DiscoverableTimeout"] == 120
        task = server.window_task
        calls = list(server.adapter_props.calls)
        await server.open_window()
        assert server.window_task is task
        assert server.adapter_props.calls == calls
        await server.close_window()
        assert not server.window_open
        assert await server.adapter_state() == {"Pairable": False, "Discoverable": False}
        assert server.adapter_props.values["PairableTimeout"] == 120
        assert server.window_task is None
        await asyncio.sleep(0)
        assert task.cancelled()
    asyncio.run(run())


def test_ble_tx_nonblocking_and_generation():
    async def run():
        started = asyncio.Event()
        release = asyncio.Event()
        sent = []
        async def send_packet(packet):
            sent.append(packet.id)
            started.set()
            await release.wait()
            return mesh_pb2.FromRadio(config_complete_id=packet.id)
        async def responses(request):
            yield mesh_pb2.FromRadio(config_complete_id=request.want_config_id)
        server = BLEServer(SimpleNamespace(send_packet=send_packet, responses=responses))
        async def submit(number):
            await server.receive(mesh_pb2.ToRadio(packet=mesh_pb2.MeshPacket(id=number)).SerializeToString())
        try:
            server.ready = True
            await asyncio.wait_for(submit(1), 0.5)
            await asyncio.wait_for(started.wait(), 0.5)
            assert not server.queue
            await asyncio.wait_for(submit(2), 0.5)
            assert sent == [1]
            # Disconnect discards queued work and suppresses the old result.
            server.reset()
            await asyncio.wait_for(server.receive(mesh_pb2.ToRadio(want_config_id=42).SerializeToString()), 0.5)
            release.set()
            await asyncio.wait_for(server.tx_queue.join(), 0.5)
            assert sent == [1]
            assert [mesh_pb2.FromRadio.FromString(x).config_complete_id for x in server.queue] == [42]
            await submit(3)
            await asyncio.wait_for(server.tx_queue.join(), 0.5)
            assert sent == [1, 3]
            assert mesh_pb2.FromRadio.FromString(server.queue[-1]).config_complete_id == 3
        finally:
            await server.stop()
        assert server.tx_task is None
    asyncio.run(run())
