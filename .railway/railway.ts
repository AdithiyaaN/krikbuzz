import { defineRailway, github, postgres, project, service } from "railway/iac";

export default defineRailway(() => {
  const krikbuzz = github("AdithiyaaN/krikbuzz", { branch: "main", checkSuites: false, rootDirectory: "/backend/" });

  const Postgres = postgres("Postgres", { region: "iad", volume: { alerts: { usage: { "100": {}, "80": {}, "95": {} } }, allowOnlineResize: true, region: "iad", sizeMB: 500 } });
  Postgres.deploy = { multiRegionConfig: { iad: { numReplicas: 1 } } };
  Postgres.networking = { privateNetworkEndpoint: "postgres" };
  const courteousComfort = service("courteous-comfort", {
    source: github("AdithiyaaN/krikbuzz", { rootDirectory: "/backend/" }),
    build: { buildEnvironment: "V3", builder: "NIXPACKS" },
    deploy: { startCommand: "python3 -m app.commentary_worker" },
    replicas: { "iad": 1 },
  });
  const chicArt = service("chic-art", {
    source: krikbuzz,
    build: { buildCommand: "", buildEnvironment: "V3", builder: "NIXPACKS" },
    replicas: { "iad": 1 },
  });
  const courageousGratitude = service("courageous-gratitude", {
    source: krikbuzz,
    build: { buildEnvironment: "V3", builder: "NIXPACKS" },
    deploy: { startCommand: "python3 -m app.simulator run" },
    replicas: { "iad": 1 },
  });

  return project("krikbuzz-live", {
    variables: { managed: false },
    resources: [Postgres, courteousComfort, chicArt, courageousGratitude],
  });
});
