// Observe Pi's native provider hooks without replacing its HTTP client or agent loop.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

function isRecord(value: unknown): value is Record<string, unknown> {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}

export default function usage(pi: ExtensionAPI) {
    let requestIndex = 0;
    pi.on("before_agent_start", () => { requestIndex = 0; });
    pi.on("before_provider_request", (event, ctx) => {
        requestIndex += 1;
        const payload = isRecord(event.payload) ? event.payload : {};
        const options = isRecord(payload.stream_options) ? payload.stream_options : {};
        pi.appendEntry("executor_provider_request", {
            requestIndex,
            sessionId: ctx.sessionManager.getSessionId(),
            model: payload.model,
            messageCount: Array.isArray(payload.messages) ? payload.messages.length : null,
            stream: payload.stream === true,
            includeUsage: options.include_usage === true,
            reasoningEffort: payload.reasoning_effort ?? null,
            hasCacheKey: typeof payload.prompt_cache_key === "string",
        });
    });
    pi.on("after_provider_response", (event) => {
        const headers: Record<string, string> = {};
        const allowed = new Set(["x-request-id", "request-id", "x-cache", "cf-cache-status", "x-served-by"]);
        for (const [key, value] of Object.entries(event.headers)) {
            if (allowed.has(key.toLowerCase())) headers[key.toLowerCase()] = value;
        }
        pi.appendEntry("executor_provider_response", { requestIndex, status: event.status, headers });
    });
    pi.on("provider_stream_event", (event) => {
        if (!isRecord(event.data)) return;
        const choice = Array.isArray(event.data.choices) ? event.data.choices[0] : undefined;
        // Match Pi's precedence, including providers that put usage on the first choice.
        const raw = isRecord(event.data.usage) ? event.data.usage
            : isRecord(choice) && isRecord(choice.usage) ? choice.usage : undefined;
        if (raw) {
            pi.appendEntry("executor_provider_usage", {
                requestIndex,
                responseId: event.data.id,
                responseModel: event.data.model,
                source: isRecord(event.data.usage) ? "chunk.usage" : "choice.usage",
                usage: raw,
            });
        }
    });
}
