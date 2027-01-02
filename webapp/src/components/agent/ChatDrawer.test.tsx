/** Pilot 抽屉：多轮草稿 Diff、未保存不能送实验室、实验室入口失败原因 */
import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { HttpResponse, http } from "msw";
import { ChatDrawer } from "./ChatDrawer";
import { server } from "@/test/setup";

function renderDrawer() {
  sessionStorage.removeItem("ap.pilot.session_id");
  return render(
    <MemoryRouter>
      <ChatDrawer open onClose={() => {}} />
    </MemoryRouter>,
  );
}

describe("ChatDrawer 交易智能体构建器", () => {
  it("对话生成草稿并展示 Diff，未保存时送入实验室不可用", async () => {
    const user = userEvent.setup();
    renderDrawer();
    await user.click(screen.getByText("帮我生成一个 BTC/ETH 交易智能体草稿"));
    expect(await screen.findByTestId("draft-card", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText("capital_quota")).toBeInTheDocument();
    expect(screen.getByTestId("submit-lab")).toBeDisabled();
  });

  it("保存后可以送入实验室，历史验证未通过时开始影子不可用", async () => {
    const user = userEvent.setup();
    renderDrawer();
    await user.click(screen.getByText("帮我生成一个 BTC/ETH 交易智能体草稿"));
    await screen.findByTestId("draft-card", {}, { timeout: 4000 });
    await user.click(screen.getByText("保存为新版本"));
    await user.click(screen.getByText("确认"));
    await waitFor(() => expect(screen.getByTestId("submit-lab")).not.toBeDisabled());
    await user.click(screen.getByTestId("submit-lab"));
    await user.click(screen.getByText("确认"));
    expect(await screen.findByTestId("lab-candidate")).toBeInTheDocument();
    expect(screen.getByText(/QUEUED/)).toBeInTheDocument();
    expect(screen.getByText("开始影子运行")).toBeDisabled();
  });

  it("实验室入口失败时展示服务端拒绝原因", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("/api/agent/trading-agent-versions/:id/submit-lab", async () =>
        HttpResponse.json({
          success: false,
          code: "400004",
          message: "权限不足",
          data: null,
        }),
      ),
    );
    renderDrawer();
    await user.click(screen.getByText("帮我生成一个 BTC/ETH 交易智能体草稿"));
    await screen.findByTestId("draft-card", {}, { timeout: 4000 });
    await user.click(screen.getByText("保存为新版本"));
    await user.click(screen.getByText("确认"));
    await waitFor(() => expect(screen.getByTestId("submit-lab")).not.toBeDisabled());
    await user.click(screen.getByTestId("submit-lab"));
    await user.click(screen.getByText("确认"));
    expect(await screen.findByTestId("drawer-error")).toHaveTextContent("权限不足");
  });
});
