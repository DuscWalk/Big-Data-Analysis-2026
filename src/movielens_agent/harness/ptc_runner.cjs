"use strict";

const vm = require("node:vm");
const mod = require("node:module");
const readline = require("node:readline");

const MAX_SOURCE_CHARS = 16384;
const MAX_RESULT_BYTES = 512 * 1024;
const DEFAULT_STEP_TIMEOUT_MS = 5000;

function writeMessage(obj) {
  process.stdout.write(JSON.stringify(obj) + "\n");
}

/**
 * Fallback TypeScript type-stripper for Node < 22.13 (local dev convenience).
 * On Node 22.13+ (CI & Huawei Cloud), Node's built-in Amaro/SWC `stripTypeScriptTypes` is used.
 */
function fallbackStripTypes(code) {
  // Remove interface and type alias declarations, plus simple `: Type` annotations and `as Type`.
  let out = code;
  // Strip `interface Name { ... }` blocks (non-nested braces).
  out = out.replace(/^\s*interface\s+[A-Za-z_$][\w$]*(?:\s*<[^>]*>)?\s*\{[^{}]*\}\s*;?/gm, "");
  // Strip `type Name = ...;`
  out = out.replace(/^\s*type\s+[A-Za-z_$][\w$]*(?:\s*<[^>]*>)?\s*=\s*[^;\n]+;?/gm, "");
  // Strip variable/param type annotations like `: string[]`, `: Record<string, unknown>`, `: Summary[]`
  out = out.replace(
    /(\b(?:const|let|var)\s+[A-Za-z_$][\w$]*)\s*:\s*(?:Record<[^>=]+>|Array<[^>=]+>|[A-Za-z_$][\w$]*(?:\[\])*)(?=\s*=)/g,
    "$1"
  );
  // Strip function parameter annotations `(x: string, y: number)` and return types `): Promise<Summary[]>`
  out = out.replace(
    /(\(\s*[A-Za-z_$][\w$]*)\s*:\s*(?:Record<[^>)]+>|Array<[^>)]+>|[A-Za-z_$][\w$]*(?:\[\])*)/g,
    "$1"
  );
  out = out.replace(
    /(\)\s*):\s*(?:Promise<[^>]+>|Record<[^>]+>|Array<[^>]+>|[A-Za-z_$][\w$]*(?:\[\])*)(?=\s*(?:\{|=>))/g,
    "$1"
  );
  // Strip `as Type` assertions
  out = out.replace(/\s+as\s+(?:Record<[^;,\)\]}]+>|Array<[^;,\)\]}]+>|[A-Za-z_$][\w$]*(?:\[\])*)/g, "");
  return out;
}

function compileTypeScript(source) {
  if (typeof source !== "string" || !source.trim()) {
    throw new Error("TypeScript program source must be a non-empty string");
  }
  if (source.length > MAX_SOURCE_CHARS) {
    throw new Error(`TypeScript program exceeds ${MAX_SOURCE_CHARS} character limit`);
  }
  const wrapped = `async function __ptc_main__() {\n${source}\n}`;
  let js;
  if (typeof mod.stripTypeScriptTypes === "function") {
    js = mod.stripTypeScriptTypes(wrapped, { mode: "transform" });
  } else {
    js = fallbackStripTypes(wrapped);
  }
  const expr = `(${js})()`;
  // Compile eagerly to verify syntax before any side effect or tool execution.
  const script = new vm.Script(expr, { filename: "program.ts" });
  return { js, script };
}

const BOOTSTRAP_SOURCE = `
(function (__bridgeCall, __bridgeFinish) {
  "use strict";
  let __nextId = 1;
  const __pending = new Map();
  const __logs = [];
  let __logBytes = 0;

  function __format(arg) {
    if (typeof arg === "string") return arg;
    try {
      return JSON.stringify(arg);
    } catch {
      return String(arg);
    }
  }

  const __console = Object.freeze({
    log(...args) {
      if (__logs.length >= 50 || __logBytes >= 4096) return;
      const line = args.map(__format).join(" ").slice(0, 512);
      __logs.push(line);
      __logBytes += line.length;
    },
    info(...args) { __console.log(...args); },
    warn(...args) { __console.log(...args); },
    error(...args) { __console.log(...args); },
  });

  function evaluate(genre) {
    if (typeof genre !== "string" || !genre) {
      return Promise.reject(new TypeError("evaluate(genre) expects a non-empty string"));
    }
    const id = __nextId++;
    return new Promise((resolve, reject) => {
      __pending.set(id, { resolve, reject });
      __bridgeCall(id, genre);
    });
  }

  function __deliver(id, ok, payload) {
    const entry = __pending.get(id);
    if (!entry) return;
    __pending.delete(id);
    if (ok) {
      try {
        entry.resolve(JSON.parse(payload));
      } catch {
        entry.reject(new Error("Invalid JSON returned from host tool"));
      }
    } else {
      entry.reject(new Error(String(payload)));
    }
  }

  function __watch(promise) {
    Promise.resolve(promise).then(
      (value) => {
        if (value === undefined) {
          __bridgeFinish(false, "Program returned undefined; return a JSON-serializable summary", JSON.stringify(__logs));
          return;
        }
        let encoded;
        try {
          encoded = JSON.stringify(value);
        } catch {
          __bridgeFinish(false, "Program return value is not JSON-serializable", JSON.stringify(__logs));
          return;
        }
        if (typeof encoded !== "string") {
          __bridgeFinish(false, "Program return value is not JSON-serializable", JSON.stringify(__logs));
          return;
        }
        __bridgeFinish(true, encoded, JSON.stringify(__logs));
      },
      (err) => {
        const msg = err && typeof err === "object" && "message" in err ? String(err.message) : String(err);
        __bridgeFinish(false, msg || "Runtime error", JSON.stringify(__logs));
      }
    );
  }

  Object.defineProperty(globalThis, "evaluate", {
    value: evaluate,
    writable: false,
    enumerable: true,
    configurable: false,
  });
  Object.defineProperty(globalThis, "console", {
    value: __console,
    writable: false,
    enumerable: true,
    configurable: false,
  });
  for (const name of [
    "process", "require", "module", "exports", "global", "Buffer",
    "fetch", "setTimeout", "setInterval", "setImmediate", "clearTimeout",
    "clearInterval", "clearImmediate", "queueMicrotask"
  ]) {
    Object.defineProperty(globalThis, name, {
      value: undefined,
      writable: false,
      enumerable: false,
      configurable: false,
    });
  }
  return { __deliver, __watch };
})
`;

function runCheck() {
  let raw = "";
  process.stdin.setEncoding("utf8");
  process.stdin.on("data", (chunk) => {
    raw += chunk;
    if (raw.length > MAX_SOURCE_CHARS * 2 + 4096) {
      writeMessage({ ok: false, error: "Input too large" });
      process.exit(0);
    }
  });
  process.stdin.on("end", () => {
    try {
      const req = JSON.parse(raw);
      compileTypeScript(req.source);
      writeMessage({ ok: true, engine: typeof mod.stripTypeScriptTypes === "function" ? "node-strip-types" : "fallback" });
    } catch (err) {
      writeMessage({ ok: false, error: err && err.message ? String(err.message) : String(err) });
    }
  });
}

function runExecute() {
  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  let started = false;
  let finished = false;
  let hooks = null;

  function finish(ok, payload, logsJson) {
    if (finished) return;
    finished = true;
    rl.close();
    if (ok && Buffer.byteLength(payload, "utf8") > MAX_RESULT_BYTES) {
      writeMessage({ type: "done", ok: false, error: `Return payload exceeds ${MAX_RESULT_BYTES} bytes` });
      return;
    }
    writeMessage({
      type: "done",
      ok,
      ...(ok ? { value_json: payload } : { error: payload }),
      logs_json: logsJson || "[]",
    });
  }

  process.on("beforeExit", () => {
    if (started && !finished) {
      finish(false, "Program terminated without resolving its return value", "[]");
    }
  });

  rl.on("line", (line) => {
    if (!line.trim()) return;
    let msg;
    try {
      msg = JSON.parse(line);
    } catch {
      finish(false, "Protocol error: malformed JSON from host", "[]");
      return;
    }

    if (!started) {
      started = true;
      if (msg.type !== "start") {
        finish(false, "Protocol error: expected start message", "[]");
        return;
      }
      const stepTimeout = Number.isFinite(msg.step_timeout_ms) && msg.step_timeout_ms > 0
        ? Math.min(msg.step_timeout_ms, 30000)
        : DEFAULT_STEP_TIMEOUT_MS;
      try {
        const { script } = compileTypeScript(msg.source);
        const sandbox = Object.create(null);
        const ctx = vm.createContext(sandbox, {
          name: "ptc-sandbox",
          codeGeneration: { strings: false, wasm: false },
        });
        const init = new vm.Script(BOOTSTRAP_SOURCE, { filename: "bootstrap.js" }).runInContext(ctx, {
          timeout: 2000,
        });
        hooks = init(
          (id, genre) => {
            if (!finished) {
              writeMessage({ type: "call", id, genre });
            }
          },
          (ok, payload, logsJson) => {
            finish(ok, payload, logsJson);
          }
        );
        const userPromise = script.runInContext(ctx, { timeout: stepTimeout });
        hooks.__watch(userPromise);
      } catch (err) {
        const detail = err && err.message ? String(err.message) : String(err);
        finish(false, detail, "[]");
      }
      return;
    }

    if (msg.type === "result" && hooks && !finished) {
      hooks.__deliver(msg.id, Boolean(msg.ok), msg.ok ? msg.value_json : msg.error);
    }
  });
}

const mode = process.argv[2];
if (mode === "--check") {
  runCheck();
} else if (mode === "--run") {
  runExecute();
} else {
  writeMessage({ ok: false, error: "Usage: ptc_runner.cjs --check | --run" });
  process.exit(2);
}
