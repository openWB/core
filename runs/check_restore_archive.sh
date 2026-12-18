#!/bin/bash
# Binding rules for the content of a restore archive.
# Only regular files and directories are allowed, no absolute paths and no ".." path components.
#
# Usage: check_restore_archive.sh <archive>
# Exit status 0: archive is allowed.
# Exit status 1: archive is rejected; stdout contains the message for the user, stderr the details.
#
# This script needs no special permissions and is used by the upload (early feedback) and by
# prepare_restore.sh (binding check of the private copy right before extraction).

archive_file="$1"

if [[ ! -f $archive_file ]]; then
	echo "Das Archiv wurde nicht gefunden!"
	exit 1
fi

# GNU tar escapes control characters (e.g. line breaks) in file names, so one line is one archive member.
# The first character of the verbose listing is the member type: "-" file, "d" directory,
# "l" symlink, "h" hardlink, "p" FIFO, "c"/"b" device.
if ! listing=$(tar --list --verbose --file="$archive_file"); then
	echo "Das Archiv konnte nicht gelesen werden oder ist beschädigt!"
	exit 1
fi
offending=$(grep -v '^[-d]' <<<"$listing")
if [[ -n $offending ]]; then
	echo "rejected archive members (only regular files and directories are allowed):" >&2
	echo "$offending" >&2
	echo "Sicherheitsprüfung fehlgeschlagen: Das Archiv enthält Links oder Spezialdateien!"
	exit 1
fi

# The archive was already read successfully above, so no separate error handling is necessary here.
# For the binding check in prepare_restore.sh the archive is a private copy that cannot be changed meanwhile.
listing=$(tar --list --file="$archive_file")
offending=$(grep -E -e '^/' -e '(^|/)\.\.(/|$)' <<<"$listing")
if [[ -n $offending ]]; then
	echo "rejected archive members (absolute paths and '..' are not allowed):" >&2
	echo "$offending" >&2
	echo "Sicherheitsprüfung fehlgeschlagen: Das Archiv enthält ungültige Pfade!"
	exit 1
fi
exit 0
