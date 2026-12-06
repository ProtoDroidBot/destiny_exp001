// Generate native 3767371 frames directly through the staged server project's build.
const fs = require("node:fs");
const path = require("node:path");
const {buildSetStateBuffer, buildAddBallsStateBuffer} = require(path.join(
  process.argv[2], "server/src/space/destiny/stream/statePayloads.js"));
const profile = {compatibilityProfile: "frontier", clientBuild: 3767371,
  simFileTime: 134389651277720000n, tickIntervalMs: 1000};
const station = {itemID: 64000001, kind: "station", typeID: 85226, radius: 10,
  position: {x: 500, y: 1, z: 1}};
const ship = {itemID: 9988400000001, kind: "ship", typeID: 670, pilotCharacterID: 140000001, radius: 2,
  position: {x: 1, y: .5, z: 8}, velocity: {x: 0, y: 0, z: -24}, mass: 50000,
  corporationID: 1000442, allianceID: 0, mode: "STOP", maxVelocity: 150, inertia: 20,
  speedFraction: 0, direction: {x: 0, y: 0, z: -1}, brakeForce: 2.5};
for (const [name, fn] of [["set", buildSetStateBuffer], ["add", buildAddBallsStateBuffer]]) {
  fs.writeFileSync(name + ".bin", fn(1794491688, [station, ship], profile));
}
