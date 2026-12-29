import { describe, expect, it } from "vitest";
import { formatLimitPct, parsePctInput } from "./limits";

describe("parsePctInput", () => {
  it("输入 1 按 1% 解释，提交 0.01", () => {
    expect(parsePctInput("1")).toBe(0.01);
    expect(formatLimitPct(parsePctInput("1")!)).toBe("1.00%");
  });

  it("输入 0.5 按 0.5% 解释，提交 0.005", () => {
    expect(parsePctInput("0.5")).toBe(0.005);
    expect(formatLimitPct(parsePctInput("0.5")!)).toBe("0.50%");
  });

  it("输入 3 按 3% 解释，与契约 0.03 一致", () => {
    expect(parsePctInput("3")).toBe(0.03);
  });
});
