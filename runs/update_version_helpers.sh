#!/bin/bash

# The installed systemd boot hook is also the persistent downgrade marker.
VERSION_RESET_DROP_IN="/etc/systemd/system/openwb2.service.d/10-version-reset.conf"

fetchVersionRefs() {
	local baseDir=$1
	local remote=$2
	git -C "$baseDir" fetch --verbose --prune --tags --prune-tags --force "$remote"
}

remoteBranchExists() {
	local baseDir=$1
	local remote=$2
	local branch=$3
	git -C "$baseDir" show-ref --verify --quiet "refs/remotes/$remote/$branch"
}

getUpdateTrack() {
	local branch=$1
	[[ -n $branch ]] || return 1
	VERSION_BRANCH=""
	VERSION_TRAIN=""
	case "$branch" in
	"Release"|"Beta") VERSION_TRAIN="$branch" ;;
	*) VERSION_BRANCH="$branch" ;;
	esac
}

# Resolve once, so validation, confirmation and checkout refer to the same commit.
# The result is returned in VERSION_* variables to avoid parsing display strings.
resolveUpdateVersion() {
	local baseDir=$1 remote=$2 branch=$3 tag=${4:-"*HEAD*"}
	local OPENWB_BASE_DIR="$baseDir"
	getUpdateTrack "$branch" || return 1
	VERSION_TAG=""
	if [[ -n $VERSION_TRAIN ]]; then
		if [[ -z $tag || $tag == "*HEAD*" ]]; then
			tag=$(selectLatestTrainTag "$branch") || return 1
		fi
		tagMatchesTrain "$branch" "$tag" || return 1
		VERSION_REF="refs/tags/$tag"
	else
		remoteBranchExists "$baseDir" "$remote" "$branch" || return 1
		VERSION_REF="refs/remotes/$remote/$branch"
		if [[ $branch == "master" && -n $tag && $tag != "*HEAD*" ]]; then
			VERSION_REF="refs/tags/$tag"
		fi
	fi
	[[ $VERSION_REF != refs/tags/* ]] || VERSION_TAG=${VERSION_REF#refs/tags/}
	VERSION_COMMIT=$(git -C "$baseDir" rev-parse --verify --quiet "$VERSION_REF^{commit}") || return 1
}

# openWB version order: Alpha < Beta < RC < Release < Patch for the same base.
versionTagKey() {
	local tag=$1 stage pattern='^([0-9]+)\.([0-9]+)\.([0-9]+)(-([A-Za-z]+)\.([0-9]+))?$'
	[[ $tag =~ $pattern ]] || return 1
	case ${BASH_REMATCH[5],,} in
	alpha) stage=0 ;;
	beta) stage=1 ;;
	rc) stage=2 ;;
	"") stage=3 ;;
	patch) stage=4 ;;
	*) return 1 ;;
	esac
	local field
	for field in "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}" "$stage" "${BASH_REMATCH[6]:-0}"; do
		# Canonicalize leading zeroes without Bash integer limits or octal notation.
		field=${field#"${field%%[!0]*}"}
		printf '%s ' "${field:-0}"
	done
}

sortVersionKeys() {
	LC_ALL=C sort -s -k1,1nr -k2,2nr -k3,3nr -k4,4nr -k5,5nr "$@"
}

orderedVersionTags() {
	local tag key
	while IFS= read -r tag; do
		key=$(versionTagKey "$tag") || continue
		printf '%s%s\n' "$key" "$tag"
	done | sortVersionKeys | cut -d ' ' -f6-
}

# Only use tags on this exact commit. Different versions on the same commit
# are ambiguous; leave the key empty so the comparison uses committer time.
exactVersionTagKey() {
	local baseDir=$1 commit=$2 tags tag key previous=""
	tags=$(git -C "$baseDir" tag --points-at "$commit") || return 1
	while IFS= read -r tag; do
		key=$(versionTagKey "$tag") || continue
		if [[ -n $previous && $previous != "$key" ]]; then
			return 0
		fi
		previous=$key
	done <<<"$tags"
	printf '%s' "$previous"
}

versionResetBetween() {
	local baseDir=$1 current=$2 currentKey=$3 target=$4 targetTag=$5 targetKey currentTime targetTime
	[[ $current != "$target" ]] || return 1
	if [[ -n $targetTag ]]; then
		targetKey=$(versionTagKey "$targetTag") || targetKey=""
	else
		targetKey=$(exactVersionTagKey "$baseDir" "$target") || return 2
	fi
	if [[ -n $currentKey && -n $targetKey ]]; then
		# Already in descending order means the target is older or the same version.
		printf '%s\n' "$currentKey" "$targetKey" | sortVersionKeys -C
		return $?
	fi
	currentTime=$(git -C "$baseDir" show -s --format=%ct "$current") || return 2
	targetTime=$(git -C "$baseDir" show -s --format=%ct "$target") || return 2
	[[ $currentTime =~ ^[0-9]+$ && $targetTime =~ ^[0-9]+$ ]] || return 2
	((targetTime <= currentTime))
}

versionNeedsReset() {
	local baseDir=$1 target=$2 targetTag=$3 current currentKey
	current=$(git -C "$baseDir" rev-parse --verify HEAD) || return 2
	[[ $current != "$target" ]] || return 1
	currentKey=$(exactVersionTagKey "$baseDir" "$current") || return 2
	versionResetBetween "$baseDir" "$current" "$currentKey" "$target" "$targetTag"
}

buildTargetMetadata() {
	local baseDir=$1 ref=$2 current=$3 currentKey=$4 commit timestamp tag="" status=0 reset=null
	commit=$(git -C "$baseDir" rev-parse --verify --quiet "$ref^{commit}") || return 1
	timestamp=$(git -C "$baseDir" show -s --format=%ct "$commit") || return 1
	[[ $ref != refs/tags/* ]] || tag=${ref#refs/tags/}
	versionResetBetween "$baseDir" "$current" "$currentKey" "$commit" "$tag" || status=$?
	case "$status" in
	0) reset=true ;;
	1) reset=false ;;
	esac
	jq -n -c --arg commit "$commit" --arg tag "$tag" --argjson timestamp "$timestamp" --argjson reset "$reset" \
		'{commit: $commit, tag: $tag, timestamp: $timestamp, reset_required: $reset}'
}

buildVersionMetadata() {
	local baseDir=$1 latestRef=$2 tagsJson=$3 current=$4 currentKey=$5 tag tagRef metadata tags latest order
	latest=$(buildTargetMetadata "$baseDir" "$latestRef" "$current" "$currentKey") || return 1
	tags=$(
		while IFS= read -r tag; do
			tagRef="refs/tags/$tag"
			[[ $tag != '*HEAD*' ]] || tagRef=$latestRef
			metadata=$(buildTargetMetadata "$baseDir" "$tagRef" "$current" "$currentKey") || continue
			jq -n -c --arg tag "$tag" --argjson metadata "$metadata" '{($tag): $metadata}'
		done < <(jq -r 'keys[]' <<<"$tagsJson") | jq -s 'add // {}'
	) || return 1
	order=$(jq -r 'keys[]' <<<"$tags" | orderedVersionTags | jq -Rsc 'split("\n")[:-1]') || return 1
	jq -c --arg current "$current" --argjson tags "$tags" --argjson order "$order" \
		'. + {base_commit: $current, tags: $tags, ordered_tags: $order}' <<<"$latest"
}

setLogicalUpdateBranch() {
	local baseDir=$1
	local train=$2
	case "$train" in
	"Release"|"Beta")
		git -C "$baseDir" config --local openwb.updateBranch "$train"
		;;
	"")
		local configStatus=0
		git -C "$baseDir" config --local --unset-all openwb.updateBranch || configStatus=$?
		if [[ $configStatus -eq 5 ]]; then
			return 0
		fi
		return "$configStatus"
		;;
	*)
		return 1
		;;
	esac
}

validateRestoreGitMetadata() {
	local branch=$1
	local train=$2
	case "$train" in
	"Release"|"Beta"|"") ;;
	*) return 1 ;;
	esac
	if [[ -n $branch && -n $train ]]; then
		return 2
	fi
	return 0
}

applyVersion() {
	local baseDir=$1
	local remote=$2
	local branch=$3
	local targetRef=$4
	local train=$5
	local dryRun=${6:-0}
	local targetCommit

	validateRestoreGitMetadata "$branch" "$train" || return $?
	if [[ -n $branch ]]; then
		remoteBranchExists "$baseDir" "$remote" "$branch" || return 1
	fi
	targetCommit=$(git -C "$baseDir" rev-parse --verify --quiet "$targetRef^{commit}") || return 1
	if [[ $dryRun == "1" ]]; then
		return 0
	elif [[ $dryRun != "0" ]]; then
		return 1
	fi

	if [[ -z $branch ]]; then
		git -C "$baseDir" checkout --detach --force "$targetCommit" || return 1
	else
		# Set tracking separately so a moving remote tip is never checked out.
		git -C "$baseDir" checkout --force -B "$branch" "$targetCommit" || return 1
		git -C "$baseDir" branch --set-upstream-to="refs/remotes/$remote/$branch" "$branch" || return 1
	fi
	git -C "$baseDir" reset --hard "$targetCommit" || return 1
	setLogicalUpdateBranch "$baseDir" "$train"
}

getTrainTagPattern() {
	local branch=$1
	case "$branch" in
	"Release")
		echo '^([2-9]|[1-9][0-9]+)\.[0-9]+\.[0-9]+(-Patch\.[0-9]+)?$'
		;;
	"Beta")
		echo '^([2-9]|[1-9][0-9]+)\.[0-9]+\.[0-9]+(-Patch\.[0-9]+|-Beta\.[0-9]+|-[Rr][Cc]\.[0-9]+)?$'
		;;
	*)
		return 1
		;;
	esac
}

tagMatchesTrain() {
	local branch=$1
	local tag=$2
	local pattern
	pattern=$(getTrainTagPattern "$branch") || return 1
	[[ $tag =~ $pattern ]]
}

selectLatestTrainTag() {
	local branch=$1 pattern tags
	pattern=$(getTrainTagPattern "$branch") || return 1
	tags=$(git -C "$OPENWB_BASE_DIR" tag --list --sort=refname) || return 1
	tags=$(grep -E "$pattern" <<<"$tags" | orderedVersionTags) || return 1
	[[ -n $tags ]] || return 1
	printf '%s\n' "${tags%%$'\n'*}"
}
