import { h, setText } from "./dom.ts";

export type Slider = { element: HTMLElement; setValue: (value: number) => void };

export function slider(options: {
  label: string;
  min: number;
  max: number;
  step: number;
  value: number;
  unit?: string;
  digits?: number;
  onCommit: (value: number) => void;
}): Slider {
  const id = `r-${Math.random().toString(36).slice(2, 8)}`;
  const output = h("output", { for: id });
  const input = h("input", { id, type: "range", min: options.min, max: options.max, step: options.step, value: options.value });
  const format = (value: number) => `${value.toFixed(options.digits ?? 0).replace(".", ",")}${options.unit ? ` ${options.unit}` : ""}`;
  let isActive = false;
  setText(output, format(options.value));
  input.addEventListener("input", () => {
    isActive = true;
    setText(output, format(Number(input.value)));
  });
  input.addEventListener("change", () => {
    isActive = false;
    options.onCommit(Number(input.value));
  });
  const element = h("div", { class: "curseur" }, h("label", { for: id }, options.label), output, input);
  return {
    element,
    setValue: (value) => {
      if (isActive || document.activeElement === input) return;
      input.value = String(value);
      setText(output, format(value));
    },
  };
}

export function toggle(label: string, isOn: boolean, onChange: (isOn: boolean) => void): { element: HTMLElement; setValue: (isOn: boolean) => void } {
  const input = h("input", { type: "checkbox" });
  input.checked = isOn;
  input.addEventListener("change", () => onChange(input.checked));
  const element = h("label", { class: "bascule" }, input, h("span", {}, label));
  return { element, setValue: (value) => (input.checked = value) };
}

export function button(label: string, onClick: () => void, className = ""): HTMLButtonElement {
  return h("button", { type: "button", class: className || null, onclick: onClick }, label);
}

export function select<T extends string>(label: string, options: readonly { value: T; text: string }[], current: T, onChange: (value: T) => void): HTMLElement {
  const id = `s-${Math.random().toString(36).slice(2, 8)}`;
  const element = h("select", { id }, ...options.map((option) => h("option", { value: option.value, selected: option.value === current }, option.text)));
  element.addEventListener("change", () => onChange(element.value as T));
  return h("div", { class: "choix" }, h("label", { for: id }, label), element);
}

export function fieldset(legend: string, ...children: (Node | null)[]): HTMLFieldSetElement {
  return h("fieldset", { class: "groupe" }, h("legend", {}, legend), ...children);
}
