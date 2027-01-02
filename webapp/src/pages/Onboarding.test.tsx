import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import Onboarding from "./Onboarding";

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
});
