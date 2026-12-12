import { neighbourIndex } from "../state/navigation.ts";
import { h } from "./dom.ts";

export type TabSpec<T extends string> = { id: T; text: string };

export type TabBar<T extends string> = {
  element: HTMLElement;
  mark: (id: T) => void;
  counter: (id: T) => HTMLElement;
};

export function tabBar<T extends string>(label: string, prefix: string, tabs: readonly TabSpec<T>[], onPick: (id: T) => void, className: string): TabBar<T> {
  const counters = new Map<T, HTMLElement>();
  const buttons = tabs.map((tab) => {
    const counter = h("small", { class: "onglet-compte", "aria-hidden": "true" });
    counters.set(tab.id, counter);
    return h(
      "button",
      { type: "button", role: "tab", id: `${prefix}-${tab.id}`, "aria-controls": `${prefix}-panneau-${tab.id}`, "data-onglet": tab.id, onclick: () => onPick(tab.id) },
      h("span", {}, tab.text),
      counter,
    );
  });
  const element = h("div", { class: className, role: "tablist", "aria-label": label }, ...buttons);
  element.addEventListener("keydown", (event) => {
    const index = buttons.findIndex((button) => button === document.activeElement);
    if (index < 0) return;
    const next = neighbourIndex(index, buttons.length, event.key);
    if (next === null) return;
    event.preventDefault();
    buttons[next]!.focus();
    onPick(tabs[next]!.id);
  });
  const mark = (id: T) => {
    buttons.forEach((button, index) => {
      const isActive = tabs[index]!.id === id;
      button.setAttribute("aria-selected", isActive ? "true" : "false");
      button.tabIndex = isActive ? 0 : -1;
    });
  };
  return { element, mark, counter: (id) => counters.get(id)! };
}

export function asTabPanel(panel: HTMLElement, prefix: string, id: string): HTMLElement {
  panel.id = `${prefix}-panneau-${id}`;
  panel.setAttribute("role", "tabpanel");
  panel.setAttribute("aria-labelledby", `${prefix}-${id}`);
  return panel;
}
