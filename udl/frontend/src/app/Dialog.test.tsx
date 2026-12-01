import { act, render } from "@testing-library/react";
import { useRef, useState } from "react";
import { describe, expect, it } from "vitest";

import { Dialog } from "./Dialog";

function Harness({ dropOpener }: { dropOpener: boolean }) {
  const [open, setOpen] = useState(false);
  const [opener, setOpener] = useState(true);
  const returnFocus = useRef<HTMLButtonElement>(null);
  return (
    <main id="main" tabIndex={-1}>
      {opener && (
        <button type="button" ref={returnFocus} onClick={() => setOpen(true)}>
          Open
        </button>
      )}
      <Dialog open={open} title="Example" onClose={() => setOpen(false)} returnFocus={returnFocus}>
        <button
          type="button"
          onClick={() => {
            if (dropOpener) setOpener(false); // a refresh removed the row the opener was in
            setOpen(false);
          }}
        >
          Done
        </button>
      </Dialog>
    </main>
  );
}

describe("Dialog", () => {
  it("returns focus to the control that opened it", () => {
    const { getByText } = render(<Harness dropOpener={false} />);
    act(() => getByText("Open").click());
    expect(document.activeElement?.textContent).toBe("Done");
    act(() => getByText("Done").click());
    expect(document.activeElement?.textContent).toBe("Open");
  });

  it("continues from <main> when that control is gone", () => {
    const { getByText } = render(<Harness dropOpener />);
    act(() => getByText("Open").click());
    act(() => getByText("Done").click());
    expect(document.activeElement?.id).toBe("main");
  });
});
