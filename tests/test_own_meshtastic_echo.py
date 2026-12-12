import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from src.coordinator import PipelineCoordinator
from src.models.packet import Protocol


def test_own_id_filter():
    coord = PipelineCoordinator.__new__(PipelineCoordinator)
    coord.configure_local_meshtastic_id(0x1234abcd)
    for source in ("1234abcd", "!1234ABCD"):
        assert coord._is_own_meshtastic_packet(SimpleNamespace(protocol=Protocol.MESHTASTIC, source_id=source))
    for source in ("1234abce", None, "invalid"):
        assert not coord._is_own_meshtastic_packet(SimpleNamespace(protocol=Protocol.MESHTASTIC, source_id=source))
    assert not coord._is_own_meshtastic_packet(SimpleNamespace(protocol=Protocol.MESHCORE, source_id="1234abcd"))


def test_own_echo_cannot_update_remote_roster():
    coord = PipelineCoordinator.__new__(PipelineCoordinator)
    coord.configure_local_meshtastic_id(0x1234abcd)
    decoder = Mock()
    decoder.extract_node_update.return_value = None
    coord._router = SimpleNamespace(meshtastic_decoder=decoder)
    coord._node_repo = SimpleNamespace(upsert=AsyncMock(), increment_packet_count=AsyncMock())
    own = SimpleNamespace(protocol=Protocol.MESHTASTIC, source_id="1234abcd")
    asyncio.run(coord._update_node(own))
    decoder.extract_node_update.assert_not_called()
    coord._node_repo.upsert.assert_not_awaited()
    coord._node_repo.increment_packet_count.assert_not_awaited()
    other = SimpleNamespace(protocol=Protocol.MESHTASTIC, source_id="1234abce")
    asyncio.run(coord._update_node(other))
    coord._node_repo.increment_packet_count.assert_awaited_once_with("1234abce")
