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
# Before each start, wait for a successful Zakura getblockchaininfo call.
# Afterwards, restart the pool if its stratum ports stop accepting connections
# while Zakura is synced. While the node is syncing, s-nomp waits without being
# restarted. Repeated watchdog restarts back off up to five minutes.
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
  esac
}

RPC_HOST=${ZEBRA_HOST:-127.0.0.1}
RPC_PORT=${ZEBRA_RPC_PORT:-18232}
WATCH_INTERVAL=${SNOMP_WATCHDOG_INTERVAL:-10}
STARTUP_GRACE=${SNOMP_STARTUP_GRACE:-240}
RUNTIME_GRACE=${SNOMP_RUNTIME_GRACE:-120}
RETRY_DELAY=${SNOMP_RETRY_DELAY:-10}
STABLE_TIME=${SNOMP_STABLE_TIME:-300}

retry_at=0
backoff=0
waiting=0
last_wait_log=0
last_check=0
down_time=0
port_seen=0
healthy_since=""
previous_state=""

# Node 10 compatible. Prints ready, healthy, synced, syncing, or down.
pool_probe() {
  node -e '
var http = require("http");
var net = require("net");
var fs = require("fs");

function finish(value) {
  fs.writeSync(1, value + "\n");
  process.exit(0);
}
setTimeout(function () { finish("down"); }, 12000);

function rpc(method, params, callback) {
  var body = JSON.stringify({jsonrpc: "2.0", id: 1, method: method, params: params});
  var ended = false;
  function end(error, data, status) {
    if (ended) return;
    ended = true;
    clearTimeout(timer);
    callback(error, data, status);
  }
  var req = http.request({
    host: process.env.ZEBRA_HOST || "127.0.0.1",
    port: process.env.ZEBRA_RPC_PORT || 18232,
    path: "/",
    method: "POST",
    agent: false,
    headers: {"Content-Type": "application/json", "Content-Length": Buffer.byteLength(body)}
  }, function (res) {
    var chunks = [];
    res.on("data", function (chunk) { chunks.push(chunk); });
    res.on("error", function (error) { end(error); });
    res.on("end", function () {
      try {
        end(null, JSON.parse(Buffer.concat(chunks).toString()), res.statusCode);
      } catch (error) {
        end(error);
      }
    });
  });
  var timer = setTimeout(function () {
    end(new Error("timeout"));
    req.abort();
  }, 3000);
  req.on("error", function (error) { end(error); });
  req.end(body);
}

function checkNode() {
  rpc("getblockchaininfo", [], function (error, data, status) {
    if (error || status !== 200 || !data || data.error || !data.result ||
        typeof data.result !== "object" || typeof data.result.blocks !== "number") {
      finish("down");
      return;
    }
    if (process.argv[1] === "start") {
      finish("ready");
      return;
    }
    if (data.result.initialblockdownload === true) {
      finish("syncing");
      return;
    }
    // Zakura reports sync status through getblocktemplate. This is the same
    // check s-nomp uses: error -10 means the node is still downloading blocks.
    rpc("getblocktemplate", [{capabilities: ["coinbasetxn", "coinbase/append"]}], function (err, template, code) {
      if (err || !template) {
        finish("down");
      } else if (template.error && template.error.code === -10) {
        finish("syncing");
      } else if (!template.error && code === 200 && template.result) {
        finish("synced");
      } else {
        finish("down");
      }
    });
  });
}

function connect(host, port, callback) {
  var socket = new net.Socket();
  var ended = false;
  function end(ok) {
    if (ended) return;
    ended = true;
    socket.destroy();
    callback(ok);
  }
  socket.setTimeout(1500);
  socket.on("connect", function () { end(true); });
  socket.on("error", function () { end(false); });
  socket.on("timeout", function () { end(false); });
  socket.connect(parseInt(port, 10), host);
}

if (process.argv[1] === "start") {
  checkNode();
} else {
  var ports = [process.env.STRATUM_PORT || "3333", process.env.CPU_STRATUM_PORT || "3334"];
  var index = 0;
  (function next() {
    if (index === ports.length) {
      finish("healthy");
      return;
    }
    var port = ports[index++];
    connect("127.0.0.1", port, function (ok) {
      if (ok) {
        next();
      } else {
        connect("::1", port, function (ok6) {
          if (ok6) next();
          else checkNode();
        });
      }
    });
  })();
}
' "$1"
}

reset_backoff() {
  retry_at=0
  backoff=0
}

watchdog() {
  local now=${SECONDS}
  local elapsed state grace limit delay
  [ $((now - last_check)) -ge "${WATCH_INTERVAL}" ] || return 0
  elapsed=$((now - last_check))
  last_check=${now}
  state=$(pool_probe watch 2>/dev/null || true)
  case "${state}" in
    healthy)
      if [ "${port_seen}" -eq 0 ]; then
        echo "s-nomp stratum ports are accepting connections"
      fi
      port_seen=1
      down_time=0
      [ -n "${healthy_since}" ] || healthy_since=${now}
      if [ $((now - healthy_since)) -ge "${STABLE_TIME}" ]; then
        backoff=0
      fi
      ;;
    synced)
      healthy_since=""
      if [ "${previous_state}" = "synced" ] || [ -z "${previous_state}" ]; then
        down_time=$((down_time + elapsed))
      fi
      if [ "${port_seen}" -eq 1 ]; then
        grace=${RUNTIME_GRACE}
      else
        grace=${STARTUP_GRACE}
      fi
      if [ "${down_time}" -ge "${grace}" ]; then
        stop_pool
        if [ "${backoff}" -eq 0 ]; then
          delay=${RETRY_DELAY}
        else
          delay=$((backoff * 2))
        fi
        limit=$((RETRY_DELAY * 30))
        [ "${delay}" -le "${limit}" ] || delay=${limit}
        backoff=${delay}
        retry_at=$((SECONDS + delay))
        echo "Watchdog: Zakura is synced but s-nomp stratum is not accepting connections; restarting s-nomp in ${delay}s"
      elif [ "${previous_state}" != "synced" ]; then
        echo "Watchdog: s-nomp stratum is not accepting connections; waiting up to ${grace}s"
      fi
      ;;
    syncing)
      healthy_since=""
      down_time=0
      if [ "${previous_state}" != "syncing" ]; then
        echo "Zakura is still syncing; s-nomp waits before opening stratum"
      fi
      ;;
    *)
      healthy_since=""
      if [ "${previous_state}" != "down" ]; then
        echo "Watchdog: s-nomp stratum is not accepting connections and Zakura is not ready for mining; pausing watchdog"
      fi
      ;;
  esac
  previous_state=${state:-down}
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
    waiting=0
    reset_backoff
    sleep 2
    continue
  fi

  if [ -n "${child}" ] && kill -0 "${child}" 2>/dev/null; then
    if [ "${addr}" = "${seen}" ] && [ "${mode}" = "${seen_mode}" ]; then
      watchdog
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
    reset_backoff
  elif [ -n "${child}" ]; then
    echo "s-nomp exited; restarting in 5s"
    wait "${child}" 2>/dev/null || true
    child=""
    sleep 5
    continue
  fi

  if [ -n "${seen}" ] && { [ "${addr}" != "${seen}" ] || [ "${mode}" != "${seen_mode}" ]; }; then
    # The operator changed settings while the supervisor waited to restart.
    reset_backoff
    seen="${addr}"
    seen_mode="${mode}"
  fi

  if [ "${SECONDS}" -lt "${retry_at}" ]; then
    sleep 2
    continue
  fi

  if [ "$(pool_probe start 2>/dev/null || true)" != "ready" ]; then
    if [ "${waiting}" -eq 0 ] || [ $((SECONDS - last_wait_log)) -ge 30 ]; then
      echo "Waiting for Zakura RPC at ${RPC_HOST}:${RPC_PORT} before starting s-nomp"
      waiting=1
      last_wait_log=${SECONDS}
    fi
    sleep 2
    continue
  fi

  # The operator may have changed the settings during the RPC check.
  if [ "$(read_address || true)" != "${addr}" ] || [ "$(read_storage_mode)" != "${mode}" ]; then
    continue
  fi

  if [ "${waiting}" -eq 1 ]; then
    echo "Zakura RPC is answering"
    waiting=0
  fi
  echo "Starting s-nomp"

  export POOL_ADDRESS="${addr}"
  /bin/bash /app/s-nomp-entrypoint.sh &
  child=$!
  seen="${addr}"
  seen_mode="${mode}"
  last_check=${SECONDS}
  down_time=0
  port_seen=0
  healthy_since=""
  previous_state=""
  sleep 2
done
