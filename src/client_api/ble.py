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


class BLEServer:
    def __init__(self, session):
        self.session = session
        self.queue = deque()
        self.counter = 0
        self.last = b""
        self.peer = None
        self.lock = asyncio.Lock()
        self.bus = None
        self.gatt = self.advertising = None
        self.registered = self.advertised = False
        self.num = Characteristic(self, NUM, ["read", "notify", "encrypt-read"])
        self.objects = [(SERVICE, GattService()),
                        (SERVICE + "/char0", Characteristic(self, TO, ["write", "encrypt-write"])),
                        (SERVICE + "/char1", Characteristic(self, FROM, ["read", "encrypt-read"])),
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

    def changed(self, message):
        if (message.interface == "org.freedesktop.DBus.Properties"
                and message.member == "PropertiesChanged"
                and message.path == self.peer and len(message.body) >= 2
                and message.body[0] == "org.bluez.Device1"):
            connected = message.body[1].get("Connected")
            if connected is not None and not connected.value:
                self.reset()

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
            if kind == "want_config_id":
                self.queue.clear()
                self.last = b""
                responses = []
                async for response in self.session.responses(request):
                    payload = response.SerializeToString()
                    if len(payload) > 512 or len(responses) >= 5020:
                        raise DBusError("org.bluez.Error.Failed", "Configuration exceeds BLE limits")
                    responses.append(payload)
                self.queue.extend(responses)
                self.counter = (self.counter + len(responses)) & 0xffffffff
                if self.num.notifying:
                    self.num.emit_properties_changed({"Value": self.num.Value})
                logger.info("BLE config snapshot: %d messages", len(responses))
            # Initial milestone: no RF TX, no live RX, no admin writes.

    async def start(self):
        self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        adapter = os.getenv("MESHPOINT_CLIENT_BLE_ADAPTER", "/org/bluez/hci0")
        proxy = self.bus.get_proxy_object("org.bluez", adapter,
                                         await self.bus.introspect("org.bluez", adapter))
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
        self.session.ble_active = True
        logger.info("Meshtastic BLE GATT advertising as %s (configuration only)", name)

    async def stop(self):
        self.session.ble_active = False
        self.reset()
        if self.bus is None:
            return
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
                                      channel_resolver, message_repo=message_repo))
    try:
        await service.start()
    except Exception:
        await service.stop()
        raise
    return service
