import type { AnnouncedDrone, TrackState } from "../../shared/protocol.ts";
import type { EventLog } from "../events.ts";
import { AnnouncedLinks, type CredibleLevel, type StationPosition } from "./announcedLinks.ts";
import { TrackHistoryBook, type LevelReading } from "./trackHistory.ts";
import { TrackMotionBook } from "./trackMotionBook.ts";
import { TrackWatcher, type StationLookup } from "./trackWatcher.ts";

export type PublishContext = {
  stationAt: StationPosition;
  credibleLevelAt: CredibleLevel;
  stations: StationLookup;
  readings(track: TrackState): LevelReading[];
  withTruth(track: TrackState): TrackState;
  captureCount(trackId: string): number;
};

export class TrackPublisher {
  readonly motions = new TrackMotionBook();
  readonly links: AnnouncedLinks;
  readonly history = new TrackHistoryBook();
  readonly watcher: TrackWatcher;

  constructor(events: EventLog) {
    this.links = new AnnouncedLinks(events);
    this.watcher = new TrackWatcher(events);
  }

  step(now: number, measured: TrackState[], announced: AnnouncedDrone[], context: PublishContext): TrackState[] {
    this.links.step(measured, announced, context);
    this.motions.update(
      now,
      measured.map((track) => this.links.apply(track, announced)),
    );
    const published = this.publish(measured, announced, context);
    this.watcher.observe(published, context.stations);
    for (const track of published) this.history.record(now, context.withTruth(track), context.readings(track));
    this.history.prune(now, new Set(published.map((track) => track.trackId)));
    return published;
  }

  publish(measured: TrackState[], announced: AnnouncedDrone[], context: Pick<PublishContext, "captureCount">): TrackState[] {
    return measured.map((track) => ({
      ...this.links.apply(this.motions.decorate(track), announced),
      captureCount: context.captureCount(track.trackId),
    }));
  }

  reset(): void {
    this.motions.reset();
    this.links.reset();
    this.watcher.reset();
  }
}
