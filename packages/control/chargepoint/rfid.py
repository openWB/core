import logging
from fnmatch import fnmatch
from typing import Optional

from control import data
from control.chargepoint.chargepoint_data import ChargepointProtocol
from helpermodules.pub import Pub
from helpermodules import timecheck

log = logging.getLogger(__name__)


class ChargepointRfidMixin:
    def _profile_accepts_rfid(self: ChargepointProtocol, timestamp: Optional[float]) -> bool:
        cutoff = self.data.set.ocpp_rfid_since
        return (cutoff is None or not self._is_ocpp_rfid_active() or self._ocpp_local_profile()
                or (timestamp is not None and timestamp > cutoff))

    def _is_rfid_allowed(self, rfid: str) -> bool:
        """Lokale Tag-Zulassung für Leserscans und zielgebundene RemoteStarts."""
        if not data.data.optional_data.data.rfid.active:
            return False
        vehicle_tag = any(rfid in v.data.tag_id for v in data.data.ev_data.values())
        if self.find_duo_partner() is not None:
            return (any(fnmatch(rfid, tag_id) for tag_id in self.template.data.valid_tags)
                    or (not self.data.set.manual_lock and vehicle_tag))
        return rfid in self.template.data.valid_tags or vehicle_tag

    def _discard_processed_rfid(self: ChargepointProtocol, cp2_data=None) -> bool:
        """Verspätete Wiederholungen anhand des zuletzt abschließend verarbeiteten Scans verwerfen."""
        if self.data.get.ocpp.remote_start:
            return False
        chargepoints = [cp for cp in (self, cp2_data) if cp is not None]
        processed = [cp.data.set.rfid_timestamp for cp in chargepoints
                     if cp.data.set.rfid_timestamp is not None]
        timestamp = self.data.get.rfid_timestamp
        if not processed:
            return False
        last_processed = max(processed)
        already_processed = timestamp is not None and timestamp <= last_processed
        for cp in chargepoints:
            if cp.data.get.ocpp.remote_start or (cp is not self and cp._is_ocpp_rfid_transaction()):
                continue
            pending_timestamp = cp.data.get.rfid_timestamp
            if (cp.data.get.rfid is not None and pending_timestamp is not None and
                    pending_timestamp <= last_processed):
                log.info("LP %s: RFID-Tag %s verworfen: Scanzeitstempel %s ist nicht neuer als der zuletzt "
                         "verarbeitete Zeitstempel %s (bereits verarbeitet oder veraltet).",
                         cp.num, cp.data.get.rfid, pending_timestamp, last_processed)
                cp.data.get.rfid = None
                cp.data.get.rfid_timestamp = None
                Pub().pub(f"openWB/set/chargepoint/{cp.num}/get/rfid", None)
                Pub().pub(f"openWB/set/chargepoint/{cp.num}/get/rfid_timestamp", None)
        # Der Leser wurde bei der ursprünglichen Verarbeitung bereits quittiert.
        # Erneutes Quittieren könnte einen inzwischen neu gescannten Tag löschen.
        return already_processed

    def _rfid_target(self: ChargepointProtocol, cp2_data, rfid_timestamp=None):
        """Nur unzugeordnete Duo-LP ohne begonnenen Ladevorgang berücksichtigen."""
        candidates = [cp for cp in (self, cp2_data)
                      if not cp.data.get.ocpp.remote_start and not cp._is_ocpp_rfid_transaction() and
                      not cp._is_ocpp_rfid_assignment_blocked() and
                      cp._profile_accepts_rfid(rfid_timestamp) and
                      cp.data.set.rfid is None and cp.data.get.plug_state and not cp.data.get.charge_state and
                      (cp.data.set.log.imported_at_plugtime == 0 or
                       cp.data.set.log.imported_at_plugtime == cp.data.get.imported)]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) != 2:
            return None
        first, second = candidates
        t1, t2 = first.data.set.plug_time, second.data.set.plug_time
        if t1 is None or t2 is None or t1 == t2:
            return None
        # plug_time wird erst bei der Verarbeitung gesetzt, nicht beim physischen Anstecken.
        # Liegt sie nach dem Scan, ist die Reihenfolge unklar: keinen der beiden LP wählen.
        # Ein erneuter Scan nach beiden plug_time-Werten erlaubt wieder eine eindeutige Auswahl.
        if rfid_timestamp is not None and max(t1, t2) > rfid_timestamp:
            return None
        # Wenn beim Scan beide Autos bereit stehen, das letzte wählen.
        return first if (t2 - t1) < 0 else second

    def _clear_pending_rfid(self: ChargepointProtocol, rfid: str, cp2_data=None,
                            rfid_timestamp: Optional[float] = None, consume_ocpp_scan: bool = False) -> None:
        """Gemeinsamen Scan einmal quittieren, verbindliche Zuordnungen behalten."""
        if rfid_timestamp is None:
            rfid_timestamp = self.data.get.rfid_timestamp
        # Auch endgültig abgelehnte Scans dürfen später keine Freigabe auslösen.
        # Die verbindliche Kartenzuordnung bleibt dabei unverändert.
        # Bei einer Duo reicht das Setzen an einem CP, da die Wiederholungsprüfung
        # den höchsten verarbeiteten Zeitstempel beider Partner berücksichtigt.
        if (rfid_timestamp is not None and
                (self.data.set.rfid_timestamp is None or rfid_timestamp > self.data.set.rfid_timestamp)):
            self.data.set.rfid_timestamp = rfid_timestamp
        newer_scan_waiting = False
        for cp in (self, cp2_data):
            if (cp is None or cp.data.get.ocpp.remote_start
                    or (not consume_ocpp_scan and cp is not self and cp._is_ocpp_rfid_transaction())):
                continue
            pending_timestamp = cp.data.get.rfid_timestamp
            if (cp.data.get.rfid is not None and pending_timestamp is not None and
                    rfid_timestamp is not None and pending_timestamp > rfid_timestamp):
                newer_scan_waiting = True
            if (cp.data.get.rfid == rfid and
                    (pending_timestamp is None or rfid_timestamp is None or pending_timestamp == rfid_timestamp)):
                if consume_ocpp_scan and cp._is_ocpp_rfid_transaction():
                    # Der Scan gehoert zur neuen Freischaltung, nicht zur laufenden Transaktion.
                    cp._discard_ocpp_rfid_authorization()
                    if cp.data.get.ocpp.authorization_flow_status in ("init", "accepted", "rejected"):
                        cp._reset_ocpp_rfid_flow()
                cp.data.get.rfid = None
                Pub().pub(f"openWB/set/chargepoint/{cp.num}/get/rfid", None)
                cp.data.get.rfid_timestamp = None
                Pub().pub(f"openWB/set/chargepoint/{cp.num}/get/rfid_timestamp", None)
        if not newer_scan_waiting:
            self.chargepoint_module.clear_rfid()

    def _link_rfid_to_cp(self: ChargepointProtocol) -> None:
        """ tested
        Wenn der Tag einem EV zugeordnet worden ist, wird der Tag unter set/rfid abgelegt und muss der Timer
        zurückgesetzt werden.
        """
        rfid = self.data.get.rfid
        if rfid is None:
            return
        # Duo-Zuordnung, falls Duo Partner vorhanden ist.
        cp2_num = self.find_duo_partner()
        cp2_data = data.data.cp_data[f"cp{cp2_num}"] if cp2_num is not None else None
        remote_start = bool(self.data.get.ocpp.remote_start)
        if cp2_data is not None and not remote_start:
            target = self._rfid_target(cp2_data, self.data.get.rfid_timestamp)
            if target is not None:
                target.data.set.rfid = rfid
                # Erfolgreiche lokale Zuordnung schliesst den gemeinsamen Scan
                # fuer beide LP ab, auch bei spaeter erneut zugestellten Kopien.
                timestamp = self.data.get.rfid_timestamp
                for cp in (self, cp2_data):
                    if (timestamp is not None and
                            (cp.data.set.rfid_timestamp is None or timestamp > cp.data.set.rfid_timestamp)):
                        cp.data.set.rfid_timestamp = timestamp
                self._clear_pending_rfid(rfid, cp2_data, self.data.get.rfid_timestamp, consume_ocpp_scan=True)
            return

        # Einzel-LP:
        if not self._profile_accepts_rfid(self.data.get.rfid_timestamp):
            self._clear_scanned_rfid()
            return
        self.data.set.rfid = rfid
        self.data.set.rfid_timestamp = self.data.get.rfid_timestamp
        if not remote_start:
            self.chargepoint_module.clear_rfid()
        else:
            self._reset_ocpp_remote_start()

        self._discard_ocpp_rfid_authorization()
        self.data.get.rfid = None
        Pub().pub(f"openWB/set/chargepoint/{self.num}/get/rfid", None)
        self.data.get.rfid_timestamp = None
        Pub().pub(f"openWB/set/chargepoint/{self.num}/get/rfid_timestamp", None)

    def _validate_rfid(self) -> None:
        """Prüft, dass der Tag an diesem Ladepunkt gültig ist und dass dieser innerhalb von 5 Minuten einem EV
        zugeordnet wird.
        """
        msg = ""
        if self.data.get.rfid is not None:
            remote_start = bool(self.data.get.ocpp.remote_start)
            if self._validate_ocpp_rfid():
                return
            rfid = self.data.get.rfid
            cp2_num = self.find_duo_partner()
            cp2_data = (data.data.cp_data.get(f"cp{cp2_num}")
                        if cp2_num is not None and not remote_start else None)
            # Duo-LP:
            if cp2_data is not None:
                # update_ev() arbeitet im Hintergrund auf einer Kopie. Dort keine
                # Scans quittieren oder den globalen Partner verändern.
                if data.data.cp_data.get(f"cp{self.num}") is not self:
                    return

                if self._discard_processed_rfid(cp2_data):
                    return

                # Der Zeitstempel gehört zum eigenen Tag, nicht zum Scan des Partners.
                timestamp = self.data.get.rfid_timestamp
                if timestamp is None:
                    timestamp = timecheck.create_timestamp()

                # Beide Ladepunkte sind bereits zugeordnet oder laden. Es wird kein weiterer ID-Tag akzeptiert.
                if all(cp.data.get.plug_state and
                       (cp.data.set.rfid is not None or cp.data.get.charge_state) for cp in (self, cp2_data)):
                    self._clear_pending_rfid(rfid, cp2_data, timestamp)
                    for cp in (self, cp2_data):
                        if not cp._is_ocpp_rfid_transaction():
                            cp.set_state_and_log("Beide Ladepunkte sind bereits zugeordnet oder laden."
                                                 " Es wird kein weiterer ID-Tag akzeptiert.")
                    return
                allowed_cps = [
                    cp for cp in (self, cp2_data)
                    if not cp.data.get.ocpp.remote_start and not cp._is_ocpp_rfid_transaction()
                    and not cp._is_ocpp_rfid_assignment_blocked()
                    and cp._profile_accepts_rfid(timestamp)
                    and (not cp.data.get.plug_state or (
                        cp.data.set.rfid is None and not cp.data.get.charge_state and (
                            cp.data.set.log.imported_at_plugtime == 0 or
                            cp.data.set.log.imported_at_plugtime == cp.data.get.imported)))
                ]
                target = self._rfid_target(cp2_data, timestamp)
                if target is not None:
                    allowed_cps = [target]
                elif (not self.data.get.plug_state and cp2_data._is_ocpp_rfid_transaction()
                      and not cp2_data.data.get.ocpp.remote_start
                      and cp2_data.data.get.ocpp.authorization_flow_status is None
                      and cp2_data._is_rfid_allowed(rfid)
                      and rfid == (cp2_data.data.get.ocpp.transaction_id_tag or cp2_data.data.set.rfid)
                      and cp2_data.data.get.rfid == rfid
                      and cp2_data.data.get.rfid_timestamp == self.data.get.rfid_timestamp):
                    # Derselbe Scan stoppt die Partnertransaktion: am leeren LP
                    # weder Wartehinweis noch Fahrzeugvorschau beginnen. Abschluss
                    # und Leserquittierung bleiben beim stoppenden Partner.
                    self._discard_ocpp_rfid_authorization()
                    if self.data.get.ocpp.authorization_flow_status in ("init", "accepted", "rejected"):
                        self._reset_ocpp_rfid_flow()
                    self.data.get.rfid = None
                    self.data.get.rfid_timestamp = None
                    Pub().pub(f"openWB/set/chargepoint/{self.num}/get/rfid", None)
                    Pub().pub(f"openWB/set/chargepoint/{self.num}/get/rfid_timestamp", None)
                    return

                # Ist Liste leer -> Abbrechen
                if not allowed_cps:
                    self._clear_pending_rfid(rfid, cp2_data, timestamp)
                    return
                if not data.data.optional_data.data.rfid.active:
                    msg = "Identifikation von Fahrzeugen ist nicht aktiviert."

                # Der Tag muss an einem erlaubten Ladepunkt oder einem EV gültig sein.
                elif not any(cp._is_rfid_allowed(rfid) for cp in allowed_cps):
                    msg = f"Der ID-Tag {rfid} ist an diesem Ladepunkt nicht gültig."
                # Timeout nur dann, wenn inzwischen kein geeignetes Auto steckt.
                elif not timecheck.check_timestamp(timestamp, 300) and target is None:
                    for cp in allowed_cps:
                        if not cp.data.get.plug_state and cp.data.get.rfid == rfid:
                            if cp.template.data.disable_after_unplug:
                                cp.data.set.manual_lock = True
                            if cp.data.set.charging_ev_data.charge_template.data.load_default:
                                cp.data.config.ev = 0
                    msg = ("Es ist in den letzten 5 Minuten kein EV angesteckt worden, dem "
                           f"der ID-Tag {rfid} zugeordnet werden kann. Daher wird dieser verworfen.")
                # Ablehnung und Timeout haben denselben Abschluss.
                if msg:
                    self._clear_pending_rfid(rfid, cp2_data, timestamp, consume_ocpp_scan=target is not None)
                    for cp in allowed_cps:
                        cp.set_state_and_log(msg)
                    return

                # Gültigen Scan nur an den erlaubten LP behalten. Am Partner
                # gegebenenfalls denselben vorläufigen Scan entfernen.
                for cp in (self, cp2_data):
                    if cp.data.get.ocpp.remote_start or (cp is not self and cp._is_ocpp_rfid_transaction()):
                        continue
                    same_scan = (cp.data.get.rfid == rfid and
                                 cp.data.get.rfid_timestamp in (None, timestamp))
                    if cp in allowed_cps and (cp.data.get.rfid is None or same_scan):
                        pending_tag, pending_timestamp = rfid, timestamp
                    elif same_scan:
                        pending_tag, pending_timestamp = None, None
                    else:
                        continue

                    cp.data.get.rfid = pending_tag
                    Pub().pub(f"openWB/set/chargepoint/{cp.num}/get/rfid", pending_tag)
                    cp.data.get.rfid_timestamp = pending_timestamp
                    Pub().pub(f"openWB/set/chargepoint/{cp.num}/get/rfid_timestamp", pending_timestamp)
                    if pending_tag is not None and not cp.data.get.plug_state:
                        cp.set_state_and_log("Wenn nach dem Scannen nicht innerhalb von 5 Minuten ein Auto"
                                             " angesteckt wird, wird der ID-Tag verworfen.")
                return
            # Einzel-LP:
            if self._discard_processed_rfid():
                return
            if data.data.optional_data.data.rfid.active:
                if self._is_rfid_allowed(rfid):
                    ocpp_active = self._is_ocpp_rfid_active()
                    # Bei aktivem OCPP auch während einer Ladung weitere RFID-Scans verarbeiten.
                    if (ocpp_active or (self.data.set.log.imported_at_plugtime == 0 or
                                        self.data.set.log.imported_at_plugtime == self.data.get.imported)):

                        if self._wait_for_ocpp_rfid_authorization():
                            return
                        if self._get_ocpp_rfid_flow() not in (None, "accepted"):
                            # OCPP-Ablehnung wird in ocpp_rfid.py ausgewertet und bereinigt.
                            pass

                        elif self.data.get.rfid_timestamp is None:
                            self.data.get.rfid_timestamp = timecheck.create_timestamp()
                            Pub().pub(f"openWB/set/chargepoint/{self.num}/get/rfid_timestamp",
                                      self.data.get.rfid_timestamp)
                            return
                        else:
                            if timecheck.check_timestamp(self.data.get.rfid_timestamp, 300):
                                self.set_state_and_log("Wenn nach dem Scannen nicht innerhalb von 5 Minuten ein Auto"
                                                       " angesteckt wird, wird der ID-Tag verworfen.")
                                return
                            elif self.data.get.plug_state is True:
                                return
                            else:
                                self.data.get.rfid_timestamp = None
                                if self.template.data.disable_after_unplug:
                                    self.data.set.manual_lock = True
                                if self.data.set.charging_ev_data.charge_template.data.load_default:
                                    self.data.config.ev = 0
                                Pub().pub(f"openWB/set/chargepoint/{self.num}/get/rfid_timestamp", None)
                                msg = ("Es ist in den letzten 5 Minuten kein EV angesteckt worden, dem "
                                       f"der ID-Tag {rfid} zugeordnet werden kann. Daher wird dieser verworfen.")
                    else:
                        msg = "Nach Ladestart wird kein anderer ID-Tag akzeptiert."
                else:
                    msg = f"Der ID-Tag {rfid} ist hier keinem Ladepunkt-Profil oder Fahrzeug zugeordnet."
            else:
                msg = "Identifikation von Fahrzeugen ist nicht aktiviert."
            if remote_start:
                self._clear_scanned_rfid()
                self.set_state_and_log(msg)
                return
            self._discard_ocpp_rfid_authorization()
            self.data.get.rfid = None
            Pub().pub(f"openWB/set/chargepoint/{self.num}/get/rfid", None)
            self.data.get.rfid_timestamp = None
            Pub().pub(f"openWB/set/chargepoint/{self.num}/get/rfid_timestamp", None)
            self._reset_ocpp_rfid_flow()
            self.chargepoint_module.clear_rfid()
            self.set_state_and_log(msg)

    def find_duo_partner(self: ChargepointProtocol) -> Optional[int]:
        try:
            # Wurde ein zweiter Ladepunkt an einer Duo konfiguriert?
            if self.data.config.type == "external_openwb" or self.data.config.type == "internal_openwb":
                for cp2 in data.data.cp_data.values():
                    if (cp2.num != self.num and
                            cp2.data.config.type in ("internal_openwb", "external_openwb") and
                            self.data.config.configuration["ip_address"] == cp2.data.config.configuration[
                                "ip_address"]):
                        return cp2.num
            return None
        except Exception:
            log.exception("Fehler in der allgemeinen Ladepunkt-Klasse")
            return None
