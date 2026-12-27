#!/bin/bash
# s-nomp entrypoint for the local regtest stack.
#
# Based on Zakura v1.11.0 docker/mining/s-nomp-entrypoint.sh. Differences:
#   - POOL_ADDRESS (from MINER_ADDRESS) is required; there is no fallback address
#   - the upstream Mainnet address substitution is removed
#   - adds the regtest share check described in local/README.md
set -euo pipefail

if [ -z "${POOL_ADDRESS:-}" ]; then
    echo "POOL_ADDRESS is required. Set MINER_ADDRESS in local/.env." >&2
    exit 1
fi

/app/docker-entrypoint.sh true

# Upstream mining entrypoint adds the switching section s-nomp expects.
sed -i 's/}$/,"switching":{}}/g' /app/config.json

node <<'NODE'
const fs = require("fs");

const configPath = "/app/pool_configs/zcash.json";
const config = JSON.parse(fs.readFileSync(configPath));
const asicPort = process.env.STRATUM_PORT || "3333";
const cpuPort = process.env.CPU_STRATUM_PORT || "3334";
const minimumDifficulty = 0.000125;

function parseDifficulty(name, fallback) {
    const value = Number(process.env[name] || fallback);
    if (!Number.isFinite(value) || value < minimumDifficulty) {
        throw new Error(name + " must be a number greater than or equal to " + minimumDifficulty);
    }
    return value;
}

config.address = process.env.POOL_ADDRESS;
config.ports = {
    [asicPort]: { tls: false, diff: parseDifficulty("ASIC_DIFFICULTY", "64") },
    [cpuPort]: { tls: false, diff: parseDifficulty("CPU_DIFFICULTY", "0.000125") },
};

fs.writeFileSync(configPath, JSON.stringify(config, null, 2));
NODE

# Regtest share check.
#
# Zakura regtest disables proof of work, and its regtest blocks carry a 36-byte
# Equihash (48, 5) solution. s-nomp only knows the 1344-byte (200, 9) solution,
# so it rejects every regtest share before the block can reach the node.
# With REGTEST_SHARE_CHECK=1 the pool accepts the fixed regtest solution shape
# (compact size 0x24 followed by 36 bytes) and skips Equihash verification,
# which matches the node not checking proof of work on regtest. Difficulty is
# still checked. Never enable this outside local regtest.
#
# The container filesystem survives a restart, so jobManager.js may already be
# patched from the previous start. The check below looks at the current state
# of both share checks and only changes what needs changing:
#   - flag on, stock checks: patch them
#   - flag on, already patched: leave them, so a restart works
#   - flag off, patched from an earlier start: restore the stock checks
#   - flag off, stock checks: leave them
# Anything else stops the pool instead of guessing.
node <<'NODE'
const fs = require("fs");
const path = "/app/node_modules/stratum-pool/lib/jobManager.js";
let src = fs.readFileSync(path, "utf8");

const stock = {
    length: "if (soln.length !== expectedLength) {",
    verify: "if (hashDigest(headerBuffer, new Buffer(soln.slice(solutionSlice), 'hex')) !== true) {",
};
const patched = {
    length: "if (soln.length !== expectedLength && !/^24[0-9a-fA-F]{72}$/.test(soln)) {",
    verify: "if (!/^24[0-9a-fA-F]{72}$/.test(soln) && hashDigest(headerBuffer, new Buffer(soln.slice(solutionSlice), 'hex')) !== true) {",
};

function count(text, needle) {
    return text.split(needle).length - 1;
}

// "stock", "patched", or null when the file is not in exactly one known state.
function stateOf(name) {
    const stockCount = count(src, stock[name]);
    const patchedCount = count(src, patched[name]);
    if (stockCount === 1 && patchedCount === 0) return "stock";
    if (stockCount === 0 && patchedCount === 1) return "patched";
    return null;
}

const lengthState = stateOf("length");
const verifyState = stateOf("verify");
if (lengthState === null || verifyState === null || lengthState !== verifyState) {
    console.error("REGTEST_SHARE_CHECK: expected share checks not found in " + path +
        " (length check: " + (lengthState || "unrecognized") +
        ", Equihash check: " + (verifyState || "unrecognized") + ")");
    process.exit(1);
}

const enabled = process.env.REGTEST_SHARE_CHECK === "1";
if (enabled && lengthState === "stock") {
    src = src.replace(stock.length, patched.length).replace(stock.verify, patched.verify);
    fs.writeFileSync(path, src);
    console.log("REGTEST_SHARE_CHECK enabled: regtest solution shape accepted, Equihash check skipped for it");
} else if (enabled) {
    console.log("REGTEST_SHARE_CHECK enabled: share checks already patched from an earlier start");
} else if (lengthState === "patched") {
    src = src.replace(patched.length, stock.length).replace(patched.verify, stock.verify);
    fs.writeFileSync(path, src);
    console.log("REGTEST_SHARE_CHECK off: restored the stock share checks left by an earlier start");
} else {
    console.log("REGTEST_SHARE_CHECK off: stock share checks in use");
}
NODE

exec node init.js
