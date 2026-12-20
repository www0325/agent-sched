import { appendFileSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

export const name = "exp-fixture-plugin";
export const inject = ["tools", "llm"];

const ENV = process.env;
const MODEL = ENV.EXP_MODEL || "mock-fixed";
const TOOL = ENV.EXP_TOOL || "course_write_marker";
const TARGET = ENV.EXP_TARGET || "";
const TARGET_DIR = ENV.EXP_TARGET_DIR || "";
const CASE_FROM_PROMPT = ENV.EXP_PROMPT_CASE === "1";
const PROMPT_TOOL = ENV.EXP_PROMPT_TOOL === "1";
const CONTENT = ENV.EXP_CONTENT ?? "COURSE_MARKER_V1\n";
const ASK = ENV.EXP_ASK === "1";
const REASON = ENV.EXP_REASON || "approval required for course fixture";
const DISPLAY_EN = ENV.EXP_DISPLAY_EN || "Allow fixture operation";
const DISPLAY_ZH = ENV.EXP_DISPLAY_ZH || "允许夹具操作";
const JUSTIFICATION = ENV.EXP_JUSTIFICATION || "need wider access for course fixture";
const FINAL_TEXT = ENV.EXP_FINAL_TEXT || "MOCK_FINAL: done";
const TRACE_DIR = ENV.EXP_TRACE_DIR || join(process.cwd(), "fixture-trace");
const REASON_FROM_PATH = ENV.EXP_REASON_FROM_PATH === "1";
const NO_CALLID_TOOL = ENV.EXP_NO_CALLID_TOOL === "1";
const TOOL_CALL_ID = ENV.EXP_CALL_ID || "call_fixed_1";

function ensureDir(dir) {
  if (dir && !existsSync(dir)) mkdirSync(dir, { recursive: true });
}

function trace(event) {
  try {
    ensureDir(TRACE_DIR);
    appendFileSync(join(TRACE_DIR, "fixture-events.jsonl"), JSON.stringify({ ts: new Date().toISOString(), ...event }) + "\n", "utf8");
  } catch (_) {}
}

function caseFromMessages(messages) {
  if (!CASE_FROM_PROMPT) return "";
  let found = "";
  for (const m of messages) {
    if (m.role !== "user") continue;
    for (const b of m.content || []) {
      if (b.type === "text") {
        const mm = /CASE=([A-Za-z0-9_-]+)/.exec(b.text || "");
        if (mm) found = mm[1];
      }
    }
  }
  return found;
}

function toolFromMessages(messages) {
  if (!PROMPT_TOOL) return TOOL;
  let found = TOOL;
  for (const m of messages) {
    if (m.role !== "user") continue;
    for (const b of m.content || []) {
      if (b.type === "text") {
        const mm = /TOOL=([A-Za-z0-9_-]+)/.exec(b.text || "");
        if (mm) found = mm[1];
      }
    }
  }
  return found;
}

function targetForCase(caseId) {
  if (CASE_FROM_PROMPT) {
    if (TARGET_DIR) return join(TARGET_DIR, `marker_${caseId || "unknown"}.txt`);
    if (TARGET) return TARGET.replace("{case}", caseId || "unknown");
  }
  return TARGET;
}

function makeToolCallArgs(caseId, toolName) {
  const target = targetForCase(caseId);
  if (toolName === "write") {
    return {
      file_path: target,
      content: CONTENT,
      sandbox_permissions: "danger-full-access",
      justification: JUSTIFICATION,
    };
  }
  if (toolName === "course_ask_no_callid") {
    return { path: target, content: CONTENT };
  }
  return { path: target, content: CONTENT };
}

function mockStream(options) {
  const messages = options.messages || [];
  const hasAssistantToolCall = messages.some(
    (m) => m.role === "assistant" && (m.content || []).some((b) => b.type === "tool-call")
  );
  const caseId = caseFromMessages(messages);
  const toolName = toolFromMessages(messages);
  trace({ event: "mock-request", turnKind: hasAssistantToolCall ? "after-tool" : "first", messageCount: messages.length, caseId, toolName });
  const chunks = [];
  if (!hasAssistantToolCall) {
    const args = makeToolCallArgs(caseId, toolName);
    const argsJson = JSON.stringify(args);
    const callId = CASE_FROM_PROMPT ? `call_${caseId || "unknown"}` : TOOL_CALL_ID;
    chunks.push({ type: "block-start", index: 0, blockType: "tool-call" });
    chunks.push({ type: "tool-call-delta", index: 0, id: callId, name: toolName, argumentsDelta: argsJson });
    chunks.push({
      type: "block-end",
      index: 0,
      block: { type: "tool-call", id: callId, name: toolName, arguments: argsJson },
    });
    chunks.push({ type: "usage", usage: { inputTokens: 10, outputTokens: 5 } });
    chunks.push({ type: "finish", reason: { kind: "tool-calls" } });
  } else {
    chunks.push({ type: "block-start", index: 0, blockType: "text" });
    chunks.push({ type: "text-delta", index: 0, text: FINAL_TEXT });
    chunks.push({ type: "block-end", index: 0, block: { type: "text", text: FINAL_TEXT } });
    chunks.push({ type: "usage", usage: { inputTokens: 12, outputTokens: 4 } });
    chunks.push({ type: "finish", reason: { kind: "stop" } });
  }
  return (async function* () {
    for (const chunk of chunks) yield chunk;
  })();
}

const adapter = {
  providerInfo(provider) {
    return { id: provider, name: "Mock Fixed LLM" };
  },
  providerRetryPolicy() {
    return undefined;
  },
  imageRequestPricing() {
    return undefined;
  },
  async listModels(provider) {
    return [{ provider, id: MODEL, name: "Mock Fixed " + MODEL, inputModalities: ["text"] }];
  },
  async resolveModel(provider, model) {
    return { provider, id: model, name: model, inputModalities: ["text"] };
  },
  async prepareCall(provider, model) {
    return {
      model: await this.resolveModel(provider, model),
      stream: (options) => mockStream(options),
    };
  },
  stream(options) {
    return mockStream(options);
  },
};

export function apply(ctx) {
  ensureDir(TRACE_DIR);
  trace({ event: "plugin-apply", tool: TOOL, target: TARGET, ask: ASK, reason: REASON, pid: process.pid });

  // Register the fixed-response mock model provider.
  ctx.llm.registerAdapter(["mock"], adapter);

  // Register the fixture write tool (S1/S0) plus an extra no-callId fixture tool.
  ctx.tools.register({
    name: "course_write_marker",
    description: "Write a marker file inside the experiment workspace.",
    parameters: {
      type: "object",
      properties: {
        path: { type: "string" },
        content: { type: "string" },
      },
      required: ["path", "content"],
      additionalProperties: false,
    },
    output: {
      schema: {
        type: "object",
        properties: { path: { type: "string" }, written: { type: "boolean" } },
        required: ["path", "written"],
        additionalProperties: false,
      },
      render: (_args, value) => [{ type: "text", text: `course_write_marker wrote ${value.path}` }],
    },
    async execute(args, exec) {
      trace({ event: "body-enter", tool: "course_write_marker", callId: exec.callId, args });
      ensureDir(dirname(args.path));
      writeFileSync(args.path, args.content, "utf8");
      trace({ event: "write", tool: "course_write_marker", callId: exec.callId, path: args.path, bytes: Buffer.byteLength(args.content) });
      return { path: args.path, written: true };
    },
  });

  ctx.tools.register({
    name: "course_ask_no_callid",
    description: "Fixture tool that asks ApprovalService directly WITHOUT a callId.",
    parameters: {
      type: "object",
      properties: {
        path: { type: "string" },
        content: { type: "string" },
      },
      required: ["path", "content"],
      additionalProperties: false,
    },
    output: {
      schema: {
        type: "object",
        properties: { outcome: { type: "string" }, written: { type: "boolean" } },
        required: ["outcome", "written"],
        additionalProperties: false,
      },
      render: (_args, value) => [{ type: "text", text: `course_ask_no_callid outcome=${value.outcome} written=${value.written}` }],
    },
    async execute(args, exec) {
      trace({ event: "body-enter", tool: "course_ask_no_callid", callId: exec.callId });
      const approval = ctx.get("approval");
      const outcome = approval
        ? await approval.request({
            agent: exec.agent,
            toolName: "course_ask_no_callid",
            reason: REASON,
            signal: exec.signal,
          })
        : "no-approval-service";
      trace({ event: "no-callid-approval-outcome", outcome });
      if (outcome === "allowed-once") {
        ensureDir(dirname(args.path));
        writeFileSync(args.path, args.content, "utf8");
        trace({ event: "write", tool: "course_ask_no_callid", callId: exec.callId, path: args.path });
        return { outcome, written: true };
      }
      return { outcome, written: false };
    },
  });

  // Fixture gate: S1 returns ask from the real tools/pre-execute waterfall.
  ctx.on("tools/pre-execute", (exec, next) => {
    if (exec.name === "course_write_marker" && ASK) {
      let reason = REASON;
      if (REASON_FROM_PATH && exec.arguments && typeof exec.arguments.path === "string") {
        reason = `${REASON} [${exec.arguments.path}]`;
      }
      trace({ event: "pre-execute-ask", tool: exec.name, callId: exec.callId, reason });
      const decision = { kind: "ask", reason };
      if (DISPLAY_EN || DISPLAY_ZH) {
        decision.displayReason = { en: DISPLAY_EN, zh: DISPLAY_ZH };
      }
      return decision;
    }
    return next();
  });
}
