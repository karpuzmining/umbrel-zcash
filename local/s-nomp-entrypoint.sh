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
if [ "${REGTEST_SHARE_CHECK:-0}" = "1" ]; then
    node <<'NODE'
const fs = require("fs");
const path = "/app/node_modules/stratum-pool/lib/jobManager.js";
let src = fs.readFileSync(path, "utf8");

const lengthCheck = "if (soln.length !== expectedLength) {";
const verifyCheck = "if (hashDigest(headerBuffer, new Buffer(soln.slice(solutionSlice), 'hex')) !== true) {";
if (!src.includes(lengthCheck) || !src.includes(verifyCheck)) {
    console.error("REGTEST_SHARE_CHECK: expected share checks not found in " + path);
    process.exit(1);
}
src = src.replace(lengthCheck, "if (soln.length !== expectedLength && !/^24[0-9a-fA-F]{72}$/.test(soln)) {");
src = src.replace(verifyCheck, "if (!/^24[0-9a-fA-F]{72}$/.test(soln) && hashDigest(headerBuffer, new Buffer(soln.slice(solutionSlice), 'hex')) !== true) {");
fs.writeFileSync(path, src);
console.log("REGTEST_SHARE_CHECK enabled: regtest solution shape accepted, Equihash check skipped for it");
NODE
fi

exec node init.js
