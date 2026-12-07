from __future__ import annotations

import json
import threading

import resources.lib.service.main as main_mod
from resources.lib.config import KEY_DEVICE_ID, KEY_STATUS, Settings, read_settings
from resources.lib.connection import LEGACY_TOKEN, LEGACY_URL, Connection, read_connection, write_connection
from resources.lib.constants import SHUTDOWN_DRAIN_SECONDS, SHUTDOWN_HTTP_TIMEOUT_SECONDS, STATUS_PAIRED
from resources.lib.log import get_logger
from resources.lib.models import Device
from resources.lib.reporter import HttpReporter, LogReporter
from resources.lib.service.delivery import Delivery
from resources.lib.sync.files import StartedFile, read_started, write_started
from resources.lib.sync.reply import connection_id
from tests.fakes import FakeKodi

URL = "http://nas:8787/webhook/kodiwatcher"


def _connection_path(tmp_path) -> str:
    return str(tmp_path / "profile/addon_data/service.crosswatch/connection.json")


def _connected(tmp_path, url: str = URL, **kwargs) -> FakeKodi:
    write_connection(_connection_path(tmp_path), Connection(url=url, token="tok"))
    return FakeKodi(root=str(tmp_path), **kwargs)


def test_the_shutdown_budget_fits_inside_kodis_kill_window():
    # Kodi injects SystemExit 5000ms after abort (PythonInvoker.cpp:62). This now constrains
    # the timeout _connect actually uses once abort is set, not a constant nothing reads.
    assert SHUTDOWN_DRAIN_SECONDS + SHUTDOWN_HTTP_TIMEOUT_SECONDS < 5.0


class Controller:
    def __init__(self) -> None:
        self.settings: list[Settings] = []
        self.pings = 0

    def on_settings_changed(self, settings, thresholds) -> None:
        self.settings.append(settings)

    def ping_now(self) -> None:
        self.pings += 1


class Queue:
    def __init__(self, device: Device) -> None:
        self.routes: list[tuple] = []
        self.device = device

    def set_device(self, device: Device) -> None:
        self.device = device

    def replace(self, sink, outbox) -> None:
        self.routes.append((sink, outbox))


def _apply(tmp_path, kodi, delivery=None, queue=None):
    # The device the settings already give, so only a change to it counts.
    controller, queue = Controller(), queue or Queue(main_mod._device(kodi, read_settings(kodi)))
    delivery = delivery or Delivery(kodi, str(tmp_path / "outbox.json"), threading.Event())
    main_mod.apply_settings(kodi, controller, queue, delivery, get_logger("test"))  # type: ignore[arg-type]
    return controller, queue, delivery


def test_a_new_connection_swaps_the_sink_and_pings_at_once(tmp_path):
    kodi = _connected(tmp_path)
    controller, queue, _ = _apply(tmp_path, kodi)
    assert [type(sink) for sink, _ in queue.routes] == [HttpReporter]
    assert controller.pings == 1


def test_a_settings_change_that_is_not_the_connection_neither_swaps_nor_pings(tmp_path):
    kodi = _connected(tmp_path)
    delivery = Delivery(kodi, str(tmp_path / "outbox.json"), threading.Event())
    delivery.build(Settings(webhook_base_url=URL, webhook_token="tok"))
    kodi.settings["debug_logging"] = "true"
    controller, queue, _ = _apply(tmp_path, kodi, delivery)
    assert queue.routes == []
    assert controller.pings == 0
    assert controller.settings[-1].debug_logging is True


def test_clearing_the_connection_swaps_to_logging(tmp_path):
    kodi = _connected(tmp_path)
    _, _, delivery = _apply(tmp_path, kodi)
    write_connection(_connection_path(tmp_path), Connection())
    _, queue, _ = _apply(tmp_path, kodi, delivery)
    assert [type(sink) for sink, _ in queue.routes] == [LogReporter]


def test_an_old_copy_of_the_settings_saved_over_the_status_line_is_put_back(tmp_path):
    # Kodi's add-on info screen saves the settings it loaded before the pairing.
    kodi = _connected(tmp_path)
    _, _, delivery = _apply(tmp_path, kodi)
    delivery._note_instance((URL, "tok"), "Living room")
    delivery.publish_status()
    kodi.settings[KEY_STATUS] = "Not paired"
    _, queue, _ = _apply(tmp_path, kodi, delivery)
    assert queue.routes == []
    assert kodi.settings[KEY_STATUS] == f"#{STATUS_PAIRED}"


def test_the_status_line_is_put_back_when_only_the_file_holds_the_old_copy(tmp_path):
    # Kodi reloads one of the add-on's settings objects after the info screen's save, and
    # not always the service's: its own copy still reads the line it wrote.
    kodi = _connected(tmp_path)
    _, _, delivery = _apply(tmp_path, kodi)
    delivery._note_instance((URL, "tok"), "Living room")
    delivery.publish_status()
    kodi.saved_settings = {**kodi.settings, KEY_STATUS: "Not paired"}
    _apply(tmp_path, kodi, delivery)
    assert kodi.saved_settings[KEY_STATUS] == f"#{STATUS_PAIRED}"


def test_a_setting_saved_from_another_settings_object_reaches_the_service(tmp_path):
    kodi = _connected(tmp_path)
    _, _, delivery = _apply(tmp_path, kodi)
    kodi.saved_settings = {**kodi.settings, "debug_logging": "true"}
    controller, _, _ = _apply(tmp_path, kodi, delivery)
    assert controller.settings[-1].debug_logging is True


def test_old_settings_saved_over_a_moved_connection_change_nothing(tmp_path):
    kodi = _connected(tmp_path)
    _, _, delivery = _apply(tmp_path, kodi)
    kodi.settings.update({LEGACY_URL: "http://old/webhook/kodiwatcher", LEGACY_TOKEN: "old"})
    _, queue, _ = _apply(tmp_path, kodi, delivery)
    assert queue.routes == []


class _Monitor:
    """Stands in for ServiceMonitor with Kodi already shutting down, so main() returns."""

    def __init__(self, controller, on_settings_changed, on_notification=None) -> None:
        del controller, on_settings_changed, on_notification

    def abortRequested(self) -> bool:
        return True


def test_the_service_starts_with_a_stored_address_it_cannot_use(tmp_path, monkeypatch):
    # Stored the way add-on 1.1.5 and earlier did, so the start moves it into its file.
    kodi = FakeKodi(
        settings={LEGACY_URL: "http://nas:99999/webhook/kodiwatcher", LEGACY_TOKEN: "tok"}, root=str(tmp_path)
    )
    monkeypatch.setattr(main_mod, "KodiRuntime", lambda player: kodi)
    monkeypatch.setattr(main_mod, "ServiceMonitor", _Monitor)
    main_mod.main()
    assert read_connection(_connection_path(tmp_path)) == Connection(
        url="http://nas:99999/webhook/kodiwatcher", token="tok"
    )
    assert kodi.settings[LEGACY_TOKEN] == ""
    logged = [message for message, _ in kodi.logged]
    assert any("service.webhook_url_rejected" in message for message in logged)
    assert any("service.stopping" in message for message in logged)
    # The sync worker started and stopped with the service.
    assert any("sync.engine.started" in message for message in logged)
    assert any("sync.engine.stopped" in message for message in logged)


def test_device_id_reread_on_settings_change(tmp_path):
    kodi = FakeKodi(
        settings={KEY_DEVICE_ID: "htpc-1"}, info_labels={"System.FriendlyName": "Lounge"}, root=str(tmp_path)
    )
    delivery = Delivery(kodi, str(tmp_path / "outbox.json"), threading.Event())
    delivery.build(Settings())
    queue = Queue(Device(id="htpc-1", name="Lounge", addon_version="0.1.0"))
    controller, _, _ = _apply(tmp_path, kodi, delivery, queue)
    assert controller.pings == 0
    kodi.settings[KEY_DEVICE_ID] = "htpc-2"
    controller, _, _ = _apply(tmp_path, kodi, delivery, queue)
    assert queue.device == Device(id="htpc-2", name="Lounge", addon_version="0.1.0")
    assert controller.pings == 1


def test_a_failing_device_lookup_still_applies_the_new_connection(tmp_path, monkeypatch):
    kodi = _connected(tmp_path)
    queue = Queue(Device(id="", name=""))

    def broken(kodi, settings):
        raise RuntimeError("device lookup failed")

    monkeypatch.setattr(main_mod, "_device", broken)
    controller = Controller()
    delivery = Delivery(kodi, str(tmp_path / "outbox.json"), threading.Event())
    try:
        main_mod.apply_settings(kodi, controller, queue, delivery, get_logger("test"))  # type: ignore[arg-type]
    except RuntimeError:
        pass
    assert [type(sink) for sink, _ in queue.routes] == [HttpReporter]


def test_a_file_watch_reports_each_change_once_after_the_first_look():
    signature: dict[str, object] = {"now": None}
    watch = main_mod.FileWatch(lambda: signature["now"])
    assert watch.changed() is False
    signature["now"] = (1, 2, 3)
    assert watch.changed() is True
    assert watch.changed() is False
    signature["now"] = None
    assert watch.changed() is True


def test_an_unpaired_service_puts_not_paired_back(tmp_path):
    kodi = FakeKodi(root=str(tmp_path))
    _, _, delivery = _apply(tmp_path, kodi)
    kodi.settings[KEY_STATUS] = "Paired with Old"
    _apply(tmp_path, kodi, delivery)
    assert kodi.settings[KEY_STATUS] == "#30074"


def test_a_new_connection_leaves_the_status_to_its_ping_reply(tmp_path):
    # The pairing script wrote "Paired with ..." already; nothing may overwrite it.
    kodi = _connected(tmp_path, settings={KEY_STATUS: "Paired with Living room"})
    _apply(tmp_path, kodi)
    assert kodi.settings[KEY_STATUS] == "Paired with Living room"


def test_the_service_start_fills_in_a_1_1_5_started_file_from_the_old_switch(tmp_path, monkeypatch):
    kodi = _connected(tmp_path, settings={"sync_enabled": "false"})
    path = tmp_path / "profile/addon_data/service.crosswatch/sync_started.json"
    write_started(str(path), StartedFile(connection=connection_id(URL), start_id="s"))
    raw = json.loads(path.read_text())
    del raw["stopped"]
    path.write_text(json.dumps(raw))
    monkeypatch.setattr(main_mod, "KodiRuntime", lambda player: kodi)
    monkeypatch.setattr(main_mod, "ServiceMonitor", _Monitor)
    main_mod.main()
    started = read_started(str(path))
    assert started is not None and started.stopped is True
