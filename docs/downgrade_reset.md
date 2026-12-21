# Versionswechsel und Downgrade mit Werksreset

## Regel

- **Ein Update führt niemals einen Werksreset aus.** Ein älteres Update-Ziel
  wird ausschließlich abgelehnt, niemals automatisch in einen Reset umgewandelt.
- Derselbe Commit darf ohne Reset installiert werden. Bei zwei eindeutig
  getaggten Softwareständen entscheiden die Versionsnummern, nicht die Zeitstempel.
  Bei gleicher Basisversion gilt `Alpha < Beta < RC < Release < Patch`, gefolgt
  vom numerischen Vergleich innerhalb derselben Stufe (`Beta.2 < Beta.10`).
- Wenn für einen Stand kein eindeutiger unterstützter Tag vorliegt, entscheidet
  weiterhin der **Committer-Zeitstempel**, auch über Branchgrenzen hinweg.
- Bei verschiedenen Commits benötigt ein älteres oder gleich eingestuftes
  Ziel einen ausdrücklich bestätigten Werksreset.
- Der bestehende Werksreset löscht Einstellungen, Benutzer, Ladeprotokolle
  und Auswertungen. Bei beiden Reset-Arten bleiben eine konfigurierte
  openWB-Cloud-Bridge und ihre Partnerfreigaben erhalten. Die Bridge behält
  ihre ID und ihre Mosquitto-Konfigurationsdatei. Fehlen diese MQTT-Einträge
  intern, werden sie vor dem Löschen aus dem öffentlichen Broker ergänzt.
  Vorhandene interne Werte haben Vorrang. Bei einem Konflikt mit einer anderen
  Bridge unter derselben ID bricht der Reset vor dem Löschen ab.
- Vollständige Backup-Restores dürfen weiterhin die damalige Software mit
  ihren damaligen Daten wiederherstellen. Nach den Archiv-, Prüfsummen- und
  Git-Prüfungen ermittelt der Core zuerst das **Betriebssystem der Ziel-openWB**:
  Er liest `VERSION_CODENAME` aus `/etc/os-release` und greift auf
  `/usr/lib/os-release` zurück, wenn er aus der ersten Datei keinen Wert lesen
  kann. Daraus ergibt sich die weitere Prüfung:
  - **Ziel ist Trixie:** Der Core liest `openWB/system/os_version` aus einer
    Kopie der archivierten internen MQTT-Datenbank. Bei `13 (trixie)` ist eine
    Wiederherstellung ab `2.5.0-alpha.1` möglich. Bei `11 (bullseye)` oder
    `12 (bookworm)` wird die Sicherung abgelehnt. Fehlt eine eindeutige Kennung
    im Backup, ist mindestens das finale `2.5.0` erforderlich.
  - **Ziel ist Bullseye oder ein anderes erkanntes System außer Trixie:** Es
    bleibt bei den bisherigen Restore-Prüfungen.
  - **Zielsystem nicht ermittelbar:** Es gilt direkt die Untergrenze beim
    finalen `2.5.0`.

  Für die Versionsgrenzen zählt `web/version` aus dem im Backup gespeicherten
  Git-Commit.
- Manuelle SSH-/Root-Eingriffe sind nicht Gegenstand der Sperre.

Die so ermittelte Reihenfolge ist kein Beweis für Datenkompatibilität.
Ein Reset macht zudem nicht jedes historische Release mit dem heutigen
Betriebssystem beziehungsweise Python automatisch lauffähig.

## Schnittstelle und Prüfung

`systemUpdate` prüft das Ziel vor Cloud-Sicherungen und Secondary-Updates.
Der Updater erhält anschließend mit `--apply` dieselbe vollständige Commit-ID
und gegebenenfalls den konkreten Tag und prüft das Ziel unter der Sperre erneut
gegen den aktuell installierten Commit. Zeigt der Tag inzwischen auf einen anderen
Commit, wird der Auftrag abgelehnt. Ein verschobener Branch ändert den geprüften
Ziel-Commit nicht.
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
  "tag": "2.3.1",
  "base_commit": "installierte-commit-id",
  "reset_required": false,
  "ordered_tags": ["2.3.1", "2.3.0"],
  "tags": {
    "2.3.0": {
      "commit": "vollständige-commit-id",
      "tag": "2.3.0",
      "reset_required": true
    }
  }
}
```

Für Release und Beta ohne passenden Tag bleibt `commit` leer, `tags` ist leer
und `metadata` ist `null`. Die UI zeigt den Kanal als nicht verfügbar an;
der Stand von `master` wird nur unter `master` angezeigt.

`reset_required` ist die Einstufung des Core für den in `base_commit`
angegebenen installierten Stand. Die UI verwendet sie nur, wenn `base_commit`
mit `openWB/system/current_commit_hash` übereinstimmt. `ordered_tags` gibt die
Reihenfolge der unterstützten Versions-Tags für die Anzeige vor. Für „Aktuellster
Stand“ (`*HEAD*`) verwendet die UI direkt `metadata`. Das Backend prüft jeden
Auftrag unabhängig von der Anzeige.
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
