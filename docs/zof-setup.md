# Set up Zof on a self-hosted Neutral server

For whoever runs this Neutral server. Two steps; restart Neutral after each.

1. **Connect the Zof service.** Set `ZOF_COPILOT_URL`, `ZOF_TENANT_ID` and
   `ZOF_COPILOT_SERVICE_TOKEN` from your Zof Console. `@Zof` then answers in every room.
2. **Offer personal Zof Console sign-in (optional).** Set `ZOF_CONSOLE_ORIGIN` and
   `ZOF_NEUTRAL_CREDENTIAL_CIPHER` (needs Neutral's accounts sign-in). Each person then connects their own account under
   **Settings → Integrations → Zof**, and approves it in Zof Console.

Keep these values in your secret store, never in the repository. For the Azure pilot, see
`deploy/azure/README.md`.
