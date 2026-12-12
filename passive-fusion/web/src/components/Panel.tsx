import type { ReactNode } from "react";

/** Framed panel with corner brackets and a "NN // TITLE" header. */
export function Panel(props: {
  code: string;
  title: string;
  right?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section className={"panel " + (props.className ?? "")}>
      <header className="panel-head">
        <h2>
          <span className="panel-code">{props.code}</span>
          <span className="panel-sep">//</span>
          {props.title}
        </h2>
        {props.right && <div className="panel-tools">{props.right}</div>}
      </header>
      <div className="panel-body">{props.children}</div>
    </section>
  );
}

export function Btn(props: {
  on?: boolean;
  kind?: "accent" | "danger" | "ghost";
  title?: string;
  disabled?: boolean;
  onClick?: () => void;
  type?: "button" | "submit";
  children: ReactNode;
  pressed?: boolean;
  id?: string;
  className?: string;
}) {
  const cls = ["btn", props.kind ?? "", props.on ? "on" : "", props.className ?? ""].join(" ").trim();
  return (
    <button
      id={props.id}
      type={props.type ?? "button"}
      className={cls}
      title={props.title}
      disabled={props.disabled}
      aria-pressed={props.pressed}
      onClick={props.onClick}
    >
      {props.children}
    </button>
  );
}
