#!/bin/bash
# Start s-nomp only after the operator has saved a payout address, and restart
# it when that address or the node storage mode changes.
#
# The address comes from /data/payout-address, written by the portal. There is
# no default address. The upstream s-nomp entrypoint has fallback addresses;
# POOL_ADDRESS is always set here, and local/s-nomp-entrypoint.sh refuses to
# start without it.
#
# Storage mode comes from /data/storage-mode. A change restarts the pool so it
# does not keep handing out work from a node that is stopping, wiping, or
# resyncing. s-nomp itself still waits until Zakura reports that it is synced
# before it serves jobs.
set -u

FILE=/data/payout-address
MODE_FILE=/data/storage-mode
child=""
seen=""
seen_mode=""
warned=""

stop_pool() {
  if [ -n "${child}" ]; then
    kill -TERM "${child}" 2>/dev/null || true
    i=0
    while kill -0 "${child}" 2>/dev/null && [ "${i}" -lt 25 ]; do
      i=$((i + 1))
      sleep 1
    done
    kill -KILL "${child}" 2>/dev/null || true
    wait "${child}" 2>/dev/null || true
  fi
  child=""
}

trap 'stop_pool; exit 0' TERM INT

read_address() {
  if [ -s "${FILE}" ]; then
    tr -d '[:space:]' < "${FILE}"
  fi
}

valid_address() {
  [[ "$1" =~ ^t[13][1-9A-HJ-NP-Za-km-z]{33}$ ]]
}

read_storage_mode() {
  local text=""
  if [ -s "${MODE_FILE}" ]; then
    text=$(tr -d '[:space:]' < "${MODE_FILE}" | tr '[:upper:]' '[:lower:]')
  fi
  case "${text}" in
    pruned) echo pruned ;;
    *) echo archive ;;
  esac
}

echo "s-nomp supervisor waiting for a payout address"

while true; do
  addr=$(read_address || true)
  mode=$(read_storage_mode)

  if [ -z "${addr}" ] || ! valid_address "${addr}"; then
    if [ -n "${child}" ]; then
      echo "Payout address removed or not valid; stopping s-nomp"
      stop_pool
    elif [ -n "${addr}" ] && [ "${addr}" != "${warned}" ]; then
      echo "Saved payout address is not a transparent mainnet address; s-nomp stays stopped"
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
      echo "Payout address changed; restarting s-nomp"
    fi
    if [ "${mode}" != "${seen_mode}" ]; then
      echo "Storage mode changed; restarting s-nomp"
    fi
    stop_pool
  elif [ -n "${child}" ]; then
    echo "s-nomp exited; restarting in 5s"
    wait "${child}" 2>/dev/null || true
    child=""
    sleep 5
    continue
  else
    echo "Starting s-nomp"
  fi

  export POOL_ADDRESS="${addr}"
  /bin/bash /app/s-nomp-entrypoint.sh &
  child=$!
  seen="${addr}"
  seen_mode="${mode}"
  sleep 2
done
