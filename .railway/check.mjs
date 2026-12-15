// Validate the same graph as the Railway CLI without linking a project or applying it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { railwayDockerfile, target } from "./dockerfile.mjs";
import { createRailwayContext, project, RAILWAY_GRAPH_VERSION, validateGraph } from "railway/iac";
import config from "./dist/railway.js";

const spec = config(createRailwayContext({ environment: "test" }), project);
const { resources } = spec;
const problems = validateGraph({
  version: RAILWAY_GRAPH_VERSION, project: { name: spec.name }, environments: [], resources, edges: [],
});
assert.deepEqual(problems, []);
assert.equal(resources.length, 2);
const [app, data] = resources;
assert.equal(app.type, "service");
assert.equal(app.name, "modulex");
assert.equal(app.build.builder, "DOCKERFILE");
assert.equal(app.build.dockerfilePath, ".railway/Dockerfile");
assert.ok(readFileSync(target, "utf8") === railwayDockerfile(), "Run node .railway/dockerfile.mjs and commit the updated Dockerfile");
assert.equal(app.deploy.healthcheckPath, "/readyz");
assert.equal(app.deploy.numReplicas, 1);
assert.equal(app.deploy.sleepApplication, false);
assert.equal(app.variables.PORT.value, "8080");
assert.equal(app.variables.MODULEX_HOSTING.value, "railway");
for (const key of ["MODULEX_INITIAL_SETUP_CODE", "MODULEX_ADMIN_EMAIL", "MODULEX_ADMIN_PASSWORD"]) {
  assert.ok(!(key in app.variables), "Never place administrator secrets in the installation graph");
}
assert.equal(data.type, "volume");
const mount = app.volumeAttachments[data.name];
assert.equal(mount.volume, data.address);
assert.equal(mount.mountPath, "/data");
assert.deepEqual(mount.backupSchedules, ["DAILY"]);
console.log("Railway service, health check, volume and backup schedule verified.");
