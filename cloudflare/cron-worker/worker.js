/**
 * Cloudflare Worker Cron Trigger for wlrwx/digit3-engine.
 * Dispatches GitHub Actions daily-forecast.yml via workflow_dispatch
 * (0-second queue lag vs GitHub's native schedule queue).
 *
 * Required Worker Secret (configure in Cloudflare Dashboard, never commit):
 *   - GITHUB_TOKEN: Fine-grained PAT scoped ONLY to wlrwx/digit3-engine with Actions: Read and write
 *
 * Non-secret bindings:
 *   - GITHUB_REPO: "wlrwx/digit3-engine"
 *   - WORKFLOW_FILE: "daily-forecast.yml"
 */

export default {
  async fetch(_request, env) {
    const repo = env.GITHUB_REPO || "wlrwx/digit3-engine";
    const workflow = env.WORKFLOW_FILE || "daily-forecast.yml";
    return Response.json({
      service: "digit3-engine-cron",
      repo,
      workflow,
      token_configured: Boolean(env.GITHUB_TOKEN),
      crons_utc: ["20 14 * * *", "50 14 * * *", "25 15 * * *", "15 0 * * *"],
      crons_cst: ["22:20", "22:50", "23:25", "08:15"],
    });
  },

  async scheduled(controller, env, _ctx) {
    const repo = env.GITHUB_REPO || "wlrwx/digit3-engine";
    const workflow = env.WORKFLOW_FILE || "daily-forecast.yml";
    const scheduledIso = new Date(controller.scheduledTime).toISOString();

    if (!env.GITHUB_TOKEN) {
      console.error(
        JSON.stringify({
          event: "dispatch_failed",
          reason: "missing_github_token",
          cron: controller.cron,
          scheduled_time: scheduledIso,
        }),
      );
      throw new Error("GITHUB_TOKEN secret is not configured on this Worker");
    }

    const url = `https://api.github.com/repos/${repo}/actions/workflows/${workflow}/dispatches`;
    const resp = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "digit3-engine-cron-worker",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "main" }),
      signal: AbortSignal.timeout(10_000),
    });

    if (!resp.ok) {
      const errSnippet = (await resp.text()).slice(0, 500);
      console.error(
        JSON.stringify({
          event: "dispatch_failed",
          cron: controller.cron,
          scheduled_time: scheduledIso,
          status: resp.status,
          body_snippet: errSnippet,
        }),
      );
      throw new Error(`GitHub workflow_dispatch failed with HTTP ${resp.status}`);
    }

    console.log(
      JSON.stringify({
        event: "dispatch_ok",
        cron: controller.cron,
        scheduled_time: scheduledIso,
        status: resp.status,
        repo,
        workflow,
      }),
    );
  },
};
