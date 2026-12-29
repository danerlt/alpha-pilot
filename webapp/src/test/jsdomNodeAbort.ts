/**
 * jsdom 测试环境：保留 Node 的 AbortSignal / AbortController。
 * jsdom 的 AbortSignal.timeout 返回值不是 Node fetch / MSW RequestInit 所校验的 AbortSignal，
 * 在较新的 Node 上会让心跳请求测试失败。产品代码仍使用全局 AbortSignal.timeout。
 */
import type { Environment } from "vitest/environments";
import { builtinEnvironments } from "vitest/environments";

function restoreNodeAbort(target: Record<string, unknown> | Window, AbortControllerCtor: typeof AbortController, AbortSignalCtor: typeof AbortSignal) {
  Object.defineProperty(target, "AbortController", {
    configurable: true,
    writable: true,
    value: AbortControllerCtor,
  });
  Object.defineProperty(target, "AbortSignal", {
    configurable: true,
    writable: true,
    value: AbortSignalCtor,
  });
}

const environment: Environment = {
  name: "jsdom",
  transformMode: "web",
  async setup(global, options) {
    const NodeAbortController = global.AbortController;
    const NodeAbortSignal = global.AbortSignal;
    const result = await builtinEnvironments.jsdom.setup(global, options);
    restoreNodeAbort(global as Record<string, unknown>, NodeAbortController, NodeAbortSignal);
    if (global.window) {
      restoreNodeAbort(global.window, NodeAbortController, NodeAbortSignal);
    }
    return result;
  },
};

export default environment;
