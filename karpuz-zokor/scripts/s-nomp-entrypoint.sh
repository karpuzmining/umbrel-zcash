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

# Sync progress guard.
#
# While the node reports that it is still syncing, s-nomp logs download
# progress with getblockchaininfo and getpeerinfo. It sorts the peer list by
# startingheight and reads [0].startingheight. When the node has no peers, for
# example at height 0 before it finds any, the list is empty, [0] is undefined,
# and the pool worker dies with:
#   TypeError: Cannot read property 'startingheight' of undefined
# The master respawns the worker 2 seconds later, and it dies again.
#
# This replaces only that progress logging. With no peers, or no usable peer
# height, it logs that the pool is waiting and returns. The check that decides
# whether the node is synced is not changed, so the pool still starts only
# after the node stops reporting that it is syncing. Share checks are not
# touched.
#
# Like the regtest patch, this runs again on a container restart, so it looks
# at the current state of pool.js and only changes what needs changing.
node <<'NODE'
const fs = require("fs");
const path = "/app/node_modules/stratum-pool/lib/pool.js";
let src = fs.readFileSync(path, "utf8");

const stock = `        var generateProgress = function () {
            var cmd = options.coin.hasGetInfo ? 'getinfo' : 'getblockchaininfo';
            _this.daemon.cmd(cmd, [], function (results) {
                var blockCount = results.sort(function (a, b) {
                    return b.response.blocks - a.response.blocks;
                })[0].response.blocks;

                //get list of peers and their highest block height to compare to ours
                _this.daemon.cmd('getpeerinfo', [], function (results) {

                    var peers = results[0].response;
                    var totalBlocks = peers.sort(function (a, b) {
                        return b.startingheight - a.startingheight;
                    })[0].startingheight;

                    var percent = (blockCount / totalBlocks * 100).toFixed(2);
                    emitWarningLog('Downloaded ' + percent + '% of blockchain from ' + peers.length + ' peers');
                });

            });
        };
`;

const guarded = `        var generateProgress = function () {
            // karpuz sync progress guard: progress logging only, no sync or share decision
            var cmd = options.coin.hasGetInfo ? 'getinfo' : 'getblockchaininfo';
            _this.daemon.cmd(cmd, [], function (results) {
                var heights = (results || []).map(function (r) {
                    return r && r.response ? r.response.blocks : undefined;
                }).filter(function (h) {
                    return typeof h === 'number' && isFinite(h);
                });
                if (!heights.length) {
                    emitWarningLog('Node block height is not available yet; pool waits until the node is synced');
                    return;
                }
                var blockCount = Math.max.apply(null, heights);

                //get list of peers and their highest block height to compare to ours
                _this.daemon.cmd('getpeerinfo', [], function (results) {
                    var peers = results && results[0] && Array.isArray(results[0].response) ? results[0].response : [];
                    var peerHeights = peers.map(function (p) {
                        return p ? p.startingheight : undefined;
                    }).filter(function (h) {
                        return typeof h === 'number' && isFinite(h) && h > 0;
                    });
                    if (!peerHeights.length) {
                        emitWarningLog('Node is at height ' + blockCount + ' and reports no peer height yet (' + peers.length + ' peers); pool waits until the node is synced');
                        return;
                    }
                    var totalBlocks = Math.max.apply(null, peerHeights);

                    var percent = (blockCount / totalBlocks * 100).toFixed(2);
                    emitWarningLog('Downloaded ' + percent + '% of blockchain from ' + peers.length + ' peers');
                });

            });
        };
`;

function count(text, needle) {
    return text.split(needle).length - 1;
}

const stockCount = count(src, stock);
const guardedCount = count(src, guarded);
const markerCount = count(src, "karpuz sync progress guard");

if (stockCount === 1 && guardedCount === 0 && markerCount === 0) {
    fs.writeFileSync(path, src.replace(stock, guarded));
    console.log("Sync progress guard applied: pool waits without crashing when the node has no peers");
} else if (stockCount === 0 && guardedCount === 1 && markerCount === 1) {
    console.log("Sync progress guard already applied from an earlier start");
} else {
    console.error("Sync progress guard: expected progress logging not found in " + path +
        " (stock: " + stockCount + ", guarded: " + guardedCount + ")");
    process.exit(1);
}
NODE

# Best share recorder.
#
# s-nomp computes the difficulty each submitted share actually reached
# (shareDiff in stratum-pool jobManager.js) and compares it with the
# difficulty assigned to the miner, but it only stores the assigned
# difficulty (shareData.difficulty) in Redis. The best share is the highest
# shareDiff of an accepted share, in the same units as the assigned share
# difficulty (64 on the ASIC port).
#
# This adds a listener on the pool's own "share" event in pool.js, next to
# the one that submits found blocks. It records accepted shares only and
# keeps the best value overall and per worker in BEST_SHARE_FILE, which the
# portal reads. The file lives in a directory mounted from the app data, so
# the best share survives container restarts and updates. Recording never
# changes share validation, and a recording error is logged, not thrown.
#
# Like the other patches, this runs again on a container restart, so it
# looks at the current state of pool.js and only changes what needs changing.
node <<'NODE'
const fs = require("fs");
const path = "/app/node_modules/stratum-pool/lib/pool.js";
let src = fs.readFileSync(path, "utf8");

const anchor = [
    "        }).on('share', function (shareData, blockHex) {",
    "            //console.log('share :', isValidShare, isValidBlock, shareData)",
    "            var isValidShare = !shareData.error;",
    "            var isValidBlock = !!blockHex;",
    ""
].join("\n");

const recorder = [
    "        }).on('share', function (shareData, blockHex) {",
    "            // zokor best share recorder: records accepted shares only, changes no share decision",
    "            try {",
    "                var zokorBestFile = process.env.BEST_SHARE_FILE || '';",
    "                var zokorDiff = shareData && !shareData.error ? parseFloat(shareData.shareDiff) : NaN;",
    "                if (zokorBestFile && isFinite(zokorDiff) && zokorDiff > 0) {",
    "                    var zokorFs = require('fs');",
    "                    var zokorLock = zokorBestFile + '.lock';",
    "                    var zokorLocked = false;",
    "                    for (var zokorTry = 0; zokorTry < 100 && !zokorLocked; zokorTry++) {",
    "                        try {",
    "                            zokorFs.mkdirSync(zokorLock);",
    "                            zokorLocked = true;",
    "                        } catch (lockErr) {",
    "                            if (lockErr.code !== 'EEXIST') throw lockErr;",
    "                            try {",
    "                                // Drop a lock left behind by a process that died while holding it.",
    "                                if (Date.now() - zokorFs.statSync(zokorLock).mtimeMs > 30000) zokorFs.rmdirSync(zokorLock);",
    "                            } catch (staleErr) {}",
    "                            var zokorWaitUntil = Date.now() + 5;",
    "                            while (Date.now() < zokorWaitUntil) {}",
    "                        }",
    "                    }",
    "                    if (!zokorLocked) throw new Error('could not lock ' + zokorLock);",
    "                    try {",
    "                        var zokorState = {version: 1, best: null, workers: {}};",
    "                        try {",
    "                            var zokorRead = JSON.parse(zokorFs.readFileSync(zokorBestFile, 'utf8'));",
    "                            if (zokorRead && typeof zokorRead === 'object') {",
    "                                if (zokorRead.best && isFinite(zokorRead.best.difficulty)) zokorState.best = zokorRead.best;",
    "                                if (zokorRead.workers && typeof zokorRead.workers === 'object') zokorState.workers = zokorRead.workers;",
    "                            }",
    "                        } catch (readErr) {}",
    "                        var zokorNow = Math.floor(Date.now() / 1000);",
    "                        var zokorWorker = String(shareData.worker || '');",
    "                        var zokorChanged = false;",
    "                        if (!zokorState.best || zokorDiff > zokorState.best.difficulty) {",
    "                            zokorState.best = {difficulty: zokorDiff, worker: zokorWorker, time: zokorNow};",
    "                            zokorChanged = true;",
    "                        }",
    "                        var zokorPrev = Object.prototype.hasOwnProperty.call(zokorState.workers, zokorWorker) ? zokorState.workers[zokorWorker] : null;",
    "                        if (zokorWorker && (!zokorPrev || !(zokorPrev.difficulty >= zokorDiff))) {",
    "                            zokorState.workers[zokorWorker] = {difficulty: zokorDiff, time: zokorNow};",
    "                            zokorChanged = true;",
    "                        }",
    "                        if (zokorChanged) {",
    "                            var zokorTmp = zokorBestFile + '.tmp.' + process.pid;",
    "                            zokorFs.writeFileSync(zokorTmp, JSON.stringify(zokorState));",
    "                            zokorFs.renameSync(zokorTmp, zokorBestFile);",
    "                        }",
    "                    } finally {",
    "                        try { zokorFs.rmdirSync(zokorLock); } catch (unlockErr) {}",
    "                    }",
    "                }",
    "            } catch (zokorErr) {",
    "                console.log('Best share recorder: ' + (zokorErr && zokorErr.message ? zokorErr.message : zokorErr));",
    "            }",
    "            //console.log('share :', isValidShare, isValidBlock, shareData)",
    "            var isValidShare = !shareData.error;",
    "            var isValidBlock = !!blockHex;",
    ""
].join("\n");

function count(text, needle) {
    return text.split(needle).length - 1;
}

const anchorCount = count(src, anchor);
const recorderCount = count(src, recorder);
const markerCount = count(src, "zokor best share recorder");

if (anchorCount === 1 && recorderCount === 0 && markerCount === 0) {
    fs.writeFileSync(path, src.replace(anchor, recorder));
    console.log("Best share recorder applied: accepted shares update " + (process.env.BEST_SHARE_FILE || "(BEST_SHARE_FILE not set, recording off)"));
} else if (anchorCount === 0 && recorderCount === 1 && markerCount === 1) {
    console.log("Best share recorder already applied from an earlier start");
} else {
    console.error("Best share recorder: expected share handler not found in " + path +
        " (stock: " + anchorCount + ", patched: " + recorderCount + ")");
    process.exit(1);
}
NODE

# Worker totals recorder.
#
# s-nomp increments the pool's accepted and rejected share totals in
# libs/shareProcessor.js. This adds a counter there, so each worker's totals
# count the same shares, including block shares the node later rejects.
# Totals are kept next to BEST_SHARE_FILE in worker-totals.json, with a
# backup copy, and the portal reads them. They start when this recorder first
# runs. Recording never changes share validation, and a recording error is
# logged, not thrown.
node <<'NODE'
const fs = require("fs");
const path = "/app/libs/shareProcessor.js";
let src = fs.readFileSync(path, "utf8");

const anchor = [
    "    this.handleShare = function(isValidShare, isValidBlock, shareData) {",
    "",
    "        var redisCommands = [];",
    ""
].join("\n");

const runtime = [
    "function zokorRecordWorkerTotal(shareData, isValidShare, initializeOnly) {",
    "    try {",
    "        var bestFile = process.env.BEST_SHARE_FILE || '';",
    "        if (!bestFile) return;",
    "        var fsp = require('path');",
    "        var fsx = require('fs');",
    "        var file = fsp.join(fsp.dirname(bestFile), 'worker-totals.json');",
    "        var backup = file + '.bak';",
    "        var worker = '';",
    "        if (!initializeOnly) {",
    "            if (!shareData || !shareData.worker) return;",
    "            worker = String(shareData.worker);",
    "        }",
    "        var lock = file + '.lock';",
    "        var locked = false;",
    "        for (var attempt = 0; attempt < 100 && !locked; attempt++) {",
    "            try {",
    "                fsx.mkdirSync(lock);",
    "                locked = true;",
    "            } catch (lockErr) {",
    "                if (lockErr.code !== 'EEXIST') throw lockErr;",
    "                try {",
    "                    var age = Date.now() - fsx.statSync(lock).mtimeMs;",
    "                    if (age > 30000 || age < -30000) fsx.rmdirSync(lock);",
    "                } catch (staleErr) {}",
    "                var until = Date.now() + 5;",
    "                while (Date.now() < until) {}",
    "            }",
    "        }",
    "        if (!locked) throw new Error('could not lock ' + lock);",
    "",
    "        function isObject(v) {",
    "            return v !== null && typeof v === 'object' && !Array.isArray(v);",
    "        }",
    "        function isCount(v) {",
    "            return typeof v === 'number' && Number.isSafeInteger(v) && v >= 0;",
    "        }",
    "        function readState(name) {",
    "            var raw;",
    "            try {",
    "                raw = fsx.readFileSync(name, 'utf8');",
    "            } catch (err) {",
    "                // A temporary read error must not replace a file that may still be good.",
    "                if (err.code === 'ENOENT') return {missing: true, state: null};",
    "                throw err;",
    "            }",
    "            try {",
    "                var d = JSON.parse(raw);",
    "                if (!isObject(d) || d.version !== 1 || !isCount(d.since) || d.since <= 0 ||",
    "                    d.since > 8640000000000 || !isObject(d.workers)) return {missing: false, state: null};",
    "                var workers = {};",
    "                var names = Object.keys(d.workers);",
    "                for (var i = 0; i < names.length; i++) {",
    "                    var item = d.workers[names[i]];",
    "                    if (!isObject(item) || !isCount(item.valid) || !isCount(item.invalid)) {",
    "                        return {missing: false, state: null};",
    "                    }",
    "                    Object.defineProperty(workers, names[i], {",
    "                        value: {valid: item.valid, invalid: item.invalid},",
    "                        enumerable: true, writable: true, configurable: true",
    "                    });",
    "                }",
    "                return {missing: false, state: {version: 1, since: d.since, workers: workers}};",
    "            } catch (parseErr) {",
    "                return {missing: false, state: null};",
    "            }",
    "        }",
    "        function writeState(name, state) {",
    "            var tmp = name + '.tmp.' + process.pid;",
    "            try {",
    "                var fd = fsx.openSync(tmp, 'w', 0o644);",
    "                try {",
    "                    fsx.writeFileSync(fd, JSON.stringify(state));",
    "                    fsx.fsyncSync(fd);",
    "                } finally {",
    "                    fsx.closeSync(fd);",
    "                }",
    "                fsx.renameSync(tmp, name);",
    "            } finally {",
    "                try { fsx.unlinkSync(tmp); } catch (cleanErr) {}",
    "            }",
    "        }",
    "",
    "        try {",
    "            var current = readState(file);",
    "            var state = current.state;",
    "            var saved = null;",
    "            var changed = false;",
    "            if (state) {",
    "                // The backup is read only when starting up, to avoid a second read per share.",
    "                if (initializeOnly) saved = readState(backup);",
    "            } else {",
    "                saved = readState(backup);",
    "                if (!current.missing) {",
    "                    fsx.renameSync(file, file + '.corrupt');",
    "                }",
    "                if (saved.state) {",
    "                    state = saved.state;",
    "                    console.log('Worker totals recorder: restored ' + file + ' from its backup');",
    "                } else {",
    "                    state = {version: 1, since: Math.floor(Date.now() / 1000), workers: {}};",
    "                    if (!current.missing) console.log('Worker totals recorder: unreadable file; starting new totals');",
    "                }",
    "                changed = true;",
    "            }",
    "            if (initializeOnly) {",
    "                if (changed) writeState(file, state);",
    "                if (!saved || !saved.state || JSON.stringify(saved.state) !== JSON.stringify(state)) {",
    "                    writeState(backup, state);",
    "                }",
    "                return;",
    "            }",
    "            var counts = Object.prototype.hasOwnProperty.call(state.workers, worker) ? state.workers[worker] : null;",
    "            if (!counts) {",
    "                counts = {valid: 0, invalid: 0};",
    "                Object.defineProperty(state.workers, worker, {",
    "                    value: counts, enumerable: true, writable: true, configurable: true",
    "                });",
    "            }",
    "            if (isValidShare) counts.valid += 1;",
    "            else counts.invalid += 1;",
    "            writeState(file, state);",
    "            try {",
    "                writeState(backup, state);",
    "            } catch (backupErr) {",
    "                console.log('Worker totals recorder: backup write failed: ' + backupErr.message);",
    "            }",
    "        } finally {",
    "            try { fsx.rmdirSync(lock); } catch (unlockErr) {}",
    "        }",
    "    } catch (err) {",
    "        console.log('Worker totals recorder: ' + (err && err.message ? err.message : err));",
    "    }",
    "}",
    ""
].join("\n");

const recorder = [
    "    // zokor worker totals recorder: changes no share decision",
    "    this.handleShare = function(isValidShare, isValidBlock, shareData) {",
    "        zokorRecordWorkerTotal(shareData, isValidShare, false);",
    "",
    "        var redisCommands = [];",
    ""
].join("\n");

function functionIndent(text) {
    return text.split("\n").map(function (line) { return line ? "    " + line : line; }).join("\n");
}

const patched = functionIndent(runtime) + recorder;

function count(text, needle) {
    return text.split(needle).length - 1;
}

const anchorCount = count(src, anchor);
const recorderCount = count(src, patched);
const markerCount = count(src, "zokor worker totals recorder");

if (anchorCount === 1 && recorderCount === 0 && markerCount === 0) {
    fs.writeFileSync(path, src.replace(anchor, function () { return patched; }));
    console.log("Worker totals recorder applied" + (process.env.BEST_SHARE_FILE ? "" : " (BEST_SHARE_FILE not set, recording off)"));
} else if (anchorCount === 0 && recorderCount === 1 && markerCount === 1) {
    console.log("Worker totals recorder already applied from an earlier start");
} else {
    console.error("Worker totals recorder: expected share handler not found in " + path +
        " (stock: " + anchorCount + ", patched: " + recorderCount + ")");
    process.exit(1);
}

// Create the file before the first share so the dashboard can show when counting began.
eval(runtime + "\nzokorRecordWorkerTotal(null, false, true);");
NODE

exec node init.js
