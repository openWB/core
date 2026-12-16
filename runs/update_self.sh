#!/bin/bash
OPENWB_BASE_DIR=$(cd "$(dirname "$0")/../" && pwd)
LOG_FILE="${OPENWB_BASE_DIR}/data/log/update.log"
GIT_REMOTE="origin"
SELECTED_BRANCH="${1:-}"
SELECTED_TAG="${2:-*HEAD*}"
MODE="${3:-}"
CHECKED_COMMIT="${4:-}"
DRY_RUN=0
# Exit status returned to the MQTT command handler when --check encounters a busy lock.
VERSION_CHECK_BUSY=75

source "$OPENWB_BASE_DIR/runs/update_version_helpers.sh" || exit 1

clearUpdateFlagOnFailure() {
	local status=$?
	if [[ $status -ne 0 && $DRY_RUN -eq 0 && $MODE != "--check" ]]; then
		mosquitto_pub -p 1886 -t "openWB/system/update_in_progress" -r -m 'false' || true
	fi
}
trap clearUpdateFlagOnFailure EXIT

# JSON from --check goes to the caller, diagnostics only to the update log.
exec 3>&1
{
	echo "#### checking requested version ####"
	# There is intentionally NO reset mode in the updater.
	[[ $MODE == "" || $MODE == "--check" || $MODE == "--apply" ]] || exit 1
	exec 9>"$OPENWB_BASE_DIR/data/restore/version_change.lock" || exit 1
	flock -n -E "$VERSION_CHECK_BUSY" 9 || {
		lockStatus=$?
		if [[ $lockStatus -eq $VERSION_CHECK_BUSY ]]; then
			echo "Another version change is running"
			if [[ $MODE == "--check" ]]; then
				exit "$VERSION_CHECK_BUSY"
			fi
		else
			echo "Could not acquire version change lock (exit $lockStatus)"
		fi
		exit 1
	}
	if [[ -f "$OPENWB_BASE_DIR/data/restore/run_on_boot" || -f "$OPENWB_BASE_DIR/data/restore/factory_reset" ]]; then
		echo "A restore or factory reset is already pending"
		exit 1
	fi
	if [[ -f $VERSION_RESET_DROP_IN ]]; then
		echo "A downgrade with factory reset is already pending"
		exit 1
	fi
	if [[ $MODE == "--apply" ]]; then
		# Use the commit from --check. Never resolve a newer branch tip here.
		getUpdateTrack "$SELECTED_BRANCH" || { echo "Invalid update branch"; exit 1; }
		if [[ ! $CHECKED_COMMIT =~ ^[0-9a-f]{40}$ ]]; then
			echo "Expected the full commit ID from the update check"
			exit 1
		fi
		if [[ $(git -C "$OPENWB_BASE_DIR" cat-file -t "$CHECKED_COMMIT" 2>/dev/null) != commit ]]; then
			echo "Checked update commit '$CHECKED_COMMIT' is no longer available"
			exit 1
		fi
		VERSION_COMMIT=$CHECKED_COMMIT
		VERSION_TAG=""
		if [[ -n $VERSION_TRAIN ]]; then
			tagMatchesTrain "$VERSION_TRAIN" "$SELECTED_TAG" || { echo "Expected the tag from the update check"; exit 1; }
			VERSION_TAG=$SELECTED_TAG
		elif [[ $SELECTED_BRANCH == master && $SELECTED_TAG != '*HEAD*' ]]; then
			VERSION_TAG=$SELECTED_TAG
		fi
		if [[ -n $VERSION_TAG ]]; then
			checkedTagCommit=$(git -C "$OPENWB_BASE_DIR" rev-parse --verify --quiet "refs/tags/$VERSION_TAG^{commit}") || checkedTagCommit=""
			if [[ $checkedTagCommit != "$VERSION_COMMIT" ]]; then
				echo "Checked update tag no longer points to the checked commit"
				exit 1
			fi
		fi
	else
		fetchVersionRefs "$OPENWB_BASE_DIR" "$GIT_REMOTE" || exit 1
		resolveUpdateVersion "$OPENWB_BASE_DIR" "$GIT_REMOTE" "$SELECTED_BRANCH" "$SELECTED_TAG" || {
			echo "Invalid update target"
			exit 1
		}
	fi
	resetRequired=false
	resetStatus=0
	versionNeedsReset "$OPENWB_BASE_DIR" "$VERSION_COMMIT" "$VERSION_TAG" || resetStatus=$?
	case "$resetStatus" in
	0) resetRequired=true ;;
	1) ;;
	*) echo "Cannot determine version direction"; exit 1 ;;
	esac
	if [[ $MODE == "--check" ]]; then
		jq -n -c --arg commit "$VERSION_COMMIT" --arg tag "$VERSION_TAG" --argjson reset_required "$resetRequired" \
			'{commit: $commit, tag: $tag, reset_required: $reset_required}' >&3
		exit 0
	fi
	if [[ $resetRequired == true ]]; then
		echo "Update rejected: target is not newer. Updates NEVER perform a factory reset."
		exit 1
	fi
	if [[ $DRY_RUN == 1 ]]; then
		echo "DRY RUN: target=$VERSION_COMMIT reset_required=$resetRequired; no reset, checkout or reboot"
		exit 0
	fi

	echo "#### applying version $VERSION_COMMIT without factory reset ####"
	applyVersion "$OPENWB_BASE_DIR" "$GIT_REMOTE" "$VERSION_BRANCH" "$VERSION_COMMIT" \
		"$VERSION_TRAIN" "$DRY_RUN" || exit 1
	sudo rm -v -f /etc/mosquitto/conf.d/openwb-*.conf || exit 1

	mosquitto_pub -p 1886 -t "openWB/system/boot_done" -r -m 'false'
	mosquitto_pub -p 1886 -t "openWB/system/update_in_progress" -r -m 'false'
	sleep 1
	sudo reboot now &
} >>"$LOG_FILE" 2>&1
