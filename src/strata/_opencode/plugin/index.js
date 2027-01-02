// Strata write-back reminder for OpenCode, managed by `strata register` (#301).
//
// OpenCode has no Stop hook. When a session's run ends with
// `session.execution.succeeded`, this plugin asks `strata freshness-hook` (the
// engine behind Claude Code's and Codex's Stop hook) whether the session read
// fleet memory and wrote nothing back. If the answer is a block, the reason goes
// back into the session as a synthetic message, which starts the agent again.
// The engine caps that at two per session. A run that ends `interrupted` or
// `failed` gets nothing: the user stopped it, or it broke.
//
// Any error does nothing: a broken reminder must never break the session.

import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

// <project>/.opencode/plugins/strata/index.js -> <project>
const PROJECT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const SAFE_ID = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/;
const HOOK_TIMEOUT_MS = 30000;

function runHook(sessionID) {
  return new Promise((resolve) => {
    let out = "";
    let child;
    try {
      child = spawn("strata", ["freshness-hook", "--no-background"], {
        cwd: PROJECT_ROOT,
        env: { ...process.env, STRATA_AGENT_SESSION_ID: sessionID },
        stdio: ["pipe", "pipe", "ignore"],
      });
    } catch {
      resolve("");
      return;
    }
    const timer = setTimeout(() => child.kill(), HOOK_TIMEOUT_MS);
    child.on("error", () => {
      clearTimeout(timer);
      resolve("");
    });
    child.stdout.on("data", (chunk) => {
      out += chunk;
    });
    child.on("close", () => {
      clearTimeout(timer);
      resolve(out);
    });
    child.stdin.on("error", () => {});
    child.stdin.end(
      JSON.stringify({ session_id: sessionID, transcript_path: "", stop_hook_active: false }),
    );
  });
}

async function remind(ctx, sessionID) {
  // An explicit id (`strata launch` exports one) names the session, as it does
  // for the MCP server; otherwise the server keys it by OpenCode's session id.
  const explicit = (process.env.STRATA_AGENT_SESSION_ID ?? "").trim();
  const strataID = explicit || sessionID;
  if (typeof strataID !== "string" || !SAFE_ID.test(strataID)) return;
  let decision;
  try {
    decision = JSON.parse(await runHook(strataID));
  } catch {
    return;
  }
  if (decision?.decision !== "block" || typeof decision.reason !== "string") return;
  await ctx.session.synthetic({
    sessionID,
    text: decision.reason,
    description: "Strata: write-back reminder",
    metadata: { source: "strata" },
  });
}

export default {
  id: "strata.writeback",
  setup(ctx) {
    const stop = new AbortController();
    (async () => {
      const events = ctx.event.subscribe({
        types: ["session.execution.succeeded"],
        signal: stop.signal,
      });
      for await (const event of events) {
        const sessionID = event?.data?.sessionID;
        if (typeof sessionID !== "string" || !sessionID) continue;
        await remind(ctx, sessionID).catch(() => {});
      }
    })().catch(() => {});
    return () => stop.abort();
  },
};
