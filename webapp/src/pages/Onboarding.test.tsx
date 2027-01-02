import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import Onboarding from "./Onboarding";
import { onboardingApi } from "@/api/services";

function renderPage() {
  sessionStorage.setItem("ap.mock.authed", "1");
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Onboarding />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function openConfirmStep(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByText("4. 安全确认"));
  return screen.findByPlaceholderText("CONFIRM ONBOARDING TESTNET");
}

async function checkAllAcks(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByLabelText("已核对当前 trading_mode"));
  await user.click(screen.getByLabelText("已核对硬风控与未实现盈亏熔断红线"));
  await user.click(screen.getByLabelText("已了解合约 STOP_MARKET 与现货 STOP_LOSS_LIMIT 保护边界"));
  await user.click(screen.getByLabelText("已了解紧急熔断与 CRITICAL 对账异常仅人工恢复"));
}

describe("Onboarding C-0001/C-0004", () => {
  it("展示后端 trading_mode 与自检键名", async () => {
    renderPage();
    expect(await screen.findByText(/trading_mode = testnet/)).toBeInTheDocument();
  });

  it("切换步骤时清空确认口令", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByText("4. 安全确认"));
    const input = await screen.findByPlaceholderText("CONFIRM ONBOARDING TESTNET");
    await user.type(input, "CONFIRM ONBOARDING TESTNET");
    await user.click(screen.getByText("1. 运行模式核对"));
    await user.click(screen.getByText("4. 安全确认"));
    expect(await screen.findByPlaceholderText("CONFIRM ONBOARDING TESTNET")).toHaveValue("");
  });

  it("口令留空或错填时禁用提交且不会发送 expected", async () => {
    const user = userEvent.setup();
    const spy = vi.spyOn(onboardingApi, "complete");
    renderPage();
    const input = await openConfirmStep(user);
    const btn = screen.getByRole("button", { name: "提交完成确认" });
    expect(btn).toBeDisabled();
    await checkAllAcks(user);
    expect(btn).toBeDisabled();
    await user.click(btn);
    expect(spy).not.toHaveBeenCalled();

    await user.type(input, "WRONG PASSPHRASE");
    expect(btn).toBeDisabled();
    await user.click(btn);
    expect(spy).not.toHaveBeenCalled();
    spy.mockRestore();
  });

  it("清单勾选且口令完全一致时提交用户输入原文", async () => {
    const user = userEvent.setup();
    const spy = vi.spyOn(onboardingApi, "complete").mockResolvedValue({});
    renderPage();
    const input = await openConfirmStep(user);
    await checkAllAcks(user);
    await user.type(input, "CONFIRM ONBOARDING TESTNET");
    const btn = screen.getByRole("button", { name: "提交完成确认" });
    expect(btn).toBeEnabled();
    await user.click(btn);
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(1));
    expect(spy.mock.calls[0][0].confirmation).toBe("CONFIRM ONBOARDING TESTNET");
    spy.mockRestore();
  });
});
