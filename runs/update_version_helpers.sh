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
	VERSION_COMMIT=$(git -C "$baseDir" rev-parse --verify --quiet "$VERSION_REF^{commit}") || return 1
}

# Committer time is deliberately used as the indication of forward progress,
# including between unrelated feature branches. Equal dates on different
# commits are not evidence of a newer version and require a reset as well.
versionNeedsReset() {
	local baseDir=$1 target=$2 current currentTime targetTime
	current=$(git -C "$baseDir" rev-parse --verify HEAD) || return 2
	[[ $current != "$target" ]] || return 1
	currentTime=$(git -C "$baseDir" show -s --format=%ct "$current") || return 2
	targetTime=$(git -C "$baseDir" show -s --format=%ct "$target") || return 2
	[[ $currentTime =~ ^[0-9]+$ && $targetTime =~ ^[0-9]+$ ]] || return 2
	((targetTime <= currentTime))
}

buildVersionMetadata() {
	local baseDir=$1 latestRef=$2 tagsJson=$3 tag tagRef hash timestamp tags latestHash latestTimestamp=0
	tags=$(
		while IFS= read -r tag; do
			tagRef="refs/tags/$tag"
			[[ $tag != "*HEAD*" ]] || tagRef="$latestRef"
			hash=$(git -C "$baseDir" rev-parse --verify --quiet "$tagRef^{commit}") || continue
			timestamp=$(git -C "$baseDir" show -s --format=%ct "$hash") || continue
			jq -n -c --arg tag "$tag" --arg commit "$hash" --argjson timestamp "$timestamp" \
				'{($tag): {commit: $commit, timestamp: $timestamp}}'
		done < <(jq -r 'keys[]' <<<"$tagsJson") | jq -s 'add // {}'
	)
	latestHash=$(git -C "$baseDir" rev-parse --verify --quiet "$latestRef^{commit}") || latestHash=""
	if [[ -n $latestHash ]]; then
		latestTimestamp=$(git -C "$baseDir" show -s --format=%ct "$latestHash")
	fi
	jq -n -c --arg commit "$latestHash" --argjson timestamp "$latestTimestamp" \
		--argjson tags "$tags" '{commit: $commit, timestamp: $timestamp, tags: $tags}'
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

latestTagByPattern() {
	local pattern=$1
	git -C "$OPENWB_BASE_DIR" tag --sort=-version:refname | grep -E -m1 "$pattern"
}

extractBaseVersion() {
	local tag=$1
	echo "$tag" | sed -E 's/-Patch\.[0-9]+$//; s/-Beta\.[0-9]+$//; s/-[Rr][Cc]\.[0-9]+$//'
}

highestBaseByPattern() {
	local pattern=$1
	local tag
	tag=$(latestTagByPattern "$pattern") || return 1
	extractBaseVersion "$tag"
}

selectLatestTrainTag() {
	local branch=$1
	local baseVersion
	local basePattern
	local trainPattern
	trainPattern=$(getTrainTagPattern "$branch") || return 1
	baseVersion=$(highestBaseByPattern "$trainPattern") || return 1
	basePattern=${baseVersion//./\\.}

	case "$branch" in
	"Release")
		latestTagByPattern "^${basePattern}-Patch\\.[0-9]+$" ||
			latestTagByPattern "^${basePattern}$"
		;;
	"Beta")
		latestTagByPattern "^${basePattern}-Patch\\.[0-9]+$" ||
			latestTagByPattern "^${basePattern}$" ||
			latestTagByPattern "^${basePattern}-[Rr][Cc]\\.[0-9]+$" ||
			latestTagByPattern "^${basePattern}-Beta\\.[0-9]+$"
		;;
	*)
		return 1
		;;
	esac
}
