#!/bin/bash
# Explicit destructive operation. Never called by systemUpdate/update_self.sh.
set -euo pipefail
OPENWB_BASE_DIR=$(cd "$(dirname "$0")/../" && pwd)
SELECTED_BRANCH=${1:-}
SELECTED_TAG=${2:-*HEAD*}
CONFIRMED_COMMIT=${3:-}
LOG_FILE="$OPENWB_BASE_DIR/data/log/update.log"
source "$OPENWB_BASE_DIR/runs/update_version_helpers.sh"

clearFlagOnFailure() {
	local status=$?
	if [[ $status != 0 ]]; then
		mosquitto_pub -p 1886 -t "openWB/system/update_in_progress" -r -m 'false' || true
	fi
}
trap clearFlagOnFailure EXIT

{
	exec 9>"$OPENWB_BASE_DIR/data/restore/version_change.lock"
	flock -n 9 || exit 1
	[[ ! -f "$OPENWB_BASE_DIR/data/restore/run_on_boot" && ! -f "$OPENWB_BASE_DIR/data/restore/factory_reset" ]] || exit 1
	if [[ -f $VERSION_RESET_DROP_IN ]]; then
		echo "A downgrade is already pending"
		exit 1
	fi
	fetchVersionRefs "$OPENWB_BASE_DIR" origin || exit 1
	resolveUpdateVersion "$OPENWB_BASE_DIR" origin "$SELECTED_BRANCH" "$SELECTED_TAG" || exit 1
	[[ $CONFIRMED_COMMIT == "$VERSION_COMMIT" ]] || exit 1
	# Reject a changed, identical or forward target instead of resetting it.
	versionNeedsReset "$OPENWB_BASE_DIR" "$VERSION_COMMIT" "$VERSION_TAG" || exit 1

	stage="$OPENWB_BASE_DIR/data/restore/version_reset"
	sudo install -d -m 700 "$stage"
	sudo install -m 600 "$OPENWB_BASE_DIR/runs/downgrade_with_reset.sh" "$stage/worker.sh"
	sudo install -m 600 "$OPENWB_BASE_DIR/runs/update_version_helpers.sh" "$stage/helpers.sh"
	for item in target branch train; do
		case "$item" in
		target) value="$VERSION_COMMIT" ;;
		branch) value="$VERSION_BRANCH" ;;
		train) value="$VERSION_TRAIN" ;;
		esac
		printf '%s\n' "$value" | sudo tee "$stage/$item" >/dev/null
	done
	sudo rm -f "$stage/reset_done" "$stage/applied" "$stage/applied_boot"
	sudo install -d "$(dirname "$VERSION_RESET_DROP_IN")"
	{
		printf '[Unit]\nWants=mosquitto.service mosquitto_local.service\n'
		printf 'After=mosquitto.service mosquitto_local.service\n\n'
		printf '[Service]\nExecStartPre=\n'
		printf 'ExecStartPre=+/bin/bash "%s/worker.sh" "%s"\n' "$stage" "$OPENWB_BASE_DIR"
		printf 'ExecStartPre=-"%s/runs/atreboot.sh"\n' "$OPENWB_BASE_DIR"
	} | sudo tee "$VERSION_RESET_DROP_IN.tmp" >/dev/null
	# Persist the complete job before publishing its boot hook atomically.
	sync
	sudo mv "$VERSION_RESET_DROP_IN.tmp" "$VERSION_RESET_DROP_IN"
	echo "#### explicitly confirmed downgrade and factory reset prepared for next boot ####"
	trap 'printf "Downgrade remains scheduled: %s failed (exit %s)\n" "$BASH_COMMAND" "$?" >&2' ERR
	sync
	sudo systemctl daemon-reload
	mosquitto_pub -p 1886 -t "openWB/system/boot_done" -r -m 'false'
	mosquitto_pub -p 1886 -t "openWB/system/update_in_progress" -r -m 'false'
	sleep 1
	sudo reboot now
} >>"$LOG_FILE" 2>&1
