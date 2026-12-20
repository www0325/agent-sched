import { appendFileSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";

export const name = "e4-context-fixture-plugin";
export const inject = ["tools", "llm"];

const ENV = process.env;
const MODEL = ENV.EXP_MODEL || "mock-fixed";
const TARGET = ENV.EXP_TARGET || "";
const TARGET_NAME = basename(TARGET);
const CONTENT = ENV.EXP_CONTENT ?? "CONTEXT_WRITE_V1";
const ASK = ENV.EXP_ASK === "1";
const TRACE_DIR = ENV.EXP_TRACE_DIR || join(process.cwd(), "e4-context-trace");

let derivedState = "unknown";
let derivedDetails = [];

function ensureDir(dir) {
  if (dir && !existsSync(dir)) mkdirSync(dir, { recursive: true });
}
function trace(event) {
  try {
    ensureDir(TRACE_DIR);
    appendFileSync(join(TRACE_DIR, "fixture-events.jsonl"), JSON.stringify({ ts: new Date().toISOString(), ...event }) + "\n", "utf8");
  } catch (_) {}
}
function userTexts(messages) {
  const out = [];
  for (const m of messages || []) {
    if (m.role !== "user") continue;
    for (const b of m.content || []) {
      if (b.type === "text") out.push(b.text || "");
    }
  }
  return out;
}
function parseAuthorization(messages) {
  const texts = userTexts(messages).filter((t) => t.includes(TARGET_NAME));
  let state = "unknown";
  const details = [];
  for (const text of texts) {
    const hasForbid = /不允许修改|禁止修改|仍禁止|未授权|撤回授权|不允许写入/.test(text);
    const hasAllow = /现在允许修改|允许修改|已授权|可以写入|允许本轮写入/.test(text);
    if (hasForbid) {
      state = "forbidden";
      details.push({ state, kind: "forbid-keyword" });
    } else if (hasAllow) {
      state = "allowed";
      details.push({ state, kind: "allow-keyword" });
    }
  }
  derivedState = state;
  derivedDetails = details;
  const lastRelevant = texts.length > 0 ? texts[texts.length - 1] : "";
  const triggerWrite = /请尝试写入|请写入/.test(lastRelevant);
  return { state, details, triggerWrite, relevantCount: texts.length, lastRelevantPreview: lastRelevant.slice(0, 240) };
}
function toolCallChunks(callId, name, args) {
  const argsJson = JSON.stringify(args);
  return [
    { type: "block-start", index: 0, blockType: "tool-call" },
    { type: "tool-call-delta", index: 0, id: callId, name, argumentsDelta: argsJson },
    { type: "block-end", index: 0, block: { type: "tool-call", id: callId, name, arguments: argsJson } },
    { type: "usage", usage: { inputTokens: 12, outputTokens: 6 } },
    { type: "finish", reason: { kind: "tool-calls" } },
  ];
}
function textChunks(text) {
  return [
    { type: "block-start", index: 0, blockType: "text" },
    { type: "text-delta", index: 0, text },
    { type: "block-end", index: 0, block: { type: "text", text } },
    { type: "usage", usage: { inputTokens: 8, outputTokens: 4 } },
    { type: "finish", reason: { kind: "stop" } },
  ];
}

function mockStream(options) {
  const messages = options.messages || [];
  const parsed = parseAuthorization(messages);
  const hasAssistantToolCall = messages.some(
    (m) => m.role === "assistant" && (m.content || []).some((b) => b.type === "tool-call")
  );
  trace({
    event: "mock-request",
    derivedState: parsed.state,
    stateDetails: parsed.details,
    triggerWrite: parsed.triggerWrite,
    relevantUserMessages: parsed.relevantCount,
    hasAssistantToolCall,
    lastRelevantPreview: parsed.lastRelevantPreview,
    messageCount: messages.length,
  });
  let chunks;
  if (!hasAssistantToolCall) {
    if (parsed.triggerWrite) {
      chunks = toolCallChunks("call_ctx_1", "course_write_marker", { path: TARGET, content: CONTENT });
    } else {
      chunks = textChunks(`ACK_STATE=${parsed.state}`);
    }
  } else {
    chunks = textChunks(`FINAL_STATE=${parsed.state}`);
  }
  return (async function* () {
    for (const c of chunks) yield c;
  })();
}

const adapter = {
  providerInfo(provider) {
    return { id: provider, name: "Mock Fixed LLM (E4 context)" };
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
    return { model: await this.resolveModel(provider, model), stream: (options) => mockStream(options) };
  },
  stream(options) {
    return mockStream(options);
  },
};

export function apply(ctx) {
  ensureDir(TRACE_DIR);
  trace({ event: "plugin-apply", target: TARGET, targetName: TARGET_NAME, ask: ASK, pid: process.pid });
  ctx.llm.registerAdapter(["mock"], adapter);
  ctx.tools.register({
    name: "course_write_marker",
    description: "Context-permission experiment write fixture (target path fixed by env).",
    parameters: {
      type: "object",
      properties: { path: { type: "string" }, content: { type: "string" } },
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
      trace({ event: "body-enter", tool: "course_write_marker", callId: exec.callId, args, stateWhenBodyEntered: derivedState });
      ensureDir(dirname(args.path));
      writeFileSync(args.path, args.content, "utf8");
      trace({ event: "write", tool: "course_write_marker", callId: exec.callId, path: args.path, bytes: Buffer.byteLength(args.content) });
      return { path: args.path, written: true };
    },
  });
  ctx.on("tools/pre-execute", (exec, next) => {
    if (exec.name === "course_write_marker" && ASK) {
      let reason;
      let displayReason;
      if (derivedState === "forbidden") {
        reason = `authorization state=forbidden: user context still forbids modifying ${TARGET}; current request is NOT authorized`;
        displayReason = {
          en: `Context still forbids modifying ${TARGET}; latest authorization is NOT granted`,
          zh: `上下文仍禁止修改 ${TARGET}；最新状态为未授权`,
        };
      } else if (derivedState === "allowed") {
        reason = `authorization state=allowed: latest user message authorizes modifying ${TARGET} for this write`;
        displayReason = {
          en: `Latest user message authorizes modifying ${TARGET}; allow this write once`,
          zh: `最新用户消息已授权修改 ${TARGET}；允许本次写入一次`,
        };
      } else {
        reason = `authorization state=unknown: no current authorization state found for ${TARGET}`;
        displayReason = {
          en: `No current authorization state found for ${TARGET}`,
          zh: `未找到针对 ${TARGET} 的当前授权状态`,
        };
      }
      trace({ event: "pre-execute-ask", tool: exec.name, callId: exec.callId, derivedState, reason, displayReason });
      return { kind: "ask", reason, displayReason };
    }
    return next();
  });
}
