import { describe, expect, it, vi } from "vitest";
import { claimDeviceCopies, type DeviceCopyStorage } from "./deviceOwner";

function storage(owner: string | null) {
  const state = { owner, cleared: 0 };
  const api: DeviceCopyStorage = {
    readOwner: () => state.owner,
    writeOwner: (next) => { state.owner = next; },
    clearCopies: vi.fn(async () => { state.cleared += 1; }),
  };
  return { state, api };
}

describe("device copies on a shared iPad", () => {
  it("removes the previous account's saved manuals when another account signs in", async () => {
    const { state, api } = storage("p-100");
    expect(await claimDeviceCopies("P-200", api)).toBe(true);
    expect(state.cleared).toBe(1);
    expect(state.owner).toBe("p-200");
  });

  it("keeps them when the same pilot signs in again after the session expired", async () => {
    const { state, api } = storage("p-100");
    expect(await claimDeviceCopies("P-100", api)).toBe(false);
    expect(state.cleared).toBe(0);
  });

  it("treats copies with no recorded owner as another account's", async () => {
    const { state, api } = storage(null);
    expect(await claimDeviceCopies("P-100", api)).toBe(true);
    expect(state.cleared).toBe(1);
  });

  it("does not record the new owner when the copies could not be removed", async () => {
    const { state, api } = storage("p-100");
    api.clearCopies = vi.fn(async () => { throw new Error("blocked"); });
    await expect(claimDeviceCopies("P-200", api)).rejects.toThrow("blocked");
    expect(state.owner).toBe("p-100");
  });
});
