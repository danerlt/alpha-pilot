import { describe, expect, it } from "vitest";
import { fromWireTicker, type WireTicker } from "./wire";

const base: WireTicker = {
  symbol: "BTCUSDT",
  last_price: 68870,
  price_change_pct: 2.1,
  high_24h: 70000,
  low_24h: 67000,
  volume_24h: 1000,
  quote_volume_24h: 2000,
  mark_price: 68871,
  index_price: 68869,
  funding_rate: 0.0001,
  next_funding_time: "2026-12-29T16:00:00Z",
  open_interest: 83412,
};

describe("fromWireTicker", () => {
  it("响应缺少 market_type 时，永续请求仍展示合约字段", () => {
    const ticker = fromWireTicker(base, "USDM_PERP");
    expect(ticker.marketType).toBe("USDM_PERP");
    expect(ticker.markPrice).toBe(68871);
    expect(ticker.fundingRate).toBe(0.0001);
    expect(ticker.openInterest).toBe(83412);
  });

  it("现货请求忽略合约字段", () => {
    const ticker = fromWireTicker(base, "SPOT");
    expect(ticker.marketType).toBe("SPOT");
    expect(ticker.markPrice).toBeNull();
    expect(ticker.fundingRate).toBeNull();
    expect(ticker.openInterest).toBeNull();
  });
});
