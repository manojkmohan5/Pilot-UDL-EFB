import { afterEach, describe, expect, it, vi } from "vitest";
import { reloadWhenIdle } from "./registerServiceWorker";

afterEach(() => { document.body.innerHTML = ""; vi.useRealTimers(); });

describe("loading a new release in an open page", () => {
  it("reloads at once when nobody is typing", () => {
    const reload = vi.fn();
    reloadWhenIdle(document, reload);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("waits until a note being typed loses focus", () => {
    vi.useFakeTimers();
    document.body.innerHTML = '<textarea aria-label="Your note"></textarea><button>Save note</button>';
    const note = document.querySelector("textarea")!;
    note.focus();
    const reload = vi.fn();
    reloadWhenIdle(document, reload);
    expect(reload).not.toHaveBeenCalled();

    (document.querySelector("button") as HTMLButtonElement).focus(); // focus leaves the note
    vi.runAllTimers();
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("keeps waiting while focus moves to another field", () => {
    vi.useFakeTimers();
    document.body.innerHTML = '<input id="a"><input id="b">';
    (document.getElementById("a") as HTMLInputElement).focus();
    const reload = vi.fn();
    reloadWhenIdle(document, reload);
    (document.getElementById("b") as HTMLInputElement).focus();
    vi.runAllTimers();
    expect(reload).not.toHaveBeenCalled();
  });
});
