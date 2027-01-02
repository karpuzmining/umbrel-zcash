#!/bin/bash
# Start the Zakura node only after the operator has saved a payout address,
# and restart it when that address or the storage mode changes.
#
# The address comes from /data/payout-address, written by the portal. There is
# no default address. Until a valid transparent mainnet address is saved, the
# node does not run.
#
# Storage mode comes from /data/storage-mode: "archive" (full history, the
# default) or "pruned". The last mode this supervisor started with is written
# to /data/storage-applied. Switching a pruned database back to archive wipes
# the chain cache, because Zakura cannot reopen a pruned database as archive.
set -u

FILE=/data/payout-address
MODE_FILE=/data/storage-mode
APPLIED_FILE=/data/storage-applied
CACHE_DIR=/home/zebra/.cache/zakura
child=""
seen=""
seen_mode=""
warned=""

stop_node() {
  if [ -n "${child}" ]; then
    kill -TERM "${child}" 2>/dev/null || true
    i=0
    while kill -0 "${child}" 2>/dev/null && [ "${i}" -lt 110 ]; do
      i=$((i + 1))
      sleep 1
    done
    kill -KILL "${child}" 2>/dev/null || true
    wait "${child}" 2>/dev/null || true
  fi
  child=""
}

trap 'stop_node; exit 0' TERM INT

read_address() {
  if [ -s "${FILE}" ]; then
    tr -d '[:space:]' < "${FILE}"
  fi
}

# Transparent mainnet addresses only: t1 or t3, 35 base58 characters.
valid_address() {
  [[ "$1" =~ ^t[13][1-9A-HJ-NP-Za-km-z]{33}$ ]]
}

read_mode_file() {
  local path="$1"
  local fallback="$2"
  local text=""
  if [ -s "${path}" ]; then
    text=$(tr -d '[:space:]' < "${path}" | tr '[:upper:]' '[:lower:]')
  fi
  case "${text}" in
    pruned) echo pruned ;;
    archive|full) echo archive ;;
    *) echo "${fallback}" ;;
  esac
}

read_storage_mode() {
  read_mode_file "${MODE_FILE}" archive
}

read_applied_mode() {
  read_mode_file "${APPLIED_FILE}" ""
}

write_applied_mode() {
  printf '%s\n' "$1" > "${APPLIED_FILE}.tmp"
  mv "${APPLIED_FILE}.tmp" "${APPLIED_FILE}"
}

wipe_chain_state() {
  echo "Wiping Zakura chain state so the node can start in archive mode"
  mkdir -p "${CACHE_DIR}"
  # Keep the mount point. Remove database files, leftover snapshot downloads,
  # and any other cache contents from the previous mode.
  find "${CACHE_DIR}" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
}

echo "Zakura supervisor waiting for a payout address"

while true; do
  addr=$(read_address || true)
  mode=$(read_storage_mode)

  if [ -z "${addr}" ] || ! valid_address "${addr}"; then
    if [ -n "${child}" ]; then
      echo "Payout address removed or not valid; stopping Zakura"
      stop_node
    elif [ -n "${addr}" ] && [ "${addr}" != "${warned}" ]; then
      echo "Saved payout address is not a transparent mainnet address; Zakura stays stopped"
      warned="${addr}"
    fi
    seen=""
    seen_mode=""
    sleep 2
    continue
  fi

  if [ -n "${child}" ] && kill -0 "${child}" 2>/dev/null; then
    if [ "${addr}" = "${seen}" ] && [ "${mode}" = "${seen_mode}" ]; then
      sleep 2
      continue
    fi
    if [ "${addr}" != "${seen}" ]; then
      echo "Payout address changed; restarting Zakura"
    fi
    if [ "${mode}" != "${seen_mode}" ]; then
      echo "Storage mode changed to ${mode}; restarting Zakura"
    fi
    stop_node
  elif [ -n "${child}" ]; then
    echo "Zakura exited; restarting in 5s"
    wait "${child}" 2>/dev/null || true
    child=""
    sleep 5
    continue
  else
    echo "Starting Zakura"
  fi

  applied=$(read_applied_mode)
  if [ "${mode}" = "archive" ] && [ "${applied}" = "pruned" ]; then
    wipe_chain_state
  fi

  export ZAKURA_MINING__MINER_ADDRESS="${addr}"
  export ZAKURA_STATE__STORAGE_MODE="${mode}"
  /usr/local/bin/entrypoint.sh zakurad &
  child=$!
  seen="${addr}"
  seen_mode="${mode}"
  write_applied_mode "${mode}"
  sleep 2
done
