#!/bin/bash
OPENWBBASEDIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

dhcpcd_config_source="${OPENWBBASEDIR}/data/config/dhcpcd.conf"
dhcpcd_config_target="/etc/dhcpcd.conf"

dnsmasq_config_source="${OPENWBBASEDIR}/data/config/dnsmasq.conf"
dnsmasq_config_target="/etc/dnsmasq.conf"
proplus_profile_source="${OPENWBBASEDIR}/data/config/openwb-proplus.nmconnection"
proplus_profile_target="/etc/NetworkManager/system-connections/openwb-proplus.nmconnection"
proplus_profile_uuid="23cbe7c2-9f62-4fc6-9aa7-9481356bdd6b"

function versionMatch() {
	file=$1
	target=$2
	currentVersion=$(grep -o "openwb-version:[0-9]\+" "$file" | grep -o "[0-9]\+$")
	installedVersion=$(grep -o "openwb-version:[0-9]\+" "$target" | grep -o "[0-9]\+$")
	if ((currentVersion == installedVersion)); then
		return 0
	else
		return 1
	fi
}

function update_file() {
	file=$1
	target=$2
	if versionMatch "$file" "$target"; then
		echo "$target is up to date"
		return 0
	else
		sudo cp "$file" "$target"
		return 1
	fi
}

function get_primary_interface() {
	myPrimaryNetDevice=$(ip route get 1 | awk '{print $5;exit}')
	echo "$myPrimaryNetDevice"
}

function get_ip() {
	ip="$(ip route get 1 | awk '{print $7;exit}')"
	if [[ $ip == "" ]]; then
		ip="unknown"
	fi
	echo "$ip"
}

function get_mac() {
	mac=$(ip addr show "$(get_primary_interface)" | grep "ether" | cut -d " " -f 6)
	echo "$mac"
}

function setup_pnp_network() {
	defaultPnpIpAddress="192.168.193.250"
	defaultPnpIpPrefix=24
	defaultPnpIp="{\"address\": \"$defaultPnpIpAddress\", \"prefix\": $defaultPnpIpPrefix}"
	if myPnpIp=$(mosquitto_sub -t "openWB/system/pnp_ip" -p 1886 -C 1 -W 1 --quiet); then
		echo "got plug'n'play ip setting: '$myPnpIp'"
	else
		echo "failed getting plug'n'play ip setting! assuming '$defaultPnpIp'"
		myPnpIp="$defaultPnpIp"
	fi
	if myPnpIpAddress=$(echo "$myPnpIp" | jq -r -e '.address'); then
		echo "got plug'n'play ip address: '$myPnpIpAddress'"
		# check if the address is valid
		if ! [[ $myPnpIpAddress =~ ^(([1-9]?[0-9]|1[0-9][0-9]|2([0-4][0-9]|5[0-5]))\.){3}([1-9]?[0-9]|1[0-9][0-9]|2([0-4][0-9]|5[0-5]))$ ]]; then
			echo "invalid plug'n'play ip address! assuming '$defaultPnpIpAddress'"
			myPnpIpAddress="$defaultPnpIpAddress"
		fi
	else
		echo "failed getting plug'n'play ip address! assuming '$defaultPnpIpAddress'"
		myPnpIpAddress="$defaultPnpIpAddress"
	fi
	if myPnpIpPrefix=$(echo "$myPnpIp" | jq -r -e '.prefix'); then
		echo "got plug'n'play ip prefix: '$myPnpIpPrefix'"
		# check if the prefix is valid, prevent using too small prefixes which would cause large network ranges and potential conflicts
		if ! [[ $myPnpIpPrefix =~ ^[0-9]+$ ]] || ((myPnpIpPrefix < 8 || myPnpIpPrefix > 32)); then
			echo "invalid plug'n'play ip prefix! assuming '$defaultPnpIpPrefix'"
			myPnpIpPrefix="$defaultPnpIpPrefix"
		fi
	else
		echo "failed getting plug'n'play ip prefix! assuming '$defaultPnpIpPrefix'"
		myPnpIpPrefix="$defaultPnpIpPrefix"
	fi
	if isSecondary=$(mosquitto_sub -t "openWB/general/extern" -p 1886 -C 1 -W 1 --quiet); then
		echo "got 'is secondary' setting: '$isSecondary'"
	else
		echo "failed getting 'is secondary' setting! assuming 'false'"
		isSecondary="false"
	fi
	if [[ $isSecondary == "true" ]]; then
		echo "running as secondary, disabling plug'n'play network on dev $myPrimaryNetDevice"
		sudo ip addr del "$myPnpIpAddress/$myPnpIpPrefix" dev "$myPrimaryNetDevice"
	else
		echo "running as primary, enabling plug'n'play network on dev $myPrimaryNetDevice"
		sudo ip addr add "$myPnpIpAddress/$myPnpIpPrefix" dev "$myPrimaryNetDevice"
	fi
}

function check_internet_connection() {
	if curl -s --head --connect-timeout 3 --request GET "https://www.github.com" >/dev/null; then
		echo "Internet connection is up"
	else
		echo "ERROR: no internet connection!"
		exit 1
	fi
}

function setup_dnsmasq() {
	sudo apt-get install -y dnsmasq
	if update_file "$dnsmasq_config_source" "$dnsmasq_config_target"; then
		echo "restarting dnsmasq"
		sudo systemctl restart dnsmasq
	fi
}

function disable_dnsmasq() {
	sudo systemctl stop dnsmasq
	sudo systemctl disable dnsmasq
}

function setup_dhcpcd_proplus() {
	echo "checking dhcpcd.conf..."
	if versionMatch "$dhcpcd_config_source" "$dhcpcd_config_target"; then
		echo "no changes required"
	else
		echo "openwb section not found or outdated"
		# delete old settings with version tag
		pattern_begin=$(grep -m 1 '#' "$dhcpcd_config_source")
		pattern_end=$(grep '#' "$dhcpcd_config_source" | tail -n 1)
		sudo sed -i "/$pattern_begin/,/$pattern_end/d" "$dhcpcd_config_target"
		# add new settings
		echo "adding dhcpcd settings to $dhcpcd_config_target..."
		sudo tee -a "$dhcpcd_config_target" <"$dhcpcd_config_source" >/dev/null
		echo "done"
		echo "restarting dhcpcd"
		sudo systemctl restart dhcpcd
		sleep 5
		sudo dhclient -1 eth0
	fi
}

function disable_dhcpcd_proplus() {
	echo "checking dhcpcd.conf..."
	if versionMatch "$dhcpcd_config_source" "$dhcpcd_config_target"; then
		echo "openwb section found, deleting..."
		# delete old settings with version tag
		pattern_begin=$(grep -m 1 '#' "$dhcpcd_config_source")
		pattern_end=$(grep '#' "$dhcpcd_config_source" | tail -n 1)
		sudo sed -i "/$pattern_begin/,/$pattern_end/d" "$dhcpcd_config_target"
		echo "restarting dhcpcd"
		sudo systemctl restart dhcpcd
		sleep 5
		sudo dhclient -1 eth0
	else
		echo "no changes required"
	fi
}

function setup_proplus_trixie() {
	local changed=false
	# Only retire the old openWB-owned server. Do not stop a user's DNS service.
	if sudo cmp -s "$dnsmasq_config_source" "$dnsmasq_config_target" &&
		{ systemctl is-active --quiet dnsmasq.service || systemctl is-enabled --quiet dnsmasq.service; }; then
		sudo systemctl disable --now dnsmasq.service || return 1
	fi
	if ! sudo cmp -s "$proplus_profile_source" "$proplus_profile_target"; then
		sudo install -m 0600 "$proplus_profile_source" "$proplus_profile_target" || return 1
		changed=true
	fi
	if [[ $changed == true ]] || ! nmcli connection show uuid "$proplus_profile_uuid" >/dev/null 2>&1; then
		sudo nmcli connection load "$proplus_profile_target" || return 1
	fi
	# With no daughterboard carrier, autoconnect takes over when it returns.
	# An unchanged active profile must not be cycled during a later Core start.
	if [[ $(LC_ALL=C nmcli -g WIRED-PROPERTIES.CARRIER device show eth1) == on ]] &&
		{ [[ $changed == true ]] ||
			! nmcli -t -f UUID,DEVICE connection show --active | grep -Fxq "$proplus_profile_uuid:eth1"; }; then
		sudo nmcli --wait 20 connection up uuid "$proplus_profile_uuid" ifname eth1 || return 1
	fi
}

function disable_proplus_trixie() {
	if nmcli connection show uuid "$proplus_profile_uuid" >/dev/null 2>&1; then
		sudo nmcli connection delete uuid "$proplus_profile_uuid" || return 1
	fi
}

# On Trixie, NetworkManager owns DHCP/DNS and NAT on the isolated Pro+ port.
# This initialisation is local and must not require a default route or GitHub.
if (. /etc/os-release && [[ ${VERSION_CODENAME:-} == trixie ]]); then
	if lsusb | grep -Eq 'RTL8153|AX88179' && ip link show dev eth1 >/dev/null 2>&1; then
		echo "setting up Pro+ internal Ethernet with NetworkManager"
		setup_proplus_trixie || exit 1
	else
		disable_proplus_trixie || exit 1
	fi
	proplus_managed=true
fi

# check for LAN/WLAN connection
echo -n "Wait for connection..."
connectCounter=0
while [[ ! $(ip route get 1) ]] && ((connectCounter < 30)); do
	((connectCounter += 1))
	echo -n "."
	sleep 1
done
echo ""
if ((connectCounter >= 30)); then
	echo "ERROR: network not up after $connectCounter seconds!"
	exit 1
fi

# publish mac address
mac="$(get_mac)"
mosquitto_pub -t "openWB/system/mac_address" -p 1886 -r -m "\"$mac\""

# publish hostname
hostname=$(hostname)
echo "my hostname: $hostname"
mosquitto_pub -t "openWB/system/hostname" -p 1886 -r -m "\"$hostname\""

# image restricted to LAN only
# get local ip
ip="$(get_ip)"
echo "my primary IP: $ip"
mosquitto_pub -t "openWB/system/ip_address" -p 1886 -r -m "\"$ip\""
myPrimaryNetDevice=$(get_primary_interface)
echo "my primary interface: $myPrimaryNetDevice"
setup_pnp_network
if ! check_internet_connection; then
	exit 1
fi
if [[ ${proplus_managed:-false} == true ]]; then
	exit 0
fi

# check for pro plus
echo "ProPlus..."
if lsusb | grep -Eq 'RTL8153|AX88179'; then
	echo "second network for pro plus detected"
	setup_dnsmasq
	setup_dhcpcd_proplus
	sudo sysctl net.ipv4.ip_forward=1
	sudo iptables -t nat -A POSTROUTING -o "$myPrimaryNetDevice" -j MASQUERADE

else
	echo "no second network for pro plus detected"
	disable_dnsmasq
	disable_dhcpcd_proplus
	sudo iptables -t nat -D POSTROUTING -o "$myPrimaryNetDevice" -j MASQUERADE
	sudo sysctl net.ipv4.ip_forward=0
fi
