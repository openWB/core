#!/bin/bash
# Saved outside the tracked sources by prepare_downgrade.sh and run as a mandatory
# ExecStartPre before atreboot.sh. Never start the application after a failure.
set -euo pipefail
baseDir=$1
stage="$baseDir/data/restore/version_reset"
exec >>"$stage/progress.log" 2>&1
exec 9>"$baseDir/data/restore/version_change.lock"
flock -n 9
# The boot worker needs root for services/reset, but Git must retain the normal
# repository owner's permissions (and must not trip Git's safe.directory check).
git() {
	sudo -u openwb git "$@"
}

stopBrokers() {
	local group cgroup processes deadline
	# The SysV stop script can remove its PID file before the broker exits.
	# Capture the service's cgroup before stopping it so we can wait for its processes.
	group=$(systemctl show --property=ControlGroup --value mosquitto_local.service) || return 1
	systemctl stop mosquitto.service mosquitto_local.service || return 1
	[[ -n $group ]] || return 0
	if [[ -f /sys/fs/cgroup/cgroup.controllers ]]; then
		cgroup="/sys/fs/cgroup$group"
	elif [[ -d /sys/fs/cgroup/systemd ]]; then
		cgroup="/sys/fs/cgroup/systemd$group"
	else
		echo "Cannot locate the systemd cgroup for mosquitto_local.service" >&2
		return 1
	fi
	deadline=$((SECONDS + 30))
	while [[ -d $cgroup ]]; do
		if ! processes=$(cat "$cgroup/cgroup.procs" 2>/dev/null); then
			# systemd may remove an empty cgroup while we are checking it.
			[[ -d $cgroup ]] || return 0
			echo "Cannot check whether mosquitto_local.service has stopped" >&2
			return 1
		fi
		[[ -n $processes ]] || return 0
		if (( SECONDS >= deadline )); then
			echo "Timed out after 30 seconds waiting for mosquitto_local.service to stop" >&2
			return 1
		fi
		sleep 0.2
	done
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
	fi
	# On a retry after power loss the brokers might be running again.
	stopBrokers
	if [[ ! -f "$stage/reset_done" ]]; then
		# Persist the cleared broker state before changing any source files.
		sync
		touch "$stage/reset_done"
		sync
	fi
	# Remove the maintenance listener only once reset_done is durable.
	rm -v -f -- /etc/mosquitto/conf.d/openwb.conf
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
rm -f "$VERSION_RESET_DROP_IN"
# Do not reload systemd's executing ExecStartPre command list here. The on-disk
# override is gone; the current list can safely continue with target atreboot.sh.
sync
