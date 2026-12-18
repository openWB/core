import logging
from typing import Tuple, Optional
from control import data
from helpermodules.pub import Pub
from control.ocpp.helper import (
    get_chargebox_id, is_ocpp_stop_active, is_ocpp_local_profile, is_valid_pending_stop, _get_formatted_time,
)

from modules.common.fault_state_level import FaultStateLevel
from ocpp.v16.enums import ChargePointStatus

log = logging.getLogger(__name__)


class ChargepointOcppMixin:
    def _process_ocpp_backend_message(self) -> None:
        message = self.data.get.ocpp.backend_message
        if message is not None:
            if data.data.optional_data.data.ocpp.config.active and get_chargebox_id(self):
                self.set_state_and_log(f"OCPP: {message}")
            self.data.get.ocpp.backend_message = None
            Pub().pub(f"openWB/set/chargepoint/{self.num}/get/ocpp/backend_message", None)

    def _ocpp_local_profile(self, vehicle: Optional[int] = None) -> bool:
        return bool(self._is_ocpp_rfid_active() and is_ocpp_local_profile(self, vehicle))

    def _ocpp_profile_session_open(self) -> bool:
        """Prüft auf einen lokal noch nicht abgeschlossenen Vorgang, nicht auf den Replay."""
        ocpp = self.data.get.ocpp
        if ocpp.transaction_id is not None or ocpp.authorization_flow_status in (
                "start_pending", "start_authorizing", "start_starting", "start_unconfirmed"):
            return True
        if ocpp.pending_transactions:
            return not all(is_valid_pending_stop(entry) and entry["finalized"]
                           for entry in ocpp.pending_transactions)
        return ocpp.authorization_flow_status in ("stop_pending", "stop_error")

    def _process_ocpp_start(self, vehicle: Optional[int] = None) -> None:
        """Verarbeitet OCPP-Startanforderungen und das Zurücksetzen der Startsperre."""
        chargebox_id = get_chargebox_id(self)
        rfid = self.data.set.rfid
        if self.find_duo_partner() is None or not self.data.get.plug_state:
            rfid = rfid or self.data.get.rfid
        id_tag = rfid or self.data.get.vehicle_id
        cutoff = self.data.set.ocpp_rfid_since
        if cutoff is not None:
            id_tag = self.data.set.rfid if self._profile_accepts_rfid(self.data.set.rfid_timestamp) else None
        if data.data.optional_data.data.ocpp.config.active and chargebox_id:
            if (self.data.get.plug_state is False and
                    not data.data.ocpp_client.is_unlock_in_progress(chargebox_id)):
                data.data.ocpp_client.clear_start_block(chargebox_id)
            elif (self.data.get.ocpp.connected
                    and self.data.get.plug_state and id_tag
                    and not self._ocpp_local_profile(vehicle)
                    and not self.data.get.ocpp.pending_transactions
                    and not is_ocpp_stop_active(self.data.get.ocpp)
                    and self.data.get.ocpp.authorization_flow_status not in (
                        "init", "start_pending", "start_starting", "start_authorizing", "start_unconfirmed"
                    )):
                data.data.ocpp_client.request_start(
                    chargebox_id=chargebox_id,
                    connector_id=1,
                    id_tag=id_tag,
                    imported=self.data.get.imported,
                )
            elif (self.data.get.plug_state and id_tag and
                  self.data.get.ocpp.authorization_flow_status in (
                      "init", "start_pending", "start_starting", "start_authorizing", "start_unconfirmed"
                  )):
                log.debug("OCPP %s: Start wartet auf RFID-Autorisierung/StartTransaktion", chargebox_id)
            elif self.data.get.plug_state and id_tag and not self.data.get.ocpp.connected:
                log.debug("OCPP %s: Kein Start ohne Verbindung zum OCPP-Server.", chargebox_id)

    def _publish_ocpp_state(self) -> None:
        chargebox_id = get_chargebox_id(self)
        if data.data.optional_data.data.ocpp.config.active and chargebox_id:
            # Der Client filtert unveränderte Statusmeldungen vor dem Versand.
            self.ocpp_send_status_notification()
            # Snapshots auch ohne Transaktion für Trigger aktuell halten.
            # Periodisch sendet der Client nur während einer aktiven Transaktion.
            data.data.ocpp_client.transfer_values(
                chargebox_id,
                1,
                self.data.get.ocpp.transaction_id,
                int(self.data.get.imported),
                _get_formatted_time(),
            )

    def _reset_ocpp_stop_flags_after_unplug(self) -> None:
        """Setzt OCPP-Stop-Sperren nach Abstecken und abgeschlossener Entriegelung zurück."""
        if (is_ocpp_stop_active(self.data.get.ocpp) and
                self.data.get.plug_state is False and
                not data.data.ocpp_client.is_unlock_in_progress(get_chargebox_id(self))):
            self.data.get.ocpp.remote_stop = False
            self.data.get.ocpp.unlock_stop = False
            Pub().pub(f"openWB/set/chargepoint/{self.num}/get/ocpp/unlock_stop", False)
            Pub().pub(f"openWB/set/chargepoint/{self.num}/get/ocpp/remote_stop", False)

            self.data.get.ocpp.reset = False
            Pub().pub(f"openWB/set/chargepoint/{self.num}/get/ocpp/reset", False)

            self.data.get.ocpp.rfid_stop = False
            Pub().pub(f"openWB/set/chargepoint/{self.num}/get/ocpp/rfid_stop", False)

    def _sync_ocpp_lifecycle(self) -> None:
        data.data.ocpp_client.sync_chargepoint_lifecycle(
            self.num,
            self.data.config.ocpp_chargebox_id,
            self.data.config.ocpp_chargebox_password,
            data.data.optional_data.data.ocpp.config.active,
        )

    def _is_ocpp(self, vehicle: Optional[int] = None) -> Tuple[bool, Optional[str]]:
        # OCPP darf Ladepunkte ohne OCPP-Konfiguration nicht beeinflussen.
        if (
            not data.data.optional_data.data.ocpp.config.active
            or not get_chargebox_id(self)
        ):
            return True, None

        state = all(self.data.get.ocpp.availability)
        local = self._ocpp_local_profile(vehicle)
        cutoff = self.data.set.ocpp_rfid_since
        if self.data.get.ocpp.previous_chargebox_id:
            if self.data.get.ocpp.authorization_flow_status == "start_unconfirmed":
                message = "Keine Ladung: OCPP-ID-Wechsel wartet auf Abstecken, da die Startbestätigung fehlt. " \
                          "Stecker abziehen und erneut verbinden."
            else:
                message = "Keine Ladung: OCPP-ID wird geändert. Bisherigen Vorgang zuerst beenden."
            state = False
        elif self.data.get.ocpp.authorization_flow_status == "start_unconfirmed":
            message = "Keine Ladung: Startbestätigung vom OCPP-Server fehlt. " \
                      "Stecker abziehen und erneut verbinden."
            state = False
        elif not local and not self.data.get.ocpp.connected and self.data.get.ocpp.transaction_id is None:
            message = "Keine Ladung: Verbindung zum OCPP-Server fehlt."
            state = False
        elif not state:
            message = "Keine Ladung: Ladepunkt ist OCPP-seitig nicht verfügbar."
            state = False
        elif self.data.get.ocpp.reset:
            message = "Keine Ladung: Transaktion vom OCPP-Server durch ein Reset gestoppt. " \
                      "Stecker abziehen und erneut verbinden."
            state = False

        elif self.data.get.ocpp.unlock_stop:
            message = "Keine Ladung: Buchsenentriegelung angefordert. Stecker abziehen und erneut verbinden."
            state = False
        elif self.data.get.ocpp.remote_stop:
            message = "Keine Ladung: Transaktion vom OCPP-Server gestoppt. " \
                      "Stecker abziehen und erneut verbinden."
            state = False
        elif self.data.get.ocpp.rfid_stop:
            message = "Keine Ladung: Transaktion per RFID gestoppt. " \
                      "Stecker abziehen und erneut verbinden."
            state = False
        elif local and self._ocpp_profile_session_open():
            return False, "OCPP: Der bisherige Vorgang muss zuerst beendet werden."
        elif not local and self.data.get.ocpp.pending_transactions:
            return False, "OCPP: Warte auf Bestätigung des Transaktionsendes."
        elif not local and (not self.data.get.ocpp.tag_accepted or (
                cutoff is not None and self.data.get.ocpp.transaction_id is None)):
            message = {
                "init": "RFID-Autorisierung am OCPP-Server läuft.",
                "start_pending": "OCPP-Transaktionstart wird vorbereitet.",
                "start_authorizing": "RFID-Autorisierung am OCPP-Server läuft.",
                "start_starting": "RFID akzeptiert. OCPP-Transaktion wird gestartet.",
                "start_rejected": "Keine Ladung: OCPP Authorisierung abgelehnt.",
                "start_error": "Keine Ladung: Fehler beim OCPP-Transaktionstart.",
                "stop_pending": "Ladevorgang wird beendet.",
                "stop_error": "Server hat das Ende des Ladevorgangs nicht bestätigt.",
            }.get(self.data.get.ocpp.authorization_flow_status)
            if message is None and self.data.get.plug_state:
                if self.data.set.rfid:
                    message = "Warte auf OCPP-Transaktionsfreigabe."
                elif self.data.get.ocpp.remote_start:
                    message = "Warte auf Verarbeitung der OCPP-Startanforderung."
                elif self.data.get.rfid:
                    partner_num = self.find_duo_partner()
                    partner = data.data.cp_data.get(f"cp{partner_num}") if partner_num is not None else None
                    if (partner is not None and
                            self._rfid_target(partner, self.data.get.rfid_timestamp) is None):
                        message = "RFID erkannt. Keine eindeutige Zuordnung zu einem Duo-Ladepunkt möglich."
                    else:
                        message = "Warte auf OCPP-Transaktionsfreigabe."
                elif self.data.get.vehicle_id and cutoff is None:
                    message = "Warte auf OCPP-Transaktionsfreigabe."
                else:
                    message = "Keine Ladung: RFID zur OCPP-Freigabe erforderlich."
            state = False
        else:
            message = None

        # Eine laufende Transaktion darf offline weiterladen. Den Hinweis
        # trotzdem jeden Zyklus anzeigen, auch neben bestehenden Sperrmeldungen.
        if not self.data.get.ocpp.connected and self.data.get.ocpp.transaction_id is not None:
            message = " ".join(text for text in (
                message, "OCPP: Verbindung zum Server unterbrochen.",
            ) if text)
        return state, message

    def _chargepoint_stop_ocpp(self, profile_switch: bool = False):
        # Ocpp Stop Funktion aufrufen
        chargebox_id = get_chargebox_id(self)
        ocpp_data = self.data.get.ocpp
        transaction_exists = ocpp_data.transaction_id is not None
        start_in_progress = ocpp_data.authorization_flow_status in (
            "start_pending", "start_authorizing", "start_starting",
        )
        # hier nicht nach data.data.optional_data.data.ocpp.config.active prüfen
        # Auch ein laufender Start ohne Transaktions-ID muss abgebrochen werden können.
        if chargebox_id and (transaction_exists or start_in_progress):
            if ocpp_data.unlock_stop:
                return data.data.ocpp_client.request_stop(
                    chargebox_id=chargebox_id,
                    imported=self.data.get.imported,
                    id_tag=self.data.set.rfid,
                    reason="UnlockCommand",
                )
            elif ocpp_data.remote_stop:
                return data.data.ocpp_client.request_stop(
                    chargebox_id=chargebox_id,
                    imported=self.data.get.imported,
                    id_tag=self.data.set.rfid,
                    reason="Remote",
                )

            elif profile_switch or not self.data.get.plug_state:
                return data.data.ocpp_client.request_stop(
                    chargebox_id=chargebox_id,
                    imported=self.data.get.imported,
                    id_tag="" if profile_switch else self.data.set.rfid,
                    reason="Local" if profile_switch else "EVDisconnected",
                )

    def get_ocpp_status(self) -> ChargePointStatus:
        # Fehler haben Vorrang vor Nichtverfügbarkeit und Stop-Sperren.
        if self.data.get.fault_state >= FaultStateLevel.ERROR:
            return ChargePointStatus.faulted

        if not all(self.data.get.ocpp.availability):
            return ChargePointStatus.unavailable

        if not self.data.get.plug_state:
            return ChargePointStatus.available

        # Ein angeforderter Stop allein beendet noch keine laufende Ladung.
        # Finishing erst nach lokalem Transaktionsende, solange noch angesteckt.
        if (self.data.get.ocpp.transaction_id is None and not self.data.get.charge_state and
                is_ocpp_stop_active(self.data.get.ocpp)):
            return ChargePointStatus.finishing

        if self.data.get.ocpp.transaction_id is None:
            return ChargePointStatus.preparing

        if self.data.get.charge_state:
            return ChargePointStatus.charging

        if self.data.set.current == 0:
            return ChargePointStatus.suspended_evse

        return ChargePointStatus.suspended_ev

    def get_ocpp_status_connector_0(self) -> ChargePointStatus:
        # Connector 0 kann nur die folgenden 3 Status annehmen
        # Available, Unavailable and Faulted.

        if self.data.get.fault_state >= FaultStateLevel.ERROR:
            return ChargePointStatus.faulted

        if not self.data.get.ocpp.availability[0]:
            return ChargePointStatus.unavailable

        return ChargePointStatus.available

    def ocpp_send_status_notification(self) -> None:
        # Hier dann die StatusNotification versenden
        # im Ocpp wird sich der Status gemerkt und
        # nur neu gesendet, wenn sich der Status geändert hat
        data.data.ocpp_client.status_notification(
            chargebox_id=get_chargebox_id(self),
            connector_id=0,
            fault_state=self.data.get.fault_state,
            fault_state_str=self.data.get.fault_str,
            status=self.get_ocpp_status_connector_0()
        )
        data.data.ocpp_client.status_notification(
            chargebox_id=get_chargebox_id(self),
            connector_id=1,
            fault_state=self.data.get.fault_state,
            fault_state_str=self.data.get.fault_str,
            status=self.get_ocpp_status()
        )
