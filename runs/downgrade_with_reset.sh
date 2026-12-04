#!/bin/bash
# Saved outside the tracked sources by prepare_downgrade.sh and run as a mandatory
# ExecStartPre before atreboot.sh. Never start the application after a failure.
set -euo pipefail
baseDir=$1
stage="$baseDir/data/restore/version_reset"
dropIn="/etc/systemd/system/openwb2.service.d/10-version-reset.conf"
exec >>"$stage/progress.log" 2>&1
exec 9>"$baseDir/data/restore/version_change.lock"
flock -n 9
# The boot worker needs root for services/reset, but Git must retain the normal
# repository owner's permissions (and must not trip Git's safe.directory check).
git() {
	sudo -u openwb git "$@"
}
source "$stage/helpers.sh"
target=$(<"$stage/target")
branch=$(<"$stage/branch")
train=$(<"$stage/train")
[[ $target =~ ^[0-9a-f]{40}$ ]]

if [[ ! -f "$stage/applied" ]]; then
	# Check all Git prerequisites BEFORE deleting any user data.
	validateRestoreGitMetadata "$branch" "$train"
	git -C "$baseDir" cat-file -e "$target^{commit}"
	if [[ -n $branch ]]; then
		remoteBranchExists "$baseDir" origin "$branch"
	fi
	if [[ ! -f "$stage/reset_done" ]]; then
		echo "Executing confirmed factory reset before downgrade to $target"
		bash "$baseDir/runs/factory_reset.sh" clearall --strict
		# Persist the cleared broker state before changing any source files.
		systemctl stop mosquitto.service mosquitto_local.service
		sync
		touch "$stage/reset_done"
		sync
	fi
	# On a retry after power loss the brokers might be running again.
	systemctl stop mosquitto.service mosquitto_local.service
	applyVersion "$baseDir" origin "$branch" "$target" "$train"
	sync
	cat /proc/sys/kernel/random/boot_id >"$stage/applied_boot"
	touch "$stage/applied"
	sync
	# Reboot with the target's service/runtime configuration. Keep the guard
	# until the next boot, so even an unsuccessful reboot cannot start Python.
	systemctl reboot
	exit 1
fi

# A service restart in the SAME boot is not the required post-checkout reboot.
if [[ $(<"$stage/applied_boot") == $(</proc/sys/kernel/random/boot_id) ]]; then
	systemctl reboot
	exit 1
fi
[[ $(git -C "$baseDir" rev-parse HEAD) == "$target" ]]
echo "Factory reset and downgrade completed"
rm -f "$dropIn"
# Do not reload systemd's executing ExecStartPre command list here. The on-disk
# override is gone; the current list can safely continue with target atreboot.sh.
rm -f "$stage/pending"
sync
