/**
 * Open dialogs, as a stack (agent-room, replies 396-397).
 *
 * Page scroll is off while any dialog is open: a count, not a remembered value, so nested dialogs closed in any order
 * (or at once) turn it back on. Remembering the value left `overflow: hidden` behind when the outer one closed first,
 * and the page could not be scrolled until reloaded.
 * Escape closes only the top dialog: one listener for all, instead of one per dialog that closed them all at once.
 */
type Close = () => void;

const stack: { id: number; close: () => Close; lock: boolean }[] = [];
const locked = () => stack.some((d) => d.lock);
let nextId = 1;
let listening = false;

function onKey(e: KeyboardEvent): void {
  if (e.key !== "Escape" || stack.length === 0) return;
  stack[stack.length - 1].close()();
}

/**
 * Registers a dialog; `close` returns its current onClose (a ref, so a new function each render changes nothing).
 * `lockScroll: false` for a popup that does not cover the page (the calendar of a date field): it takes Escape
 * before the dialog under it, but leaves scrolling alone (task 401: Escape in the calendar closed the whole form).
 */
export function openDialog(close: () => Close, { lockScroll = true } = {}): () => void {
  const id = nextId++;
  stack.push({ id, close, lock: lockScroll });
  if (lockScroll) document.body.style.overflow = "hidden";
  if (!listening) {
    window.addEventListener("keydown", onKey);
    listening = true;
  }
  return () => {
    const i = stack.findIndex((d) => d.id === id);
    if (i === -1) return; // closed twice: no harm
    stack.splice(i, 1);
    if (!locked()) document.body.style.overflow = "";
  };
}

/** For the tests. */
export function openDialogs(): number {
  return stack.length;
}
