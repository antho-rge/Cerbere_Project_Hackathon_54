export type Placement = "droite" | "gauche" | "haut" | "bas" | "cache";

export type Box = { x: number; y: number; w: number; h: number };

export type LabelItem = {
  id: string;
  x: number;
  y: number;
  symbolW: number;
  symbolH: number;
  labelW: number;
  labelH: number;
  priority: number;
  isMandatory?: boolean;
};

const GAP = 4;
const CANDIDATES: readonly Exclude<Placement, "cache">[] = ["droite", "gauche", "haut", "bas"];

export function symbolBox(item: LabelItem): Box {
  return { x: item.x - item.symbolW / 2, y: item.y - item.symbolH / 2, w: item.symbolW, h: item.symbolH };
}

export function labelBox(item: LabelItem, placement: Exclude<Placement, "cache">): Box {
  const halfW = item.symbolW / 2;
  const halfH = item.symbolH / 2;
  switch (placement) {
    case "droite":
      return { x: item.x + halfW + GAP, y: item.y - halfH, w: item.labelW, h: item.labelH };
    case "gauche":
      return { x: item.x - halfW - GAP - item.labelW, y: item.y - halfH, w: item.labelW, h: item.labelH };
    case "haut":
      return { x: item.x - item.labelW / 2, y: item.y - halfH - GAP - item.labelH, w: item.labelW, h: item.labelH };
    case "bas":
      return { x: item.x - item.labelW / 2, y: item.y + halfH + GAP, w: item.labelW, h: item.labelH };
  }
}

export function overlaps(a: Box, b: Box): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

function inside(box: Box, bounds: Box): boolean {
  return box.x >= bounds.x && box.y >= bounds.y && box.x + box.w <= bounds.x + bounds.w && box.y + box.h <= bounds.y + bounds.h;
}

export function placeLabels(items: readonly LabelItem[], bounds: Box, fixed: readonly Box[] = []): Map<string, Placement> {
  const result = new Map<string, Placement>();
  const taken: Box[] = [...fixed];
  const ordered = [...items].sort((a, b) => b.priority - a.priority || a.id.localeCompare(b.id));
  const symbols = new Map(items.map((item) => [item.id, symbolBox(item)]));
  for (const item of ordered) {
    const others = [...symbols].filter(([id]) => id !== item.id).map(([, box]) => box);
    const isFree = (box: Box) => !taken.some((other) => overlaps(box, other)) && !others.some((other) => overlaps(box, other));
    const choice = CANDIDATES.find((placement) => {
      const box = labelBox(item, placement);
      return inside(box, bounds) && isFree(box);
    });
    const placement = choice ?? (item.isMandatory ? bestEffort(item, bounds) : "cache");
    result.set(item.id, placement);
    if (placement !== "cache") taken.push(labelBox(item, placement));
  }
  return result;
}

function bestEffort(item: LabelItem, bounds: Box): Exclude<Placement, "cache"> {
  return CANDIDATES.find((placement) => inside(labelBox(item, placement), bounds)) ?? "droite";
}
