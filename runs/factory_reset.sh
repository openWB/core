#!/bin/bash
OPENWBBASEDIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

# Use the local maintenance listener even if unencrypted MQTT access is disabled.
PUBLIC_PORT=1884
LOCAL_PORT=1886
PARTNER_IDS_TOPIC='openWB/system/mqtt/valid_partner_ids'

# Downgrades must not continue after a partial reset. Keep the existing reset
# semantics, but verify that only the preserved cloud data is left in the stores.
set -o pipefail
STRICT_RESET=false
if [[ ${2:-} == "--strict" ]]; then
	STRICT_RESET=true
	set -e
fi

readBridgeResetTopics() {
	local port=$1 status=0 messages
	# Do not stop reading on unrelated live messages; select retained entries below.
	messages=$(mosquitto_sub -p "$port" -W 1 --quiet -F '%j' \
		-t 'openWB/system/mqtt/bridge/+' -t "$PARTNER_IDS_TOPIC") || status=$?
	# 27 is Mosquitto's expected timeout after the subscription window.
	if [[ $status != 0 && $status != 27 ]]; then
		printf 'Could not read MQTT cloud configuration on port %s (exit %s)\n' "$port" "$status" >&2
		return 1
	fi
	if ! jq -cs --arg partner "$PARTNER_IDS_TOPIC" '
		[.[] | select(.retain == 1) | {topic, payload,
			cloud: (.topic != $partner and ((.payload | fromjson).remote.is_openwb_cloud == true))
		}] | sort_by(.topic)
	' <<<"$messages" 2>/dev/null; then
		printf 'Invalid MQTT cloud configuration on port %s\n' "$port" >&2
		return 1
	fi
}

cloudResetEntries() {
	jq -c --arg partner "$PARTNER_IDS_TOPIC" '[.[] | select(.cloud or .topic == $partner)] | sort_by(.topic)'
}

planCloudReset() {
	jq -cs --arg partner "$PARTNER_IDS_TOPIC" '
		(.[1] | INDEX(.topic)) as $internal
		| any(.[][]; .cloud) as $has_cloud
		| {
			conflicts: [.[0][] | select(.cloud and $internal[.topic] != null and ($internal[.topic].cloud | not)) | .topic],
			additions: [.[0][] | select((.cloud or ($has_cloud and .topic == $partner)) and $internal[.topic] == null)]
		}
	'
}

publishMissingCloudEntries() {
	local entries entry topic
	entries=$(jq -c '.[]' <<<"$1") || return 1
	while IFS= read -r entry; do
		topic=$(jq -er '.topic' <<<"$entry") || return 1
		# Keep the payload byte-for-byte, including any trailing newlines, and out of argv.
		if ! (set -o pipefail; jq -j '.payload' <<<"$entry" |
			timeout 5 mosquitto_pub -p "$LOCAL_PORT" -q 1 -r -t "$topic" -s); then
			printf 'Could not restore retained MQTT topic %s on port %s\n' "$topic" "$LOCAL_PORT" >&2
			return 1
		fi
	done <<<"$entries"
}

clearRetainedStore() {
	local port=$1 status=0 messages remaining
	shift
	# --remove-retained only clears retained messages. Do not exit early on a live message.
	mosquitto_sub -p "$port" -W 3 --quiet -t '#' --remove-retained "$@" >/dev/null || status=$?
	if [[ $status != 0 && $status != 27 ]]; then
		printf 'Could not clear retained MQTT messages on port %s (exit %s)\n' "$port" "$status" >&2
		return 1
	fi
	if [[ $STRICT_RESET == true ]]; then
		status=0
		messages=$(mosquitto_sub -p "$port" -W 3 --quiet -t '#' -F '%r %t' "$@") || status=$?
		remaining=$(awk '/^1 / { print substr($0, 3) }' <<<"$messages")
		if [[ ( $status != 0 && $status != 27 ) || -n $remaining ]]; then
			printf 'MQTT verification failed on port %s (exit %s). Remaining retained topics:\n%s\n' \
				"$port" "$status" "$remaining" >&2
			return 1
		fi
	fi
}

runResetStep() {
	local step=$1 status=0
	shift
	"$@" || status=$?
	if ((status != 0)); then
		printf 'Factory reset step failed: %s (exit %s)\n' "$step" "$status" >&2
		exit "$status"
	fi
}

if (( $(id -u) != 0 )); then
	echo "this script has to be run as root or with sudo"
	exit 1
fi

case "$1" in
	"clearall")
		echo "checking for configured cloud bridge..."
		public_topics=$(readBridgeResetTopics "$PUBLIC_PORT") || exit 1
		local_topics=$(readBridgeResetTopics "$LOCAL_PORT") || exit 1
		cloud_plan=$(planCloudReset <<<"$public_topics"$'\n'"$local_topics") || exit 1
		conflicts=$(jq -r '.conflicts[]' <<<"$cloud_plan") || exit 1
		if [[ -n $conflicts ]]; then
			printf 'Cloud bridge ID already used by another internal MQTT bridge:\n%s\n' "$conflicts" >&2
			exit 1
		fi
		additions=$(jq -c '.additions' <<<"$cloud_plan") || exit 1
		if [[ $additions != '[]' ]]; then
			echo "restoring missing cloud entries on the internal broker"
			expected_local=$(jq -cs 'add' <<<"$local_topics"$'\n'"$additions" | cloudResetEntries) || exit 1
			publishMissingCloudEntries "$additions" || exit 1
			local_topics=$(readBridgeResetTopics "$LOCAL_PORT") || exit 1
			local_cloud=$(cloudResetEntries <<<"$local_topics") || exit 1
			if [[ $local_cloud != "$expected_local" ]]; then
				printf 'Could not verify restored MQTT cloud entries on port %s\n' "$LOCAL_PORT" >&2
				exit 1
			fi
			# The internal broker may already have mirrored the restored values outward.
			public_topics=$(readBridgeResetTopics "$PUBLIC_PORT") || exit 1
		fi
		public_cloud=$(cloudResetEntries <<<"$public_topics") || exit 1
		local_cloud=$(cloudResetEntries <<<"$local_topics") || exit 1
		cloud_topics=$(jq -sr --arg partner "$PARTNER_IDS_TOPIC" \
			'[.[][] | .topic | select(. != $partner)] | unique[]' <<<"$public_cloud"$'\n'"$local_cloud") || exit 1
		keep_topics=()
		if [[ -n $cloud_topics ]]; then
			keep_topics+=(-T "$PARTNER_IDS_TOPIC")
			while IFS= read -r topic; do
				keep_topics+=(-T "$topic")
			done <<<"$cloud_topics"
			echo "keeping cloud bridge configuration and partner IDs"
		else
			echo "no cloud bridge configured"
		fi
		echo "deleting retained message store of external mosquitto..."
		clearRetainedStore "$PUBLIC_PORT" "${keep_topics[@]}" || exit 1
		echo "deleting retained message store of internal mosquitto..."
		clearRetainedStore "$LOCAL_PORT" "${keep_topics[@]}" || exit 1
		if [[ -n $cloud_topics ]]; then
			public_topics_after=$(readBridgeResetTopics "$PUBLIC_PORT") || exit 1
			local_topics_after=$(readBridgeResetTopics "$LOCAL_PORT") || exit 1
			public_cloud_after=$(cloudResetEntries <<<"$public_topics_after") || exit 1
			local_cloud_after=$(cloudResetEntries <<<"$local_topics_after") || exit 1
			if [[ $public_cloud != "$public_cloud_after" || $local_cloud != "$local_cloud_after" ]]; then
				echo "MQTT cloud configuration or partner IDs changed during reset" >&2
				exit 1
			fi
		fi
		echo "deleting log data"
		runResetStep "delete log data" rm -rf -- "$OPENWBBASEDIR/data/charge_log/"* "$OPENWBBASEDIR/data/daily_log/"* "$OPENWBBASEDIR/data/log/"*.log "$OPENWBBASEDIR/data/monthly_log/"*
		echo "reset display rotation"
		runResetStep "reset display rotation" sudo sed -i "s/^lcd_rotate=[0-3]$/lcd_rotate=0/" "/boot/config.txt"
		runResetStep "reset user management (see reset_user_management.log)" \
			bash "$OPENWBBASEDIR/runs/reset_user_management.sh" --strict
		echo "deleting openWB specific mosquitto configuration files (they will be recreated on next start)"
		for config in /etc/mosquitto/conf.d/openwb*.conf; do
			# An interrupted strict reset still needs the local listener on port 1884.
			if [[ $STRICT_RESET == true && $config == /etc/mosquitto/conf.d/openwb.conf ]]; then
				continue
			fi
			runResetStep "remove Mosquitto configuration $config" sudo rm -v -f -- "$config"
		done
		if [[ $STRICT_RESET != true ]]; then
			runResetStep "restart public Mosquitto broker" sudo systemctl restart mosquitto.service
		fi
		echo "all done";;
	*)
		echo "please pass \"clearall\" as parameter if you really want to reset all data stored in the internal and external broker"
		exit 1;;
esac
