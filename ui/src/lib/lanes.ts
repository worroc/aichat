import { createContext, useContext, type CSSProperties } from "react";
import type { Role } from "../api/client";

/** The orchestrator's per-cluster colors (--c0 .. --c5 in styles.css); silk pink is kept for humans. */
const LANES = 6;

/** Lane index per agent name, for the namespace on screen. Empty outside a namespace. */
export type LaneMap = ReadonlyMap<string, number>;

export const LaneContext = createContext<LaneMap>(new Map());

/** Provider per agent name ("claude", "codex", ...), for the namespace on screen. Empty outside a namespace. */
export type ProviderMap = ReadonlyMap<string, string>;

export const ProviderContext = createContext<ProviderMap>(new Map());

/**
 * Lanes for a namespace: its agents sorted by name, each the next of six colors,
 * so up to six agents never share one and an agent keeps its color on every page.
 */
export function buildLanes(names: string[]): LaneMap {
  const agents = [...new Set(names)].filter((n) => !isHuman(n)).sort();
  return new Map(agents.map((n, i) => [n, i % LANES]));
}

export function isHuman(name: string, role?: Role): boolean {
  return role === "human" || name.startsWith("human-");
}

function hashLane(name: string): number {
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + ch.charCodeAt(0)) | 0;
  return Math.abs(hash) % LANES;
}

/** A stable color for a sender: humans are silk pink, agents take their namespace lane (a hash when unknown). */
export function laneColor(lanes: LaneMap, name: string, role?: Role): string {
  if (isHuman(name, role)) return "var(--silk-text)";
  return `var(--c${lanes.get(name) ?? hashLane(name)})`;
}

/** Returns a function that gives the inline style setting --lane for a sender. */
export function useLaneStyle(): (name: string, role?: Role) => CSSProperties {
  const lanes = useContext(LaneContext);
  return (name, role) => ({ "--lane": laneColor(lanes, name, role) }) as CSSProperties;
}
