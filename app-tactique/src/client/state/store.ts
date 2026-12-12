export type Listener<T> = (state: T, previous: T) => void;

export class Store<T extends object> {
  private state: T;
  private readonly listeners = new Set<Listener<T>>();

  constructor(initial: T) {
    this.state = initial;
  }

  get(): T {
    return this.state;
  }

  set(patch: Partial<T>): void {
    const previous = this.state;
    this.state = { ...previous, ...patch };
    for (const listener of this.listeners) listener(this.state, previous);
  }

  subscribe(listener: Listener<T>): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  select<K>(pick: (state: T) => K, onChange: (value: K) => void): () => void {
    let last = pick(this.state);
    onChange(last);
    return this.subscribe((state) => {
      const next = pick(state);
      if (next === last) return;
      last = next;
      onChange(next);
    });
  }
}
