/** 策略实验室页面 —— 契约 v1 展示与回滚确认 */
import { describe, expect, it } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { HttpResponse, http } from "msw";
import { server } from "@/test/setup";
import Lab from "./Lab";

function renderLab() {
  sessionStorage.setItem("ap.mock.authed", "1");
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Lab />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Lab 契约 v1 展示", () => {
  it("展示候选来源、历史验证、当前上线/灰度版本和学习记录分类", async () => {
    renderLab();
    expect(await screen.findByText("趋势跟随 v2：ATR 动态止损倍数 2.2→2.8", {}, { timeout: 8000 })).toBeInTheDocument();
    expect(screen.getAllByText("自动生成").length).toBeGreaterThan(0);
    expect(screen.getAllByText("人工提交").length).toBeGreaterThan(0);
    expect(screen.getByText("历史验证 待验证")).toBeInTheDocument();
    expect(screen.getAllByText("当前上线版本").length).toBeGreaterThan(0);
    expect(screen.getAllByText("当前灰度版本").length).toBeGreaterThan(0);
    expect(screen.getAllByText("版本 10").length).toBeGreaterThan(0);
    expect(screen.getAllByText("版本 12").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/上一版本 8/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/触发 manual_promote/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/审批 admin/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/同一标的的现货和永续一起进入灰度/).length).toBeGreaterThan(0);
    expect(screen.getByText(/暂停自进化不会改变急停状态/)).toBeInTheDocument();

    const spot = await screen.findByTestId("learning-SPOT-BTCUSDT", {}, { timeout: 8000 });
    expect(within(spot).getByText("加密货币")).toBeInTheDocument();
    expect(within(spot).getByText("现货")).toBeInTheDocument();
    expect(within(spot).getByText("多")).toBeInTheDocument();
    expect(within(spot).queryByText(/资金费用/)).toBeNull();
    expect(within(spot).queryByText(/杠杆/)).toBeNull();
    expect(within(spot).queryByText(/保证金/)).toBeNull();
    expect(within(spot).queryByText(/强平价/)).toBeNull();
    expect(within(spot).queryByText(/资金费率/)).toBeNull();

    const perp = screen.getByTestId("learning-USDM_PERP-SOLUSDT");
    expect(within(perp).getByText("永续")).toBeInTheDocument();
    expect(within(perp).getByText("空")).toBeInTheDocument();
    expect(within(perp).getByTestId("funding-fee")).toHaveTextContent("资金费用");
    expect(within(perp).getByText("决策理由缺失")).toBeInTheDocument();

    const hk = screen.getByTestId("learning-SPOT-0700HKUSDT");
    expect(within(hk).getByText("港股代币")).toBeInTheDocument();
    expect(within(hk).queryByText(/资金费用/)).toBeNull();
  });

  it("回滚确认展示 Q9 文案，且请求带 slot", async () => {
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post("/api/lab/versions/rollback", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          success: true,
          code: "0",
          message: "ok",
          data: { trading_mode: "testnet", live: null, canary: null },
        });
      }),
    );
    renderLab();
    const rollbackBtn = await screen.findByRole("button", { name: "回滚参数版本" }, { timeout: 8000 });
    await userEvent.click(rollbackBtn);
    expect(await screen.findByText(/回滚只影响之后的决策，不改写已有持仓的止损止盈/)).toBeInTheDocument();
    const confirm = screen.getByRole("button", { name: "确认回滚" });
    expect(confirm).toBeDisabled();
    await userEvent.click(screen.getByLabelText("canary 灰度槽"));
    await userEvent.type(screen.getByLabelText("原因"), "灰度表现变差");
    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);
    await waitFor(() => expect(body).toMatchObject({ slot: "canary", reason: "灰度表现变差" }));
  });
});
