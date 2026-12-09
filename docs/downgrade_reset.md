# Versionswechsel und Downgrade mit Werksreset

## Regel

- **Ein Update führt niemals einen Werksreset aus.** Ein älteres Update-Ziel
  wird ausschließlich abgelehnt, niemals automatisch in einen Reset umgewandelt.
- Derselbe Commit und ein Commit mit neuerem **Committer-Zeitstempel** dürfen
  ohne Reset installiert werden, auch über Branchgrenzen hinweg.
- Ein älterer Commit benötigt einen ausdrücklich bestätigten Werksreset.
  Verschiedene Commits mit identischem Zeitstempel werden ebenfalls so behandelt.
- Der bestehende Werksreset löscht Einstellungen, Benutzer, Ladeprotokolle
  und Auswertungen. Bei beiden Reset-Arten bleiben eine konfigurierte
  openWB-Cloud-Bridge und ihre Partnerfreigaben erhalten. Die Bridge behält
  ihre ID und ihre Mosquitto-Konfigurationsdatei. Fehlen diese MQTT-Einträge
  intern, werden sie vor dem Löschen aus dem öffentlichen Broker ergänzt.
  Vorhandene interne Werte haben Vorrang. Bei einem Konflikt mit einer anderen
  Bridge unter derselben ID bricht der Reset vor dem Löschen ab.
- Vollständige Backup-Restores dürfen weiterhin die damalige Software mit
  ihren damaligen Daten wiederherstellen.
- Manuelle SSH-/Root-Eingriffe sind nicht Gegenstand der Sperre.

Der Zeitstempel ist ein vereinbartes Indiz, kein Beweis für Datenkompatibilität.
Ein Reset macht zudem nicht jedes historische Release mit dem heutigen
Betriebssystem beziehungsweise Python automatisch lauffähig.

## Schnittstelle und Prüfung

`systemUpdate` prüft das Ziel vor Cloud-Sicherungen und Secondary-Updates.
Der Updater erhält anschließend mit `--apply` dieselbe vollständige Commit-ID
und prüft sie unter der Sperre erneut gegen den aktuell installierten Commit.
Ein inzwischen verschobener Tag oder Branch ändert das Ziel dieses Auftrags nicht.
Beide Prüfungen lehnen ältere Ziele ab. Reset-Parameter werden im normalen Update-Befehl
ausdrücklich zurückgewiesen; `update_self.sh` besitzt keinen Reset-Modus.

Nur der separate Befehl `systemDowngrade` darf den ausdrücklich gewählten
Vorgang „Downgrade und zurücksetzen“ anstoßen. Dafür müssen `data.reset`
der boolesche Wert `true` und
`data.target_commit` die vollständige bestätigte Ziel-Commit-ID sein.
Ein verschobener Tag/Branch kann damit nicht einen anderen destruktiven
Downgrade unterschieben. Die Vorbereitung läuft ausschließlich über
`prepare_downgrade.sh`, nicht über das Update-Skript. Das UI bietet diesen
Bestätigungsdialog nur beim expliziten Versionswechsel unter Entwicklungszweig
an, niemals vom normalen Update-Button aus. Automatische Secondary-Updates
verwenden weiterhin ausschließlich `systemUpdate`.

Bei aktiver Benutzerverwaltung benötigt `systemDowngrade` dieselbe
MQTT-Berechtigung wie `factoryReset` (Datenverwaltung oder Voller Zugriff).
Für `systemUpdate` gilt weiterhin die Berechtigung für die Systemeinstellungen.
Der ACL-Abgleich beim Start übernimmt die neue Zuordnung auch für bestehende
Benutzerverwaltungen.

Die Versionsliste liefert `commit` und `tags` für die Anzeige und für verfügbare
Ziele zusätzlich `metadata`:

```json
{
  "commit": "vollständige-commit-id",
  "timestamp": 1700000200,
  "tags": {
    "2.3.0": {
      "commit": "vollständige-commit-id",
      "timestamp": 1700000000
    }
  }
}
```

Für Release und Beta ohne passenden Tag bleibt `commit` leer, `tags` ist leer
und `metadata` ist `null`. Die UI zeigt den Kanal als nicht verfügbar an;
der Stand von `master` wird nur unter `master` angezeigt.

`openWB/system/current_commit_hash` und
`openWB/system/current_commit_timestamp` liefern den installierten Stand.
Die UI nutzt diese Daten nur zur Darstellung; das Backend bleibt verbindlich.
Die bestehenden Leserollen erhalten die beiden neuen Topics ebenfalls;
die angehobene ACL-Version aktualisiert Installationen mit aktiver Benutzerverwaltung.
Core und die passende ui-settings-Version müssen gemeinsam ausgeliefert werden.

## Geschützter Bootablauf

Ein bestätigter Downgrade setzt die laufende Regelung **nicht** sofort zurück.
Stattdessen werden durch `prepare_downgrade.sh` Ziel und benötigte Skripte unter
`data/restore/version_reset/` abgelegt. Das temporäre systemd-Drop-in
`/etc/systemd/system/openwb2.service.d/10-version-reset.conf`
führt den gespeicherten Worker als zwingenden `ExecStartPre` **vor**
`atreboot.sh` und der Python-Regelung aus. Ein Downgrade gilt erst mit dem
fertig installierten Drop-in als vorgemerkt. Es wird nach dem Speichern der
vollständigen Vorbereitung atomar installiert und sperrt bis zum Abschluss
weitere Updates, Downgrades und Backup-Restores.

Schlägt nach der Installation des Drop-ins ein Schritt fehl, bleibt der
Downgrade mit Werksreset für den nächsten Start vorgemerkt. Die Oberfläche
meldet diesen Zustand; der fehlgeschlagene Schritt steht im Update-Protokoll.

1. Erster Neustart: Git-Voraussetzungen prüfen und den bestehenden Werksreset
   im strengen Modus ausführen. Beide MQTT-Speicher müssen erreichbar und
   bis auf die bestehende Cloud-Bridge und ihre Partnerfreigaben leer sein.
   Für den öffentlichen Broker wird der lokale
   Wartungslistener auf Port 1884 verwendet.
2. Broker stoppen, bis zu 30 Sekunden auf das Ende von `mosquitto_local`
   warten und den zurückgesetzten Zustand synchronisieren. Bei einer
   Zeitüberschreitung bricht der Worker ab. Erst danach `reset_done` speichern.
   Die Konfiguration für Port 1884 wird erst entfernt, wenn der Marker
   dauerhaft gespeichert ist.
3. Mit den gespeicherten Helper-Funktionen auf den bestätigten Commit wechseln.
   Git läuft weiterhin als `openwb`, nicht als root.
4. Quellen synchronisieren, `applied` speichern und nochmals neu starten.
   Die alte Software startet in diesem Boot noch nicht.
5. Beim folgenden Boot den Zielcommit prüfen und erst dann das Drop-in
   entfernen und den normalen Start zulassen. Ein bloßer Service-Neustart im
   selben Boot reicht nicht; dazu wird die Linux-Boot-ID geprüft.

Reset- oder Checkoutfehler blockieren den Anwendungsstart. Nach einem Abbruch
kann der Worker den Vorgang wiederholen, ohne einen bereits erfolgreich
abgeschlossenen Reset erneut ausführen zu müssen. Er benötigt nach dem
Checkout nicht die Reset-/Helper-Implementierung der alten Zielversion.
Das Fortschrittsprotokoll liegt unter
`data/restore/version_reset/progress.log` und überlebt die Loglöschung des Resets.

Parallele Versionswechsel/Restore-Vorbereitungen werden über
`data/restore/version_change.lock` gesperrt. Ein bereits vorgemerkter
Restore/Reset wird nicht durch einen normalen Update-Auftrag überschrieben.
Ein lokaler Downgrade stößt keine automatischen Secondary-Updates an.

**Fehlerbehandlung:** Marker und Drop-in nicht pauschal löschen. Zuerst
Protokoll, `reset_done`, `applied`, Zielcommit und Zustand des Geräts prüfen.
Eine echte Linux-/systemd-/MQTT-Abnahme sowie Tests mit Unterbrechungen bleiben
vor einer Freigabe erforderlich.
