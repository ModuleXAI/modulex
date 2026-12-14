import { defineRailway, github, project, service, volume } from "railway/iac";

// Deploy to a dedicated project. Generate a service domain on port 8080 after
// the first apply, or set PUBLIC_URL to your own verified HTTPS domain.
export default defineRailway(() => {
  const data = volume("modulex-data", { sizeMB: 5120 });
  const app = service("modulex", {
    source: github("ModuleXAI/modulex", { branch: "main" }),
    build: { builder: "DOCKERFILE", dockerfilePath: ".railway/Dockerfile" },
    replicas: 1,
    deploy: { sleepApplication: false },
    healthcheck: "/readyz",
    healthcheckTimeout: 300,
    volumeMounts: { "/data": { ...data, backupSchedules: ["DAILY"] } },
    env: {
      MODULEX_HOSTING: "railway",
      PORT: "8080",
      RAILWAY_DEPLOYMENT_DRAINING_SECONDS: "60",
      MODULEX_INITIAL_SETUP_CODE: { generator: "${{secret(64)}}" },
    },
  });
  return project("modulex", {
    resources: [app, data],
    variables: { ignore: [
      "PUBLIC_URL", "PROJECTS_*", "MAX_*", "LOCAL_MODEL_*", "HTTP_EGRESS_ALLOWLIST",
      "MODULEX_MODEL_BASE_URLS", "API_REQUESTS_PER_MINUTE", "RUNS_PER_MINUTE",
    ] },
  });
});
