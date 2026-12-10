#!/bin/bash
OPENWB_BASE_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

. "${OPENWB_OS_RELEASE:-/etc/os-release}"
if [[ ${VERSION_CODENAME:-} == bullseye ]]; then
	echo "Checking Bullseye security archive sources..."
	apt_dir=${OPENWB_APT_DIR:-/etc/apt}
	for source_file in "$apt_dir/sources.list" "$apt_dir/sources.list.d/"*.list "$apt_dir/sources.list.d/"*.sources; do
		[[ -f "$source_file" ]] || continue
		temporary_source=$(mktemp) || exit 1
		if ! awk '
			function flush() {
				if (block ~ /(^|\n)Suites:[ \t]*bullseye-security[ \t]*(\n|$)/) {
					gsub(/https?:\/\/security\.debian\.org\/(debian-security|debian\/security)\/?/,
						"https://archive.debian.org/debian-security", block)
				}
				printf "%s", block
				block = ""
			}
			FILENAME ~ /\.sources$/ {
				if ($0 ~ /^[ \t]*$/) { flush(); print; next }
				block = block $0 "\n"
				next
			}
			/^[ \t]*deb(-src)?[ \t]/ && /[ \t]bullseye-security[ \t]/ {
				sub(/https?:\/\/security\.debian\.org\/(debian-security|debian\/security)\/?[ \t]/,
					"https://archive.debian.org/debian-security ")
			}
			{ print }
			END { flush() }
		' "$source_file" > "$temporary_source"; then
			rm -f "$temporary_source"
			exit 1
		fi
		if ! cmp -s "$source_file" "$temporary_source"; then
			source_temporary=$(sudo mktemp "${source_file}.openwb.XXXXXX") || {
				rm -f "$temporary_source"
				exit 1
			}
			if ! sudo cp -- "$temporary_source" "$source_temporary" ||
				! sudo chown --reference="$source_file" "$source_temporary" ||
				! sudo chmod --reference="$source_file" "$source_temporary"; then
				sudo rm -f -- "$source_temporary"
				rm -f "$temporary_source"
				exit 1
			fi
			if ! sudo cp -p -- "$source_file" "$source_file.openwb-backup"; then
				sudo rm -f -- "$source_temporary"
				rm -f "$temporary_source"
				exit 1
			fi
			if ! sudo mv -fT -- "$source_temporary" "$source_file"; then
				sudo rm -f -- "$source_temporary"
				rm -f "$temporary_source"
				exit 1
			fi
			echo "Updated Bullseye security source in $source_file"
		fi
		rm -f "$temporary_source"
	done
fi

echo "install required packages with 'apt-get'..."
python_build_packages=()
python_binary_packages=()
trixie_network_packages=()
if [[ ${VERSION_CODENAME:-} == trixie ]]; then
	trixie_network_packages=(network-manager dnsmasq-base nftables)
fi
case $(dpkg --print-architecture) in
	arm64) python_binary_packages=(python3-evdev) ;;
	arm*) ;;
	*) python_build_packages=(gcc python3-dev) ;;
esac
if [[ ${VERSION_CODENAME:-} == trixie && -r ${OPENWB_DEVICE_MODEL:-/proc/device-tree/model} ]] &&
	grep -q '^Raspberry Pi' "${OPENWB_DEVICE_MODEL:-/proc/device-tree/model}"; then
	python_binary_packages+=(python3-rpi-lgpio)
fi
if ! sudo apt-get -q -o APT::Update::Error-Mode=any update; then
	echo "Failed to refresh package indexes; aborting package installation" >&2
	exit 1
fi
if ! sudo apt-get -q -y install --no-install-recommends \
	vim bc jq curl socat sshpass sudo ssl-cert mmc-utils inotify-tools \
	iptables net-tools nmap netdiscover ieee-data arp-scan \
	systemd-zram-generator dosfstools \
	apache2 libapache2-mod-php \
	php php-gd php-curl php-xml php-json \
	git \
	mosquitto mosquitto-clients \
	python3-pip \
	python3-venv \
	"${python_build_packages[@]}" \
	"${python_binary_packages[@]}" \
	"${trixie_network_packages[@]}" \
	python3-urllib3 \
	xserver-xorg x11-xserver-utils openbox-lxde-session xinput \
	lightdm lightdm-autologin-greeter accountsservice \
	chromium chromium-l10n; then
	echo "Failed to install required system packages" >&2
	exit 1
fi
echo "done"

echo "installing openWB packages..."
sudo "${OPENWB_BASE_DIR}"/runs/install_native_display.sh
echo "done installing openWB packages"
