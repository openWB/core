#!/bin/bash
# Install the precompiled alpha display on the supported Trixie platforms.
set -euo pipefail

SUPPORTED_ARCH=("arm64" "amd64")
PACKAGE_VERSION='0.1.0~alpha8.20261209'
DEB_PACKAGE_NAME="openwb-native-display"
PACKAGE_BASE_NAME="${DEB_PACKAGE_NAME}_${PACKAGE_VERSION}"
PACKAGE_BASE_URL="https://openwb.de/uploads/display"
declare -A PACKAGE_SHA256_MAP
PACKAGE_SHA256_MAP["arm64"]='67df607ac1d5045715c08b9f22aa08e1c7a7e9f00da2bb062797732924d861b9'
PACKAGE_SHA256_MAP["amd64"]='9442e43b13b30a415b134db4ff495202bd7cb024a70211dbf48c313a28ccd4a5'

unsupported() {
	echo "$1"
	exit 0
}

if (( EUID != 0 )); then
	echo 'Run the display installer as root.' >&2
	exit 1
fi

# Load OS release information and determine architecture.
. /etc/os-release
OS_CODENAME="${VERSION_CODENAME:-}"
OS_ARCH=$(dpkg --print-architecture)
if [[ ${OS_CODENAME} != trixie || ! " ${SUPPORTED_ARCH[*]} " =~ ${OS_ARCH} ]]; then
	unsupported "Native alpha display: no package selected for this OS/architecture: ${OS_CODENAME} / ${OS_ARCH}"
fi
DEB_FILE_NAME="${PACKAGE_BASE_NAME}_${OS_ARCH}.deb"
PACKAGE_URL="${PACKAGE_BASE_URL}/${DEB_FILE_NAME}"
PACKAGE_SHA256="${PACKAGE_SHA256_MAP[${OS_ARCH}]}"

# Install the native display package if it is not already installed with the correct version.
if [[ $(dpkg-query -W -f='${db:Status-Status} ${Version}' "${DEB_PACKAGE_NAME}" 2>/dev/null || true) != "installed ${PACKAGE_VERSION}" ]]; then
	APT_CACHE_DIR="/var/cache/apt/archives"
	package_file="${APT_CACHE_DIR}/${DEB_FILE_NAME}"
	partial_file="${APT_CACHE_DIR}/partial/${DEB_FILE_NAME}"

	cleanup() {
		rm -f -- "${partial_file}" "${package_file}"
	}

	trap cleanup EXIT
	install -d /var/cache/apt/archives/partial
	if [[ ! -f ${package_file} ]]; then
		echo "download package from '${PACKAGE_URL}' into '${partial_file}'"
		curl --fail --location --proto '=https' --proto-redir '=https' \
			--connect-timeout 15 --max-time 300 --retry 2 \
			--output "${partial_file}" "${PACKAGE_URL}"
		echo "Prüfsumme: $(sha256sum "${partial_file}")"
		echo "verifying sha256 checksum for '${partial_file}'"
		printf '%s  %s\n' "${PACKAGE_SHA256}" "${partial_file}" | sha256sum --check
		echo "moving '${partial_file}' to '${package_file}'"
		mv "${partial_file}" "${package_file}"
	fi
	echo "verifying sha256 checksum for '${package_file}'"
	printf '%s  %s\n' "${PACKAGE_SHA256}" "${package_file}" | sha256sum --check
	echo "verifying package fields for '${package_file}'"
	test "$(dpkg-deb --field "${package_file}" Package)" = "${DEB_PACKAGE_NAME}"
	test "$(dpkg-deb --field "${package_file}" Architecture)" = "${OS_ARCH}"
	test "$(dpkg-deb --field "${package_file}" Version)" = "${PACKAGE_VERSION}"

	echo "installing package '${package_file}'"
	DEBIAN_FRONTEND=noninteractive apt-get -q -y --no-remove install --no-install-recommends "${package_file}"
fi
