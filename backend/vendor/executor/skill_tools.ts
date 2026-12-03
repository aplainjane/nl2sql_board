// Register the tools bundled with the run's skill (validated by skill_tools.py) and run each call in Python.
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { TSchema } from "typebox";

interface ToolSpec {
    name: string;
    description: string;
    parameters: Record<string, unknown>;
    file: string;
    function: string;
    timeout: number;
}

interface Manifest {
    python: string;
    runner: string;
    context: Record<string, unknown>;
    tools: ToolSpec[];
}

const MAX_OUTPUT = 20000;

function callTool(manifest: Manifest, tool: ToolSpec, args: unknown, cwd: string, signal?: AbortSignal): Promise<string> {
    return new Promise((resolve, reject) => {
        const child = spawn(manifest.python, ["-B", manifest.runner, tool.file, tool.function, tool.name], {
            cwd, signal, timeout: tool.timeout * 1000, stdio: ["pipe", "pipe", "pipe"],
            env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1", PYTHONIOENCODING: "utf-8" },
        });
        let stdout = "";
        let stderr = "";
        child.stdout.on("data", (chunk) => { stdout += chunk; });
        child.stderr.on("data", (chunk) => { stderr += chunk; });
        child.on("error", reject);
        child.on("close", (code, killed) => {
            if (killed) {
                reject(new Error(`${tool.name} was stopped (${killed}); time limit ${tool.timeout}s`));
                return;
            }
            let reply: { ok?: boolean; content?: string; error?: string };
            try {
                reply = JSON.parse(stdout);
            } catch {
                reject(new Error(`${tool.name} exited with code ${code} and no reply: ${stderr.slice(-2000)}`));
                return;
            }
            if (reply.ok) resolve(reply.content ?? "");
            else reject(new Error(reply.error ?? `${tool.name} failed`));
        });
        child.stdin.end(JSON.stringify({ args, context: manifest.context }));
    });
}

export default function skillTools(pi: ExtensionAPI) {
    const path = process.env.EXECUTOR_SKILL_TOOLS;
    if (!path) return;
    const manifest = JSON.parse(readFileSync(path, "utf8")) as Manifest;
    for (const tool of manifest.tools) {
        pi.registerTool({
            name: tool.name,
            label: tool.name,
            description: tool.description,
            parameters: tool.parameters as unknown as TSchema,
            async execute(_toolCallId, params, signal, _onUpdate, ctx) {
                let text = await callTool(manifest, tool, params, ctx.cwd, signal);
                if (text.length > MAX_OUTPUT) {
                    text = `${text.slice(0, MAX_OUTPUT)}\n...[truncated ${text.length - MAX_OUTPUT} characters]`;
                }
                return { content: [{ type: "text", text }], details: undefined };
            },
        });
    }
}
