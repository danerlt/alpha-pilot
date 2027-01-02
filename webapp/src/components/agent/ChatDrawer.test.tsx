/** Pilot 抽屉：多轮草稿 Diff、未保存不能送实验室、实验室入口失败原因 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { HttpResponse, http } from "msw";
import { ChatDrawer } from "./ChatDrawer";
import { streamAgentChat } from "@/api/agentStream";
import { server } from "@/test/setup";

vi.mock("@/api/agentStream", async () => {
  const actual = await vi.importActual<typeof import("@/api/agentStream")>("@/api/agentStream");
  return {
    ...actual,
    streamAgentChat: vi.fn(actual.streamAgentChat),
  };
});

function renderDrawer() {
  sessionStorage.removeItem("ap.pilot.session_id");
  return render(
    <MemoryRouter>
      <ChatDrawer open onClose={() => {}} />
    </MemoryRouter>,
  );
}

const AGENT_A = {
  id: 7,
  name: "智能体 A",
  status: "active",
  current_version_id: 21,
  created_by: 1,
  created_at: "2027-01-02T00:00:00Z",
  updated_at: "2027-01-02T00:00:00Z",
};
const AGENT_B = {
  id: 8,
  name: "智能体 B",
  status: "active",
  current_version_id: 22,
  created_by: 1,
  created_at: "2027-01-02T00:00:00Z",
  updated_at: "2027-01-02T00:00:00Z",
};

function stubTwoAgents() {
  server.use(
    http.get("/api/agent/trading-agents", async () =>
      HttpResponse.json({
        success: true,
        code: "0",
        message: "ok",
        data: [AGENT_A, AGENT_B],
      }),
    ),
    http.get("/api/agent/trading-agents/:id", async ({ params }) => {
      const agent = Number(params.id) === 8 ? AGENT_B : AGENT_A;
      return HttpResponse.json({
        success: true,
        code: "0",
        message: "ok",
        data: {
          ...agent,
          current_version: null,
          memories: [],
          memory_note: "记忆独立保存，不属于某一个智能体版本。",
        },
      });
    }),
  );
}


describe("ChatDrawer 交易智能体构建器", () => {
  beforeEach(() => {
    vi.mocked(streamAgentChat).mockClear();
  });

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

  it("选中已保存智能体后可生成提案并展示 Diff 与影子验证说明", async () => {
    const user = userEvent.setup();
    stubTwoAgents();
    renderDrawer();
    const select = await screen.findByTestId("agent-select");
    await user.selectOptions(select, "7");
    expect(await screen.findByTestId("proposal-panel")).toBeInTheDocument();
    expect(screen.getByText(/params_only_prompt_not_replayed/)).toBeInTheDocument();
    await user.click(screen.getByTestId("propose-version"));
    await user.click(screen.getByText("确认"));
    expect(await screen.findByTestId("proposal-31")).toBeInTheDocument();
    expect(screen.getByText("根据回放证据收紧止损。")).toBeInTheDocument();
    expect(screen.getByText("thesis")).toBeInTheDocument();
    await user.click(screen.getByTestId("discard-proposal-31"));
    await user.click(screen.getByText("确认"));
    await waitFor(() => expect(screen.queryByTestId("proposal-31")).toBeNull());
  });

  it("确认提案遇到过期时提示重新生成", async () => {
    const user = userEvent.setup();
    stubTwoAgents();
    server.use(
      http.post("/api/agent/proposals/:id/accept", async () =>
        HttpResponse.json({
          success: false,
          code: "400009",
          message: "提案基准版本已过期，请重新生成",
          data: null,
        }),
      ),
    );
    renderDrawer();
    const select = await screen.findByTestId("agent-select");
    await user.selectOptions(select, "7");
    await user.click(await screen.findByTestId("propose-version"));
    await user.click(screen.getByText("确认"));
    await screen.findByTestId("proposal-31");
    await user.click(screen.getByTestId("accept-proposal-31"));
    await user.click(screen.getByText("确认"));
    expect(await screen.findByTestId("drawer-error")).toHaveTextContent("提案已过期，请重新生成");
  });

  it("切换智能体时立即清空旧提案，避免残留展示", async () => {
    const user = userEvent.setup();
    stubTwoAgents();
    renderDrawer();
    const select = await screen.findByTestId("agent-select");
    await user.selectOptions(select, "7");
    await user.click(await screen.findByTestId("propose-version"));
    await user.click(screen.getByText("确认"));
    expect(await screen.findByTestId("proposal-31")).toBeInTheDocument();
    server.use(
      http.get("/api/agent/trading-agents/:id/proposals", async ({ params }) => {
        if (Number(params.id) === 8) {
          await new Promise((resolve) => setTimeout(resolve, 400));
          return HttpResponse.json({ success: true, code: "0", message: "ok", data: [] });
        }
        return HttpResponse.json({
          success: true,
          code: "0",
          message: "ok",
          data: [{
            id: 31,
            agent_id: 7,
            status: "draft",
            rationale: "根据回放证据收紧止损。",
            spec_diff: [],
            params_diff: [],
          }],
        });
      }),
    );
    await user.selectOptions(select, "8");
    expect(screen.queryByTestId("proposal-31")).toBeNull();
    expect(await screen.findByTestId("proposal-panel")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByTestId("proposal-31")).toBeNull());
  });

  it("绑定智能体 A 后切换到 B，再次对话不带旧 session_id", async () => {
    const user = userEvent.setup();
    stubTwoAgents();
    renderDrawer();
    const select = await screen.findByTestId("agent-select");
    await waitFor(() => expect(select).toHaveDisplayValue("新建智能体"));
    await user.selectOptions(select, "7");
    await user.type(screen.getByPlaceholderText("输入问题或描述想构建的智能体…"), "先问 A");
    await user.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(sessionStorage.getItem("ap.pilot.session_id")).toBeTruthy(), { timeout: 4000 });
    const firstCall = vi.mocked(streamAgentChat).mock.calls.at(-1);
    expect(firstCall?.[2]?.agent_id).toBe(7);
    const oldSession = sessionStorage.getItem("ap.pilot.session_id");

    await user.selectOptions(select, "8");
    expect(sessionStorage.getItem("ap.pilot.session_id")).toBeNull();
    await user.type(screen.getByPlaceholderText("输入问题或描述想构建的智能体…"), "再问 B");
    await user.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(vi.mocked(streamAgentChat).mock.calls.length).toBeGreaterThan(1));
    const switched = vi.mocked(streamAgentChat).mock.calls.at(-1);
    expect(switched?.[2]?.agent_id).toBe(8);
    expect(switched?.[2]?.session_id ?? null).toBeNull();
    expect(switched?.[2]?.session_id).not.toBe(Number(oldSession));
  });

  it("切回新建智能体后发起对话不带旧 session_id", async () => {
    const user = userEvent.setup();
    stubTwoAgents();
    renderDrawer();
    const select = await screen.findByTestId("agent-select");
    await user.selectOptions(select, "7");
    await user.type(screen.getByPlaceholderText("输入问题或描述想构建的智能体…"), "先问 A");
    await user.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(sessionStorage.getItem("ap.pilot.session_id")).toBeTruthy(), { timeout: 4000 });

    await user.selectOptions(select, "");
    expect(sessionStorage.getItem("ap.pilot.session_id")).toBeNull();
    await user.type(screen.getByPlaceholderText("输入问题或描述想构建的智能体…"), "新建会话");
    await user.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(vi.mocked(streamAgentChat).mock.calls.length).toBeGreaterThan(1));
    const switched = vi.mocked(streamAgentChat).mock.calls.at(-1);
    expect(switched?.[2]?.agent_id ?? null).toBeNull();
    expect(switched?.[2]?.session_id ?? null).toBeNull();
  });

  it("保存新建智能体后刷新列表并保持选中", async () => {
    const user = userEvent.setup();
    renderDrawer();
    await user.click(screen.getByText("帮我生成一个 BTC/ETH 交易智能体草稿"));
    await screen.findByTestId("draft-card", {}, { timeout: 4000 });
    await user.click(screen.getByText("保存为新版本"));
    await user.click(screen.getByText("确认"));
    await waitFor(() => expect(screen.getByTestId("agent-select")).toHaveDisplayValue("BTC 趋势助手"));
  });
});
