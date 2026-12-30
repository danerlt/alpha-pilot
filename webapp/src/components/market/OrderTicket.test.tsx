/** 空头页默认 OPEN_LONG 时，只勾 Reduce-Only 必须能提交 BUY + REDUCE。 */
import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { HttpResponse, http } from "msw";
import { server } from "@/test/setup";
import type { Position } from "@/api/types";
import { OrderTicket } from "./OrderTicket";

const shortPos: Position = {
  id: "p_short",
  symbol: "BTCUSDT",
  side: "SHORT",
  qty: 0.02,
  entry: 68800,
  mark: 68863,
  pnl: 1,
  pnlPct: 0.1,
  marginPct: 2,
  sl: 70000,
  tp: 66000,
  age: "1h",
  strategy: "人工",
  marketType: "USDM_PERP",
  assetClass: "CRYPTO",
  markPrice: 68863,
  leverage: 3,
  marginMode: "ISOLATED",
  marginUsdt: 400,
  liquidationPrice: 75000,
  closeState: null,
  closeReason: null,
};

function renderTicket(position: Position) {
  sessionStorage.setItem("ap.mock.authed", "1");
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <OrderTicket
        symbol="BTCUSDT"
        price={68863}
        marketType="USDM_PERP"
        assetClass="CRYPTO"
        position={position}
      />
    </QueryClientProvider>,
  );
}

describe("OrderTicket Reduce-Only", () => {
  it("默认 OPEN_LONG + 持有空头 + 只勾 Reduce-Only 时确认可点，并提交 BUY + REDUCE", async () => {
    const user = userEvent.setup();
    let placed: Record<string, unknown> | null = null;
    server.use(
      http.post("/api/orders", async ({ request }) => {
        placed = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          success: true,
          code: "0",
          message: "ok",
          data: { order_id: 1, trace_id: "t", status: "FILLED", position_id: null, trade_id: null },
        });
      }),
    );

    renderTicket(shortPos);
    await waitFor(() => expect(screen.getByRole("button", { name: /提交/ })).not.toBeDisabled(), { timeout: 8000 });

    await user.click(screen.getByText("只减仓 Reduce-Only"));
    await user.click(screen.getByRole("button", { name: /提交/ }));

    const confirm = await screen.findByRole("button", { name: "确认下单" }, { timeout: 8000 });
    await waitFor(() => expect(confirm).not.toBeDisabled());
    await user.click(confirm);

    await waitFor(() => expect(placed).not.toBeNull());
    expect(placed).toMatchObject({ side: "BUY", intent: "REDUCE", reduce_only: true });
  });

  it("先点开空再勾 Reduce-Only 仍提交 BUY + REDUCE", async () => {
    const user = userEvent.setup();
    let placed: Record<string, unknown> | null = null;
    server.use(
      http.post("/api/orders", async ({ request }) => {
        placed = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          success: true,
          code: "0",
          message: "ok",
          data: { order_id: 1, trace_id: "t", status: "FILLED", position_id: null, trade_id: null },
        });
      }),
    );

    renderTicket(shortPos);
    await waitFor(() => expect(screen.getByRole("button", { name: /提交/ })).not.toBeDisabled(), { timeout: 8000 });
    await user.click(screen.getByRole("button", { name: "开空" }));
    await user.click(screen.getByText("只减仓 Reduce-Only"));
    await user.click(screen.getByRole("button", { name: /提交/ }));
    const confirm = await screen.findByRole("button", { name: "确认下单" }, { timeout: 8000 });
    await waitFor(() => expect(confirm).not.toBeDisabled());
    await user.click(confirm);
    await waitFor(() => expect(placed).not.toBeNull());
    expect(placed).toMatchObject({ side: "BUY", intent: "REDUCE", reduce_only: true });
  });
});
