#!/usr/bin/env bash
# Start StepMania Studio directly from WSL.
set -euo pipefail

script=$(realpath -- "${BASH_SOURCE[0]}")
manager=${script%/*}

# A copy delivered by Check update must use the original launcher's current.json.
if [[ ${manager%/*} == */versions && -f "$manager/../../launcher.py" ]]; then
    manager=${manager%/versions/*}
elif [[ ! -f "$manager/launcher.py" && -f "$manager/VideoManager/launcher.py" ]]; then
    manager="$manager/VideoManager"
fi

if [[ ! -f "$manager/launcher.py" ]]; then
    printf 'Cannot find %s/launcher.py. Place this script beside Start-Video-Manager.cmd.\n' "$manager" >&2
    exit 1
fi
if ! command -v python3 >/dev/null; then
    echo 'Install Python 3.10 or later in WSL to run StepMania Studio.' >&2
    exit 1
fi

# Keep the caller's working directory for relative --game and --cache paths.
for arg in "$@"; do
    case "$arg" in
        --game|--game=*|-h|--help) exec python3 -B "$manager/launcher.py" "$@" ;;
    esac
done

# Windows Extract All sometimes puts an extra directory above VideoManager.
for game in "$manager/.." "$manager/../.."; do
    if [[ -d "$game/Songs" || -d "$game/Songs 2" ]]; then
        exec python3 -B "$manager/launcher.py" --game "$game" "$@"
    fi
done

printf 'Cannot find Songs or Songs 2 above %s. Use --game "/path/to/StepMania".\n' "$manager" >&2
exit 1
