#!/bin/bash
OPENWBBASEDIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

# Use the local maintenance listener even if unencrypted MQTT access is disabled.
PUBLIC_PORT=1884
LOCAL_PORT=1886
PARTNER_IDS_TOPIC='openWB/system/mqtt/valid_partner_ids'

# Downgrades must not continue after a partial reset. Keep the existing reset
# semantics, but verify that only the preserved cloud data is left in the stores.
STRICT_RESET=false
if [[ ${2:-} == "--strict" ]]; then
	STRICT_RESET=true
	set -e -o pipefail
fi

readCloudResetTopics() {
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
		[.[] | select(.retain == 1)
		| select(.topic == $partner or ((.payload | fromjson).remote.is_openwb_cloud == true))
		| {topic, payload}] | sort_by(.topic)
	' <<<"$messages" 2>/dev/null; then
		printf 'Invalid MQTT cloud configuration on port %s\n' "$port" >&2
		return 1
	fi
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

if (( $(id -u) != 0 )); then
	echo "this script has to be run as root or with sudo"
	exit 1
fi

case "$1" in
	"clearall")
		echo "checking for configured cloud bridge..."
		public_cloud=$(readCloudResetTopics "$PUBLIC_PORT") || exit 1
		local_cloud=$(readCloudResetTopics "$LOCAL_PORT") || exit 1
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
			public_cloud_after=$(readCloudResetTopics "$PUBLIC_PORT") || exit 1
			local_cloud_after=$(readCloudResetTopics "$LOCAL_PORT") || exit 1
			if [[ $public_cloud != "$public_cloud_after" || $local_cloud != "$local_cloud_after" ]]; then
				echo "MQTT cloud configuration or partner IDs changed during reset" >&2
				exit 1
			fi
		fi
		echo "deleting log data"
		rm -rf -- "$OPENWBBASEDIR/data/charge_log/"* "$OPENWBBASEDIR/data/daily_log/"* "$OPENWBBASEDIR/data/log/"*.log "$OPENWBBASEDIR/data/monthly_log/"*
		echo "reset display rotation"
		sudo sed -i "s/^lcd_rotate=[0-3]$/lcd_rotate=0/" "/boot/config.txt"
		bash "$OPENWBBASEDIR/runs/reset_user_management.sh" "${2:-}"
		echo "deleting openWB specific mosquitto configuration files (they will be recreated on next start)"
		for config in /etc/mosquitto/conf.d/openwb*.conf; do
			# An interrupted strict reset still needs the local listener on port 1884.
			if [[ $STRICT_RESET == true && $config == /etc/mosquitto/conf.d/openwb.conf ]]; then
				continue
			fi
			sudo rm -v -f -- "$config"
		done
		if [[ $STRICT_RESET != true ]]; then
			sudo systemctl restart mosquitto.service
		fi
		echo "all done";;
	*)
		echo "please pass \"clearall\" as parameter if you really want to reset all data stored in the internal and external broker"
		exit 1;;
esac
