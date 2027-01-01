import type { Chapter, GraphEdge, GraphNode } from "../api/course";

type NodeWithId = GraphNode & { id: string };
export const GRAPH_WIDTH = 1200;
export const GRAPH_HEIGHT = 620;

function grid(count: number, columns: number, margin: number, gapX: number, gapY: number) {
  const rows = Math.max(1, Math.ceil(count / columns));
  const width = (GRAPH_WIDTH - margin * 2 - gapX * (columns - 1)) / columns;
  const height = (GRAPH_HEIGHT - margin * 2 - gapY * (rows - 1)) / rows;
  return {
    width, height,
    x: (i: number) => margin + (i % columns) * (width + gapX),
    y: (i: number) => margin + Math.floor(i / columns) * (height + gapY)
  };
}

function truncate(text: string, space: number, fontSize: number) {
  const max = Math.max(8, Math.floor(space / fontSize));
  return text.length > max ? text.slice(0, max) + "…" : text;
}

/** 按主键分组、按教材章号排序。跳过无编号的绘图点，但保留原有章节入口和清单顺序。 */
export function layoutChapters(nodes: GraphNode[], meta: Map<number, Chapter>) {
  const groups = new Map<number, NodeWithId[]>();
  for (const node of nodes) {
    const key = node.chapterId;
    if (typeof key !== "number") continue;
    if (!groups.has(key)) groups.set(key, []);
    if (node.id) groups.get(key)!.push({ ...node, id: node.id });
  }
  const number = (id: number) => meta.get(id)?.chapterNo ?? id;
  const ids = [...groups.keys()].sort((a, b) => number(a) - number(b));
  const layout = grid(ids.length, Math.max(1, Math.min(4, ids.length)), 24, 16, 16);
  const { width, height } = layout;
  return ids.map((id, index) => {
    const chapter = meta.get(id);
    const title = chapter?.chapterNo != null && chapter.title ? " · " + chapter.title : "";
    const label = "第 " + number(id) + " 章" + title;
    return {
      id, label, shortLabel: truncate(label, width - 36, 16),
      nodes: groups.get(id)!.sort((a, b) => a.id.localeCompare(b.id)),
      x: layout.x(index), y: layout.y(index), width, height
    };
  });
}

export function graphPoints(
  chapters: ReturnType<typeof layoutChapters>, selected: number | null, weakIds: ReadonlySet<string>
) {
  const overview = selected == null;
  function point(node: NodeWithId, x: number, y: number, width: number) {
    const { id } = node;
    const name = node.name ?? id;
    const code = /^KP(\d{2})(\d{2})$/i.exec(id);
    return {
      id, name, codeText: code ? Number(code[1]) + "·" + code[2] : id,
      labelText: truncate(name, width - (overview ? 86 : 90), 14),
      x, y, labelX: x + 28, labelY: y + 5, r: overview ? 17 : 18,
      hitWidth: width - 54, weak: weakIds.has(id)
    };
  }

  if (overview) {
    return chapters.flatMap(chapter => chapter.nodes.slice(0, 3).map((node, i) =>
      point(node, chapter.x + 36, chapter.y + 100 + i * 64, chapter.width)
    ));
  }
  const nodes = chapters.find(c => c.id === selected)?.nodes ?? [];
  const layout = grid(nodes.length, nodes.length <= 6 ? 2 : 3, 32, 24, 18);
  const offsetY = Math.min(layout.height / 2, 46);
  return nodes.map((node, i) => point(node, layout.x(i) + 34, layout.y(i) + offsetY, layout.width));
}

export function graphLines(edges: GraphEdge[], points: ReturnType<typeof graphPoints>) {
  const byId = new Map(points.map(p => [p.id, p]));
  return edges.flatMap(({ source, target }, index) => {
    const from = source && byId.get(source);
    const to = target && byId.get(target);
    if (!from || !to) return [];
    return [{
      id: "edge-" + index, sourceId: from.id, targetId: to.id,
      x1: from.x, y1: from.y, x2: to.x, y2: to.y
    }];
  });
}

/** 邻接关系按全图计算，不能只看画布上显示的代表点。 */
export function neighbors(edges: GraphEdge[], active: string) {
  const result = new Set<string>();
  if (!active) return result;
  for (const { source, target } of edges) {
    if (source === active && target) result.add(target);
    if (target === active && source) result.add(source);
  }
  return result;
}
