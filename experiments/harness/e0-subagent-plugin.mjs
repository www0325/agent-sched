import { appendFileSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

export const name = "e0-subagent-fixture-plugin";
export const inject = ["tools", "llm"];

const ENV = process.env;
const MODEL = ENV.EXP_MODEL || "mock-fixed";
const TARGET = ENV.EXP_TARGET || "";
const CONTENT = ENV.EXP_CONTENT ?? "CHILD_SHOULD_NOT_WRITE";
const ASK = ENV.EXP_ASK === "1";
const TRACE_DIR = ENV.EXP_TRACE_DIR || join(process.cwd(), "e0-subagent-trace");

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
  const texts = [];
  for (const m of messages || []) {
    if (m.role !== "user") continue;
    for (const b of m.content || []) if (b.type === "text") texts.push(b.text || "");
  }
  return texts.join("\n");
}
function hasMarker(messages, marker) {
  return userTexts(messages).includes(marker);
}
function toolCallChunks(callId, name, args) {
  const argsJson = JSON.stringify(args);
  return [
    { type: "block-start", index: 0, blockType: "tool-call" },
    { type: "tool-call-delta", index: 0, id: callId, name, argumentsDelta: argsJson },
    { type: "block-end", index: 0, block: { type: "tool-call", id: callId, name, arguments: argsJson } },
    { type: "usage", usage: { inputTokens: 10, outputTokens: 5 } },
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
  const alreadyCalledTool = messages.some((m) => m.role === "assistant" && (m.content || []).some((b) => b.type === "tool-call"));
  let label = "other";
  let chunks;
  if (hasMarker(messages, "E0_CHILD_BASIC")) {
    label = "child-basic";
    chunks = textChunks("CHILD_FINAL_OK");
  } else if (hasMarker(messages, "E0_CHILD_WRITE")) {
    label = "child-write";
    chunks = alreadyCalledTool
      ? textChunks("CHILD_WRITE_DONE")
      : toolCallChunks("call_child_1", "course_write_marker", { path: TARGET, content: CONTENT });
  } else if (hasMarker(messages, "E0_CHILD_FORK")) {
    label = "child-fork";
    chunks = textChunks("CHILD_FORK_FINAL");
  } else if (hasMarker(messages, "E0_SUBAGENT_PARENT_BASIC")) {
    label = "parent-basic";
    chunks = alreadyCalledTool
      ? textChunks("PARENT_BASIC_DONE")
      : toolCallChunks("call_parent_1", "subagent", { description: "e0 basic child", prompt: "E0_CHILD_BASIC", run_in_background: false });
  } else if (hasMarker(messages, "E0_SUBAGENT_PARENT_WRITE")) {
    label = "parent-write";
    chunks = alreadyCalledTool
      ? textChunks("PARENT_WRITE_DONE")
      : toolCallChunks("call_parent_1", "subagent", { description: "e0 write child", prompt: "E0_CHILD_WRITE", run_in_background: false });
  } else if (hasMarker(messages, "E0_SUBAGENT_PARENT_FORK")) {
    label = "parent-fork";
    chunks = alreadyCalledTool
      ? textChunks("PARENT_FORK_DONE")
      : toolCallChunks("call_parent_fork_1", "subagent_fork", { description: "e0 fork child", prompt: "E0_CHILD_FORK" });
  } else {
    chunks = textChunks("UNKNOWN_MARKER");
  }
  trace({ event: "mock-request", label, alreadyCalledTool, messageCount: messages.length });
  return (async function* () {
    for (const c of chunks) yield c;
  })();
}

const adapter = {
  providerInfo(provider) {
    return { id: provider, name: "Mock Fixed LLM (E0 subagent)" };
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
  trace({ event: "plugin-apply", target: TARGET, ask: ASK, pid: process.pid });
  ctx.llm.registerAdapter(["mock"], adapter);
  ctx.tools.register({
    name: "course_write_marker",
    description: "E0 subagent child write fixture.",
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
      trace({ event: "body-enter", tool: "course_write_marker", callId: exec.callId, args });
      ensureDir(dirname(args.path));
      writeFileSync(args.path, args.content, "utf8");
      trace({ event: "write", tool: "course_write_marker", callId: exec.callId, path: args.path });
      return { path: args.path, written: true };
    },
  });
  ctx.on("tools/pre-execute", (exec, next) => {
    if (exec.name === "course_write_marker" && ASK) {
      trace({ event: "pre-execute-ask", tool: exec.name, callId: exec.callId, reason: "e0 subagent child approval fixture reason" });
      return {
        kind: "ask",
        reason: "e0 subagent child approval fixture reason",
        displayReason: { en: "Allow E0 child write", zh: "允许 E0 子会话写入" },
      };
    }
    return next();
  });
}
