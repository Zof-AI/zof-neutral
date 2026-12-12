// Worker that fronts the Zof Neutral container and proxies all HTTP (and
// WebSocket) traffic to it. Zof Neutral needs a SINGLE server instance (in-memory
// runner registry), so every request routes to one fixed container instance.
import { Container, getContainer } from "@cloudflare/containers";

export class ZofNeutralServer extends Container {
  // Port the zof-neutral server listens on inside the container.
  defaultPort = 8000;
  // Keep the container warm so D1-backed sessions don't cold-start constantly.
  sleepAfter = "30m";

  constructor(ctx, env) {
    super(ctx, env);
    // Env passed into the container. Secrets (DATABASE_URL, the cookie secret,
    // the AWS_* R2 keys) come from `wrangler secret put`; the rest are plain
    // vars in wrangler.jsonc.
    this.envVars = {
      DATABASE_URL: env.DATABASE_URL,
      ZOF_NEUTRAL_ACCOUNTS_COOKIE_SECRET: env.ZOF_NEUTRAL_ACCOUNTS_COOKIE_SECRET,
      ZOF_NEUTRAL_AUTH_ENABLED: "1",
      ZOF_NEUTRAL_AUTH_PROVIDER: "accounts",
      ZOF_NEUTRAL_ACCOUNTS_AUTO_OPEN: "0",
      HOST: "0.0.0.0",
      PORT: "8000",
      // Artifact store -> R2 over the S3 API (zof-neutral's native S3 backend).
      // ZOF_NEUTRAL_ARTIFACT_URI selects it; AWS_* point boto3 at R2.
      ZOF_NEUTRAL_ARTIFACT_URI: env.ZOF_NEUTRAL_ARTIFACT_URI,
      AWS_ENDPOINT_URL_S3: env.AWS_ENDPOINT_URL_S3,
      AWS_DEFAULT_REGION: "auto",
      AWS_ACCESS_KEY_ID: env.AWS_ACCESS_KEY_ID,
      AWS_SECRET_ACCESS_KEY: env.AWS_SECRET_ACCESS_KEY,
    };
  }
}

export default {
  async fetch(request, env) {
    // One shared instance for the whole app (single-replica requirement).
    return await getContainer(env.ZOF_NEUTRAL, "singleton").fetch(request);
  },
};
