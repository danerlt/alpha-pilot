import { describe, expect, it } from "vitest";
import { buildMarketStreamQuery } from "./marketStream";

describe("buildMarketStreamQuery", () => {
  it("订阅 /ws/market 时带上 market_type", () => {
    const params = new URLSearchParams(buildMarketStreamQuery("BTCUSDT", "USDM_PERP", "tok"));
    expect(params.get("symbol")).toBe("BTCUSDT");
    expect(params.get("market_type")).toBe("USDM_PERP");
    expect(params.get("token")).toBe("tok");
  });

  it("现货订阅使用 SPOT", () => {
    const params = new URLSearchParams(buildMarketStreamQuery("BTCUSDT", "SPOT"));
    expect(params.get("market_type")).toBe("SPOT");
  });
});
