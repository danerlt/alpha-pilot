import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import Risk from "./Risk";

describe("Risk 未实现盈亏卡片", () => {
  it("展示未实现盈亏硬风控与双模式共享提示", async () => {
    sessionStorage.setItem("ap.mock.authed", "1");
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Risk />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("未实现盈亏硬风控")).toBeInTheDocument();
    expect(screen.getByText("硬风控模板对当前账户双模式生效。")).toBeInTheDocument();
  });
});
