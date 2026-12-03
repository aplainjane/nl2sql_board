// Host policy only; Pi owns tools, model requests, context, and the agent loop.
import { realpathSync } from "node:fs";
import { dirname, isAbsolute, relative, resolve, sep } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// File tools work inside the run's workspace only. Without this an agent can `ls ..` or read the repository
// by absolute path - and so find the dataset with the gold answers (seen on a Windows run). Extra roots, when
// a run needs them, come in EXECUTOR_ALLOWED_ROOTS (path-list separated).
const FILE_TOOLS = new Set(["read", "write", "edit", "ls", "find", "grep"]);
const caseless = process.platform === "win32";

function real(path: string): string {
    // the deepest existing ancestor, resolved through links, plus the part that does not exist yet
    let head = path;
    let tail = "";
    for (;;) {
        try {
            return resolve(realpathSync.native(head), tail);
        } catch {
            const up = dirname(head);
            if (up === head) return resolve(path);
            tail = tail ? `${head.slice(up.length + 1)}${sep}${tail}` : head.slice(up.length + 1);
            head = up;
        }
    }
}

function inside(path: string, root: string): boolean {
    const a = caseless ? path.toLowerCase() : path;
    const b = caseless ? root.toLowerCase() : root;
    const rel = relative(b, a);
    return rel === "" || (!rel.startsWith("..") && !isAbsolute(rel));
}

export default function limits(pi: ExtensionAPI) {
    const maxSteps = Number(process.env.EXECUTOR_MAX_STEPS ?? "20");
    let turns = 0;

    pi.on("before_agent_start", () => {
        turns = 0;
    });
    pi.on("turn_start", () => {
        turns += 1;
    });
    pi.on("turn_end", (event, ctx) => {
        if (turns >= maxSteps && event.toolResults.length > 0) {
            pi.appendEntry("executor_step_limit", { maxSteps, turns });
            ctx.abort();
        }
    });

    pi.on("tool_call", (event, ctx) => {
        if (!FILE_TOOLS.has(event.toolName)) return;
        const input = (event.input ?? {}) as { path?: string; pattern?: string };
        const cwd = real(ctx.cwd);
        const roots = [cwd, ...(process.env.EXECUTOR_ALLOWED_ROOTS ?? "").split(process.platform === "win32" ? ";" : ":")
            .filter(Boolean).map((r) => real(resolve(r)))];
        const asked = [input.path ?? "."];
        // a find/grep pattern that is itself a path (absolute, or climbing out with ..) is a path too
        if ((event.toolName === "find" || event.toolName === "grep") && typeof input.pattern === "string"
            && (isAbsolute(input.pattern) || /(^|[\\/])\.\.([\\/]|$)/.test(input.pattern))) {
            asked.push(input.pattern.replace(/[*?[{].*$/, "") || ".");
        }
        for (const p of asked) {
            const target = real(resolve(cwd, String(p)));
            if (!roots.some((root) => inside(target, root))) {
                return {
                    block: true,
                    reason: `${p} is outside the workspace. Only files in the workspace (the current directory) can be `
                        + "used; everything this task needs is there or reachable through your tools.",
                };
            }
        }
        return undefined;
    });
}
