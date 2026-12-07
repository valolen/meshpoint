"""Opt-in BlueZ GATT transport: initial configuration-only milestone."""
import asyncio
import logging
import os
from collections import deque

from dbus_next import BusType, Variant
from dbus_next.aio import MessageBus
from dbus_next.errors import DBusError
from dbus_next.service import ServiceInterface, method, dbus_property
from dbus_next.constants import PropertyAccess
from meshtastic.protobuf import mesh_pb2
from google.protobuf.message import DecodeError
from src.client_api.session import ClientSession

logger = logging.getLogger(__name__)
ROOT = "/org/axon/meshpoint"
SERVICE = ROOT + "/service0"
UUID = "6ba1b218-15a8-461f-9fa8-5dcae273eafd"
TO = "f75c76d2-129e-4dad-a1dd-7866124401e7"
FROM = "2c55e69e-4993-11ed-b878-0242ac120002"
NUM = "ed9da18c-a800-4f66-a670-aa7547e34453"


class Objects(ServiceInterface):
    def __init__(self, objects):
        super().__init__("org.freedesktop.DBus.ObjectManager")
        self.objects = objects

    @method()
    def GetManagedObjects(self) -> 'a{oa{sa{sv}}}':
        return {path: {obj.name: obj.properties()} for path, obj in self.objects}


class GattService(ServiceInterface):
    def __init__(self):
        super().__init__("org.bluez.GattService1")

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> 's':
        return UUID

    @dbus_property(access=PropertyAccess.READ)
    def Primary(self) -> 'b':
        return True

    def properties(self):
        return {"UUID": Variant("s", self.UUID), "Primary": Variant("b", True)}


class Characteristic(ServiceInterface):
    def __init__(self, owner, uuid, flags):
        super().__init__("org.bluez.GattCharacteristic1")
        self.owner, self.uuid, self.flags = owner, uuid, flags
        self.notifying = False

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> 's':
        return self.uuid

    @dbus_property(access=PropertyAccess.READ)
    def Service(self) -> 'o':
        return SERVICE

    @dbus_property(access=PropertyAccess.READ)
    def Flags(self) -> 'as':
        return self.flags

    @dbus_property(access=PropertyAccess.READ)
    def Notifying(self) -> 'b':
        return self.notifying

    @dbus_property(access=PropertyAccess.READ)
    def Value(self) -> 'ay':
        return self.owner.counter.to_bytes(4, "little") if self.uuid == NUM else b""

    def properties(self):
        return {"UUID": Variant("s", self.uuid), "Service": Variant("o", SERVICE),
                "Flags": Variant("as", self.flags)}

    @method()
    def ReadValue(self, options: 'a{sv}') -> 'ay':
        if self.uuid == TO:
            raise DBusError("org.bluez.Error.NotPermitted", "Write only")
        peer = self.owner.peer_for(options)
        if self.uuid == NUM:
            return self.Value
        offset = options.get("offset", Variant("q", 0)).value
        if offset == 0:
            self.owner.last = self.owner.queue.popleft() if self.owner.queue else b""
        return self.owner.last[offset:]

    @method()
    async def WriteValue(self, value: 'ay', options: 'a{sv}'):
        if self.uuid != TO:
            raise DBusError("org.bluez.Error.NotPermitted", "Read only")
        self.owner.peer_for(options)
        if options.get("offset", Variant("q", 0)).value or len(value) > 512:
            raise DBusError("org.bluez.Error.InvalidValueLength", "Invalid protobuf length")
        await self.owner.receive(bytes(value))

    @method()
    def StartNotify(self):
        if self.uuid != NUM:
            raise DBusError("org.bluez.Error.NotSupported", "No notifications")
        self.notifying = True
        self.emit_properties_changed({"Notifying": True, "Value": self.Value})

    @method()
    def StopNotify(self):
        self.notifying = False
        self.emit_properties_changed({"Notifying": False})


class Advertisement(ServiceInterface):
    def __init__(self, name):
        super().__init__("org.bluez.LEAdvertisement1")
        self.local_name = name

    @dbus_property(access=PropertyAccess.READ)
    def Type(self) -> 's':
        return "peripheral"

    @dbus_property(access=PropertyAccess.READ)
    def ServiceUUIDs(self) -> 'as':
        return [UUID]

    @dbus_property(access=PropertyAccess.READ)
    def LocalName(self) -> 's':
        return self.local_name

    @method()
    def Release(self):
        logger.info("BLE advertisement released")


class PairingAgent(ServiceInterface):
    """Only allow new pairing during an administrator-opened window."""
    def __init__(self, owner):
        super().__init__("org.bluez.Agent1")
        self.owner = owner
        self.pending = None
        self.approval = None

    def check(self, device):
        if not device.startswith(self.owner.adapter_path + "/dev_") or not self.owner.window_open:
            raise DBusError("org.bluez.Error.Rejected", "Pairing window closed")

    def clear(self):
        self.pending = None
        if self.approval and not self.approval.done():
            self.approval.set_result(False)
        self.approval = None

    @method()
    def Release(self):
        self.clear()

    @method()
    def Cancel(self):
        logger.info("BLE pairing agent canceled")
        self.clear()

    @method()
    def DisplayPasskey(self, device: 'o', passkey: 'u', entered: 'q'):
        logger.info("BLE pairing agent DisplayPasskey")
        self.check(device)
        self.pending = {"device": device.rsplit("/", 1)[-1],
                        "pin": f"{passkey:06d}", "confirm": False}

    @method()
    async def RequestConfirmation(self, device: 'o', passkey: 'u'):
        logger.info("BLE pairing agent RequestConfirmation")
        self.check(device)
        self.clear()
        approval = asyncio.get_running_loop().create_future()
        self.approval = approval
        self.pending = {"device": device.rsplit("/", 1)[-1],
                        "pin": f"{passkey:06d}", "confirm": True}
        try:
            if not await asyncio.wait_for(approval, 45):
                raise DBusError("org.bluez.Error.Rejected", "Pairing rejected")
        except asyncio.TimeoutError:
            raise DBusError("org.bluez.Error.Rejected", "Pairing timed out")
        finally:
            self.clear()

    @method()
    def RequestAuthorization(self, device: 'o'):
        raise DBusError("org.bluez.Error.Rejected", "PIN required")

    @method()
    def AuthorizeService(self, device: 'o', uuid: 's'):
        raise DBusError("org.bluez.Error.Rejected", "No additional services authorized")


class BLEServer:
    def __init__(self, session):
        self.session = session
        self.queue = deque()
        self.counter = 0
        self.last = b""
        self.peer = None
        self.ready = False
        self.generation = 0
        self.window_open = False
        self.window_task = None
        self.window_lock = asyncio.Lock()
        self.agent_manager = None
        self.agent_registered = False
        self.adapter_props = None
        self.agent = PairingAgent(self)
        self.lock = asyncio.Lock()
        self.tx_queue = asyncio.Queue(maxsize=32)
        self.tx_task = None
        self.tx_generation = None
        self.stopping = False
        self.bus = None
        self.gatt = self.advertising = None
        self.registered = self.advertised = False
        self.num = Characteristic(self, NUM, ["read", "notify", "encrypt-authenticated-read"])
        self.objects = [(SERVICE, GattService()),
                        (SERVICE + "/char0", Characteristic(self, TO, ["write", "encrypt-authenticated-write"])),
                        (SERVICE + "/char1", Characteristic(self, FROM, ["read", "encrypt-authenticated-read"])),
                        (SERVICE + "/char2", self.num)]

    def peer_for(self, options):
        device = options.get("device")
        if device is None:
            raise DBusError("org.bluez.Error.NotAuthorized", "Missing device")
        path = device.value
        if self.peer is not None and self.peer != path:
            raise DBusError("org.bluez.Error.NotAuthorized", "One BLE client at a time")
        self.peer = path
        return path

    def reset(self):
        self.queue.clear()
        self.last = b""
        self.peer = None
        self.ready = False
        self.generation += 1
        while not self.tx_queue.empty():
            self.tx_queue.get_nowait()
            self.tx_queue.task_done()
        self.clear_session_caches()

    def clear_session_caches(self):
        self.session.pending.clear() if hasattr(self.session, "pending") else None
        self.session.recent.clear() if hasattr(self.session, "recent") else None
        self.session.trace_responses.clear() if hasattr(self.session, "trace_responses") else None
        self.session.implicit_acks.clear() if hasattr(self.session, "implicit_acks") else None
        self.session.text_responses.clear() if hasattr(self.session, "text_responses") else None

    def enqueue(self, response):
        payload = response.SerializeToString()
        if len(payload) > 512 or len(self.queue) >= 5120:
            logger.warning("BLE queue full or oversized packet; dropping response")
            return
        self.queue.append(payload)
        self.counter = (self.counter + 1) & 0xffffffff
        if self.num.notifying:
            self.num.emit_properties_changed({"Value": self.num.Value})

    def on_packet(self, packet):
        if (not self.ready or self.peer is None
                or (self.tx_generation is not None and self.tx_generation != self.generation)):
            return
        try:
            response = self.session.packet_response(packet)
            if response is not None:
                self.enqueue(response)
        except Exception:
            logger.debug("BLE packet forwarding failed", exc_info=True)

    async def adapter_state(self):
        values = await self.adapter_props.call_get_all("org.bluez.Adapter1")
        return {key: bool(values[key].value) for key in ("Pairable", "Discoverable")}

    async def _close_window(self, reason):
        self.window_open = False
        self.agent.clear()
        task = self.window_task
        self.window_task = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
        if self.adapter_props is not None:
            await self.adapter_props.call_set("org.bluez.Adapter1", "Pairable", Variant("b", False))
        # Discovery is independent of permission to create a new bond.
        logger.info("BLE pairing window closed (%s)", reason)

    async def close_window(self, reason="requested"):
        async with self.window_lock:
            await self._close_window(reason)

    async def enable_discovery(self):
        await self.adapter_props.call_set("org.bluez.Adapter1", "DiscoverableTimeout", Variant("u", 0))
        await self.adapter_props.call_set("org.bluez.Adapter1", "Discoverable", Variant("b", True))

    async def open_window(self):
        async with self.window_lock:
            if self.window_open and all((await self.adapter_state()).values()):
                logger.info("BLE pairing window already open")
                return
            task = self.window_task
            self.window_task = None
            if task is not None:
                task.cancel()
            try:
                # The application owns the 120-second window. Keep BlueZ's
                # independent timeout as a fail-safe if this process crashes.
                await self.enable_discovery()
                await self.adapter_props.call_set("org.bluez.Adapter1", "PairableTimeout", Variant("u", 120))
                await self.adapter_props.call_set("org.bluez.Adapter1", "Pairable", Variant("b", True))
                state = await self.adapter_state()
                if not all(state.values()):
                    raise RuntimeError("BlueZ did not enable pairing and discovery")
                self.window_open = True
            except Exception:
                await self._close_window("open failed")
                raise
            async def expire():
                await asyncio.sleep(120)
                async with self.window_lock:
                    if self.window_task is asyncio.current_task():
                        await self._close_window("timeout")
            self.window_task = asyncio.create_task(expire())
            logger.info("BLE pairing window opened (120 s): %s", state)

    def changed(self, message):
        if (message.interface == "org.freedesktop.DBus.Properties"
                and message.member == "PropertiesChanged" and len(message.body) >= 2
                and message.body[0] == "org.bluez.Device1"):
            paired = message.body[1].get("Paired")
            if paired is not None and paired.value and self.agent.pending and message.path.endswith(self.agent.pending["device"]):
                self.agent.clear()
        if (message.interface == "org.freedesktop.DBus.Properties"
                and message.member == "PropertiesChanged"
                and message.path == self.peer and len(message.body) >= 2
                and message.body[0] == "org.bluez.Device1"):
            connected = message.body[1].get("Connected")
            if connected is not None and not connected.value:
                self.reset()

    async def tx_worker(self):
        """Serialize radio TX without holding the GATT write or snapshot lock."""
        while True:
            generation, packet = await self.tx_queue.get()
            try:
                if generation != self.generation or self.stopping:
                    continue
                self.tx_generation = generation
                logger.info("BLE TX started: client_id=%08x", packet.id)
                response = await self.session.send_packet(packet)
                async with self.lock:
                    if self.ready and generation == self.generation and not self.stopping:
                        self.enqueue(response)
                logger.info("BLE TX finished: client_id=%08x", packet.id)
            except Exception:
                logger.exception("BLE TX worker failed")
                async with self.lock:
                    if self.ready and generation == self.generation and not self.stopping:
                        self.enqueue(self.session.queue_status(packet.id, False))
            finally:
                if self.tx_generation is not None and self.tx_generation != self.generation:
                    # An in-flight send may have repopulated caches after reset.
                    self.clear_session_caches()
                self.tx_generation = None
                self.tx_queue.task_done()

    async def receive(self, data):
        async with self.lock:
            try:
                request = mesh_pb2.ToRadio.FromString(data)
            except DecodeError:
                raise DBusError("org.bluez.Error.Failed", "Invalid protobuf")
            kind = request.WhichOneof("payload_variant")
            if kind == "disconnect":
                self.reset()
                return
            if kind == "packet" and self.ready:
                if self.stopping:
                    raise DBusError("org.bluez.Error.Failed", "BLE stopping")
                try:
                    self.tx_queue.put_nowait((self.generation, request.packet))
                except asyncio.QueueFull:
                    raise DBusError("org.bluez.Error.Failed", "BLE TX queue full")
                if self.tx_task is None or self.tx_task.done():
                    self.tx_task = asyncio.create_task(self.tx_worker())
                logger.info("BLE TX queued: client_id=%08x", request.packet.id)
                return
            if kind == "want_config_id":
                self.ready = False
                generation = self.generation
                self.queue.clear()
                self.last = b""
                responses = []
                async for response in self.session.responses(request):
                    payload = response.SerializeToString()
                    if len(payload) > 512 or len(responses) >= 5020:
                        raise DBusError("org.bluez.Error.Failed", "Configuration exceeds BLE limits")
                    responses.append(payload)
                if generation != self.generation:
                    return
                self.queue.extend(responses)
                self.ready = True
                self.counter = (self.counter + len(responses)) & 0xffffffff
                if self.num.notifying:
                    self.num.emit_properties_changed({"Value": self.num.Value})
                logger.info("BLE config snapshot: %d messages", len(responses))
            # Admin writes remain unsupported in ClientSession.

    async def start(self):
        self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        adapter = os.getenv("MESHPOINT_CLIENT_BLE_ADAPTER", "/org/bluez/hci0")
        self.adapter_path = adapter
        proxy = self.bus.get_proxy_object("org.bluez", adapter,
                                         await self.bus.introspect("org.bluez", adapter))
        self.adapter_props = proxy.get_interface("org.freedesktop.DBus.Properties")
        manager = self.bus.get_proxy_object("org.bluez", "/org/bluez",
            await self.bus.introspect("org.bluez", "/org/bluez"))
        self.agent_manager = manager.get_interface("org.bluez.AgentManager1")
        self.bus.export(ROOT + "/agent", self.agent)
        await self.agent_manager.call_register_agent(ROOT + "/agent", "DisplayYesNo")
        self.agent_registered = True
        await self.agent_manager.call_request_default_agent(ROOT + "/agent")
        logger.info("BLE default pairing agent registered (DisplayYesNo)")
        await self.close_window("startup")
        self.gatt = proxy.get_interface("org.bluez.GattManager1")
        self.advertising = proxy.get_interface("org.bluez.LEAdvertisingManager1")
        self.bus.export(ROOT, Objects(self.objects))
        for path, obj in self.objects:
            self.bus.export(path, obj)
        name = "AXON-" + self.session.identity.short_name
        self.bus.export(ROOT + "/advertisement", Advertisement(name))
        self.bus.add_message_handler(self.changed)
        dbus = self.bus.get_proxy_object("org.freedesktop.DBus", "/org/freedesktop/DBus",
            await self.bus.introspect("org.freedesktop.DBus", "/org/freedesktop/DBus"))
        await dbus.get_interface("org.freedesktop.DBus").call_add_match(
            "type='signal',sender='org.bluez',interface='org.freedesktop.DBus.Properties',member='PropertiesChanged'")
        await self.gatt.call_register_application(ROOT, {})
        self.registered = True
        await self.advertising.call_register_advertisement(ROOT + "/advertisement", {})
        self.advertised = True
        await self.enable_discovery()
        self.session.ble_active = True
        logger.info("Meshtastic BLE GATT advertising as %s (RX/TX=%s)", name, self.session.tx_enabled)

    async def stop(self):
        self.session.ble_active = False
        self.stopping = True
        self.reset()
        if self.tx_task is not None:
            self.tx_task.cancel()
            await asyncio.gather(self.tx_task, return_exceptions=True)
            self.tx_task = None
        if self.bus is None:
            return
        try:
            await self.close_window("shutdown")
            if self.adapter_props is not None:
                await self.adapter_props.call_set("org.bluez.Adapter1", "Discoverable", Variant("b", False))
            if self.agent_registered:
                await self.agent_manager.call_unregister_agent(ROOT + "/agent")
        except Exception:
            logger.debug("BLE agent cleanup failed", exc_info=True)
        try:
            if self.advertised:
                await self.advertising.call_unregister_advertisement(ROOT + "/advertisement")
        except Exception:
            logger.debug("BLE advertisement cleanup failed", exc_info=True)
        try:
            if self.registered:
                await self.gatt.call_unregister_application(ROOT)
        except Exception:
            logger.debug("BLE GATT cleanup failed", exc_info=True)
        finally:
            self.bus.disconnect()


async def start_ble_api(config, identity, pipeline, tx_service, channel_resolver=None, message_repo=None):
    if tx_service is None or os.getenv("MESHPOINT_CLIENT_BLE", "0") != "1":
        return None
    service = BLEServer(ClientSession(config, identity, pipeline, tx_service,
                                      channel_resolver, tx_enabled=os.getenv("MESHPOINT_CLIENT_BLE_TX", "0") == "1", message_repo=message_repo))
    try:
        await service.start()
    except Exception:
        await service.stop()
        raise
    pipeline.on_packet(service.on_packet)
    return service
