#!/bin/bash
OPENWB_BASE_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
RESTORE_DIR="$OPENWB_BASE_DIR/data/restore"
SOURCE_FILE="$RESTORE_DIR/restore.tar.gz"
WORKING_DIR="/home/openwb/openwb_restore"
LOG_FILE="$OPENWB_BASE_DIR/data/log/restore.log"
GIT_REMOTE="origin"

source "$OPENWB_BASE_DIR/runs/update_version_helpers.sh" || exit 1

# A full restore is intentionally exempt from the downgrade restriction, but
# must not race with another version change or an already scheduled reset.
exec 9>"$RESTORE_DIR/version_change.lock"
if ! flock -n 9 || [[ -f $VERSION_RESET_DROP_IN ]]; then
	echo "Ein anderer Versionswechsel oder Downgrade mit Werksreset läuft bereits."
	exit 1
fi

declare resultMessage
declare resultStatus=0

# The upload directory is writable for the web server. Therefore the archive is copied once to a location
# that is not writable for it, and only this copy is checked and extracted.
ARCHIVE_COPY="${WORKING_DIR}.tar.gz"

extract_archive()
{
	local source_file="$1"
	local target_dir="$2"
	local status=0

	rm -f "$ARCHIVE_COPY"
	if [[ ! -f $source_file || -L $source_file ]]; then
		resultMessage="Es wurde kein gültiges Archiv zur Wiederherstellung gefunden!"
		status=1
	elif ! (umask 077 && cp -- "$source_file" "$ARCHIVE_COPY"); then
		resultMessage="Das Archiv konnte nicht für die Wiederherstellung kopiert werden!"
		status=1
	# binding rules for the archive content, see the script for details; its output is the message for the user
	elif ! resultMessage=$("$OPENWB_BASE_DIR/runs/check_restore_archive.sh" "$ARCHIVE_COPY"); then
		resultMessage="${resultMessage:-Die Sicherheitsprüfung des Archivs ist fehlgeschlagen!}"
		status=1
	# extracting as root preserves file owner/group and permissions, but directory owner/group is root!
	elif ! sudo tar --verbose --extract --file="$ARCHIVE_COPY" --directory="$target_dir"; then
		resultMessage="Beim Entpacken des Archivs ist ein Fehler aufgetreten!"
		status=1
	fi
	rm -f "$ARCHIVE_COPY"
	return $status
}

{
	echo "$(date +"%Y-%m-%d %H:%M:%S") Preparation of restore started..."
	echo "****************************************"
	echo "Step 1: creating working directory \"$WORKING_DIR\""
	echo "Step 1.1: ensure working directory is empty"
	if [[ -d "$WORKING_DIR" ]]; then
		echo "Removing existing working directory"
		sudo rm -rf "$WORKING_DIR"
	fi
	mkdir -p "$WORKING_DIR"
	echo "****************************************"
	echo "Step 2: extract archive to working directory"
	if ! extract_archive "$SOURCE_FILE" "$WORKING_DIR"; then
		resultStatus=1
	else
		echo "fixing directory owner/group"
		sudo chown --verbose openwb:openwb "$WORKING_DIR/openWB" "$WORKING_DIR/openWB/data" "$WORKING_DIR/openWB/data/log"
		echo "****************************************"
		echo "Step 3: validating extracted files"
		if [[ ! -f "$WORKING_DIR/SHA256SUM" ]] ||
			[[ ! -f "$WORKING_DIR/GIT_BRANCH" ]] ||
			[[ ! -f "$WORKING_DIR/GIT_HASH" ]] ||
			[[ ! -d "$WORKING_DIR/openWB" ]] ||
			[[ ! -f "$WORKING_DIR/mosquitto/mosquitto.db" ]] ||
			[[ ! -f "$WORKING_DIR/mosquitto_local/mosquitto.db" ]]; then
			resultMessage="Das Archiv ist nicht vollständig!"
			resultStatus=1
		else
			if [[ ! -f "$WORKING_DIR/configuration.json" ]]; then
				echo "configuration missing; continue anyway"
			fi
			if [[ ! -d "$WORKING_DIR/conf_local.d" ]]; then
				echo "mosquitto configuration missing; continue anyway"
			fi
			if [[ ! -d "$WORKING_DIR/boot" ]]; then
				echo "boot file missing; continue anyway"
			fi
			if [[ ! -f "$WORKING_DIR/mosquitto_ctrl" ]]; then
				echo "mosquitto_ctrl file missing; continue anyway"
			fi
			if [[ ! -f "$WORKING_DIR/dynamic-security.json" ]]; then
				echo "dynamic-security.json file missing; continue anyway"
			fi
			if ! (cd "$WORKING_DIR" && sudo sha256sum --quiet --check "SHA256SUM"); then
				resultMessage="Einige Dateien wurden gelöscht oder bearbeitet!"
				resultStatus=1
			else
				echo "****************************************"
				echo "Step 4: sync with git"
				BRANCH=$(<"$WORKING_DIR/GIT_BRANCH")
				HASH=$(<"$WORKING_DIR/GIT_HASH")
				UPDATE_BRANCH=""
				if [[ -f "$WORKING_DIR/GIT_UPDATE_BRANCH" ]]; then
					UPDATE_BRANCH=$(<"$WORKING_DIR/GIT_UPDATE_BRANCH")
				fi
				metadataStatus=0
				validateRestoreGitMetadata "$BRANCH" "$UPDATE_BRANCH" || metadataStatus=$?
				echo "Step 4.1: fetch info from git"
				if [[ $metadataStatus -eq 1 ]]; then
					echo "invalid logical update branch '$UPDATE_BRANCH'"
					resultMessage="Der logische Update-Zweig des Archivs ist ungültig."
					resultStatus=1
				elif [[ $metadataStatus -eq 2 ]]; then
					echo "logical update branch requires detached HEAD"
					resultMessage="Das Archiv enthält widersprüchliche Git-Zweige."
					resultStatus=1
				elif ! fetchVersionRefs "$OPENWB_BASE_DIR" "$GIT_REMOTE"; then
					resultMessage="Beim Abgleich mit dem openWB Git ist ein Fehler aufgetreten!"
					resultStatus=1
				else
					echo "Step 4.2: verify git state from archive"
					if ! git -C "$OPENWB_BASE_DIR" rev-parse --verify --quiet "$HASH^{commit}" >/dev/null; then
						resultMessage="Der Git-Stand \"$HASH\" des Archivs ist ungültig."
						resultStatus=1
					elif [[ -n $BRANCH ]] && ! remoteBranchExists "$OPENWB_BASE_DIR" "$GIT_REMOTE" "$BRANCH"; then
						resultMessage="Der Entwicklungszweig \"$GIT_REMOTE/$BRANCH\" des Archivs ist ungültig."
						resultStatus=1
					else
						echo "Step 4.3: clean mosquitto configuration, will be recreated on next boot"
						sudo rm -v -f /etc/mosquitto/conf.d/openwb-*.conf
						sudo rm -v -f "/var/lib/mosquitto/dynamic-security.json"
						rm -v -f "/home/openwb/.config/mosquitto_ctrl"
						# set trigger for restore (checked in atreboot.sh)
						touch "${OPENWB_BASE_DIR}/data/restore/run_on_boot"
						resultMessage="Wiederherstellung vorbereitet. System wird neu gestartet."
						resultStatus=0
					fi
				fi
			fi
		fi
	fi
	if ((resultStatus != 0)); then
		echo "cleanup after error"
		sudo rm "$SOURCE_FILE"
		sudo rm -R "$WORKING_DIR"
	fi
} >"$LOG_FILE" 2>&1

echo "$resultMessage"
exit $resultStatus
