type Attributes = Record<string, string | number | boolean | null | undefined | EventListener>;
type Child = Node | string | null | undefined | false;

export function h<K extends keyof HTMLElementTagNameMap>(tag: K, attributes: Attributes = {}, ...children: Child[]): HTMLElementTagNameMap[K] {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value === null || value === undefined || value === false) continue;
    if (typeof value === "function") {
      element.addEventListener(name.replace(/^on/, "").toLowerCase(), value);
    } else if (value === true) {
      element.setAttribute(name, "");
    } else {
      element.setAttribute(name, String(value));
    }
  }
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    element.append(child);
  }
  return element;
}

export function setText(element: Element | null, text: string): void {
  if (element && element.textContent !== text) element.textContent = text;
}

export function byId<T extends HTMLElement>(root: ParentNode, id: string): T {
  const element = root.querySelector<T>(`#${id}`);
  if (!element) throw new Error(`élément manquant : ${id}`);
  return element;
}

export function segmented<T extends string>(
  label: string,
  options: readonly { value: T; text: string }[],
  current: T,
  onPick: (value: T) => void,
): HTMLElement {
  const group = h("div", { class: "segments", role: "radiogroup", "aria-label": label });
  const buttons = options.map((option) =>
    h("button", { type: "button", role: "radio", "aria-checked": option.value === current ? "true" : "false", "data-valeur": option.value, onclick: () => onPick(option.value) }, option.text),
  );
  group.append(...buttons);
  return group;
}

export function markSegment(group: HTMLElement, value: string): void {
  group.querySelectorAll<HTMLButtonElement>("button").forEach((button) => button.setAttribute("aria-checked", button.dataset.valeur === value ? "true" : "false"));
}
