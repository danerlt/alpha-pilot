import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { ReconciliationPanel } from "./ReconciliationPanel";

describe("ReconciliationPanel", () => {
  it("渲染对账状态栏", async () => {
    sessionStorage.setItem("ap.mock.authed", "1");
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <ReconciliationPanel />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("持仓与挂单对账")).toBeInTheDocument();
  });
});
