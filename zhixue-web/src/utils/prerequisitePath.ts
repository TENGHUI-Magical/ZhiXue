import type { GraphNode, GraphEdge } from "../api/course";
import type { WeakestKp } from "../api/portrait";

type Evidence = { kpId: string; mastery: number; sampleCount: number };
type Path = { ids: string[]; evidence: Evidence | null };

/** 沿先修边逆向广度优先搜索，保留到同一知识点的最短路径。 */
export function prerequisitePath(
  active: string, nodes: GraphNode[], edges: GraphEdge[], weakest: WeakestKp[]
): Path | null {
  const ids = new Set(nodes.map(node => node.id).filter(Boolean));
  if (!active || !ids.has(active)) return null;
  const parents = new Map<string, string[]>();
  for (const { source, target, relation } of edges) {
    if (relation !== "PREREQ" || !source || !target || !ids.has(source) || !ids.has(target)) continue;
    if (!parents.has(target)) parents.set(target, []);
    parents.get(target)!.push(source);
  }
  const paths = new Map([[active, [active]]]);
  for (const [current, path] of paths) {
    if (path.length >= 4) continue;
    for (const parent of (parents.get(current) ?? []).sort()) {
      if (!paths.has(parent)) paths.set(parent, [parent, ...path]);
    }
  }
  const candidates: Evidence[] = [];
  for (const { kpId, mastery, sampleCount } of weakest) {
    if (!kpId || kpId === active || !paths.has(kpId)) continue;
    if (typeof mastery !== "number" || !(mastery >= 0 && mastery <= 1)
        || sampleCount == null || !Number.isSafeInteger(sampleCount) || sampleCount < 3) continue;
    candidates.push({ kpId, mastery, sampleCount });
  }
  // 同分时优先更近的先修点，再按编号稳定排序。没有足够证据时只给一条直接关系。
  const evidence = candidates.sort((a, b) => a.mastery - b.mastery ||
    paths.get(a.kpId)!.length - paths.get(b.kpId)!.length || a.kpId.localeCompare(b.kpId))[0];
  if (evidence) return { ids: paths.get(evidence.kpId)!, evidence };
  const direct = (parents.get(active) ?? []).find(id => id !== active);
  return direct ? { ids: [direct, active], evidence: null } : null;
}
