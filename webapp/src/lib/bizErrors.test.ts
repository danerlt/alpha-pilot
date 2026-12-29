import { describe, expect, it } from "vitest";
import { ApiError } from "@/api/client";
import { cancelErrorMessage } from "./bizErrors";

describe("cancelErrorMessage", () => {
  it("优先展示后端返回的 message", () => {
    expect(cancelErrorMessage(new ApiError(200, "订单不可撤销", "600018"))).toBe("订单不可撤销");
    expect(cancelErrorMessage(new ApiError(200, "订单已成交，无法撤销", "600018"))).toBe("订单已成交，无法撤销");
  });

  it("600018 没有 message 时提示订单不可撤销", () => {
    expect(cancelErrorMessage(new ApiError(200, "", "600018"))).toBe("订单不可撤销");
  });

  it("400005 没有 message 时提示订单不存在", () => {
    expect(cancelErrorMessage(new ApiError(200, "", "400005"))).toBe("订单不存在，无法撤销");
  });
});
