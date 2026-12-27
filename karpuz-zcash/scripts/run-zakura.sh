#!/bin/bash
# Start the Zakura node only after the operator has saved a payout address,
# and restart it when that address changes.
#
# The address comes from /data/payout-address, written by the portal. There is
# no default address. Until a valid transparent mainnet address is saved, the
# node does not run.
set -u

FILE=/data/payout-address
child=""
seen=""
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

echo "Zakura supervisor waiting for a payout address"

while true; do
  addr=$(read_address || true)

  if [ -z "${addr}" ] || ! valid_address "${addr}"; then
    if [ -n "${child}" ]; then
      echo "Payout address removed or not valid; stopping Zakura"
      stop_node
    elif [ -n "${addr}" ] && [ "${addr}" != "${warned}" ]; then
      echo "Saved payout address is not a transparent mainnet address; Zakura stays stopped"
      warned="${addr}"
    fi
    seen=""
    sleep 2
    continue
  fi

  if [ -n "${child}" ] && kill -0 "${child}" 2>/dev/null; then
    if [ "${addr}" = "${seen}" ]; then
      sleep 2
      continue
    fi
    echo "Payout address changed; restarting Zakura"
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

  export ZAKURA_MINING__MINER_ADDRESS="${addr}"
  /usr/local/bin/entrypoint.sh zakurad &
  child=$!
  seen="${addr}"
  sleep 2
done
