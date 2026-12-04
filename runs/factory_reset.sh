#!/bin/bash
OPENWBBASEDIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

# Downgrades must not continue after a partial reset. Keep the existing reset
# semantics, but check failures and verify that both retained stores were cleared.
STRICT_RESET=false
PUBLIC_PORT=1883
if [[ ${2:-} == "--strict" ]]; then
	STRICT_RESET=true
	# The local maintenance listener remains usable with user management active.
	PUBLIC_PORT=1884
	set -e -o pipefail
fi

clearRetainedStore() {
	local port=$1 status=0 remaining
	timeout 3 mosquitto_sub -t '#' --remove-retained --retained-only -p "$port" || status=$?
	[[ $status == 0 || $status == 124 ]] || return "$status"
	if [[ $STRICT_RESET == true ]]; then
		# A successful publish distinguishes an empty store from an offline broker.
		mosquitto_pub -p "$port" -t 'openWB/reset/connection_test' -m ''
		status=0
		remaining=$(timeout 3 mosquitto_sub -p "$port" -t '#' --retained-only -v) || status=$?
		[[ $status == 0 || $status == 124 ]]
		[[ -z $remaining ]]
	fi
}

if (( $(id -u) != 0 )); then
	echo "this script has to be run as root or with sudo"
	exit 1
fi

case "$1" in
	"clearall")
		echo "checking for configured cloud bridge..."
		cloud_bridge=$(timeout 1 mosquitto_sub -p "$PUBLIC_PORT" -v -t 'openWB/system/mqtt/bridge/+' | grep -E '"is_openwb_cloud": ?true') || true
		echo "$cloud_bridge"
		if [ -n "$cloud_bridge" ]; then
			cloud_bridge_index=$(echo "$cloud_bridge" | cut -d' ' -f1 | cut -d'/' -f5)
			cloud_bridge_configuration=$(echo "$cloud_bridge" | cut -d' ' -f2-)
			echo "cloud bridge is configured with index \"$cloud_bridge_index\""
			echo "configuration: $cloud_bridge_configuration"
			valid_partner_ids=$(timeout 1 mosquitto_sub -p "$PUBLIC_PORT" -t 'openWB/system/mqtt/valid_partner_ids' -C 1) || {
				[[ $STRICT_RESET != true ]] || exit 1
			}
			php -f "$OPENWBBASEDIR/runs/save_mqtt.php" "$cloud_bridge_index" ''
		else
			echo "no cloud bridge configured"
		fi
		echo "deleting retained message store of external mosquitto..."
		clearRetainedStore "$PUBLIC_PORT"
		echo "deleting retained message store of internal mosquitto..."
		clearRetainedStore 1886
		echo "deleting log data"
		rm -rf -- "$OPENWBBASEDIR/data/charge_log/"* "$OPENWBBASEDIR/data/daily_log/"* "$OPENWBBASEDIR/data/log/"*.log "$OPENWBBASEDIR/data/monthly_log/"*
		echo "reset display rotation"
		sudo sed -i "s/^lcd_rotate=[0-3]$/lcd_rotate=0/" "/boot/config.txt"
		if [ -n "$cloud_bridge" ]; then
			new_cloud_bridge_index=0
			echo "restore cloud bridge configuration at index \"$new_cloud_bridge_index\": $cloud_bridge_configuration"
			mosquitto_pub -t 'openWB/command/max_id/mqtt_bridge' -r -m $new_cloud_bridge_index -p 1886
			mosquitto_pub -t 'openWB/system/mqtt/valid_partner_ids' -r -m "$valid_partner_ids" -p 1886
			mosquitto_pub -t "openWB/system/mqtt/bridge/$new_cloud_bridge_index" -r -m "$cloud_bridge_configuration" -p 1886
			php -f "$OPENWBBASEDIR/runs/save_mqtt.php" "$new_cloud_bridge_index" "$cloud_bridge_configuration"
		fi
		bash "$OPENWBBASEDIR/runs/reset_user_management.sh" "${2:-}"
		echo "deleting openWB specific mosquitto configuration files (they will be recreated on next start)"
		sudo rm -v -f /etc/mosquitto/conf.d/openwb*.conf
		if [[ $STRICT_RESET != true ]]; then
			sudo systemctl restart mosquitto.service
		fi
		echo "all done";;
	*)
		echo "please pass \"clearall\" as parameter if you really want to reset all data stored in the internal and external broker"
		exit 1;;
esac
