import type { LayoutBox, PackedBox, Placement } from '../../types'

/**
 * Pure geometry for editing a box layout by hand. No DOM or three.js, so `node --test`
 * can exercise it. Engine coordinates (cm): x along the box length, y along its width,
 * z up; a position is the unit's corner nearest the box origin. The wall clearance is 0.
 *
 * These checks give instant feedback while editing; the server repeats them (plus weight
 * and capacity) when the layout is saved.
 */

export type Vec3 = [number, number, number]
export type DraftBox = Pick<PackedBox, 'box_type_id' | 'box_code' | 'box_name' | 'dimensions_cm' | 'placements'>

const EPS = 1e-6
/** Positions are kept to 0.001 cm, the precision the server stores. */
const round = (value: number) => Math.round(value * 1000) / 1000

function overlaps1d(a: number, al: number, b: number, bl: number) {
  return a < b + bl - EPS && b < a + al - EPS
}

function footprintOverlap(p: Placement, q: Placement) {
  const dx = Math.min(p.position[0] + p.dimensions[0], q.position[0] + q.dimensions[0]) - Math.max(p.position[0], q.position[0])
  const dy = Math.min(p.position[1] + p.dimensions[1], q.position[1] + q.dimensions[1]) - Math.max(p.position[1], q.position[1])
  return Math.max(0, dx) * Math.max(0, dy)
}

function intersects(p: Placement, q: Placement) {
  return [0, 1, 2].every(axis => overlaps1d(p.position[axis], p.dimensions[axis], q.position[axis], q.dimensions[axis]))
}

type Point = [number, number]

/** Convex hull, counter-clockwise (monotone chain). */
function hull(points: Point[]): Point[] {
  const sorted = [...new Map(points.map(p => [p.join(','), p])).values()].sort((a, b) => a[0] - b[0] || a[1] - b[1])
  if (sorted.length <= 2) return sorted
  const cross = (o: Point, a: Point, b: Point) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
  const half = (list: Point[]) => {
    const out: Point[] = []
    for (const point of list) {
      while (out.length >= 2 && cross(out[out.length - 2], out[out.length - 1], point) <= 1e-12) out.pop()
      out.push(point)
    }
    return out.slice(0, -1)
  }
  return [...half(sorted), ...half([...sorted].reverse())]
}

function insideHull(point: Point, shape: Point[]): boolean {
  if (!shape.length) return false
  if (shape.length === 1) return Math.abs(point[0] - shape[0][0]) <= EPS && Math.abs(point[1] - shape[0][1]) <= EPS
  if (shape.length === 2) {
    const [[ax, ay], [bx, by]] = shape
    const length = Math.hypot(bx - ax, by - ay)
    const within = point[0] >= Math.min(ax, bx) - EPS && point[0] <= Math.max(ax, bx) + EPS && point[1] >= Math.min(ay, by) - EPS && point[1] <= Math.max(ay, by) + EPS
    return within && Math.abs((bx - ax) * (point[1] - ay) - (by - ay) * (point[0] - ax)) <= EPS * Math.max(length, 1)
  }
  return shape.every(([ax, ay], index) => {
    const [bx, by] = shape[(index + 1) % shape.length]
    return (bx - ax) * (point[1] - ay) - (by - ay) * (point[0] - ax) >= -EPS * Math.max(Math.hypot(bx - ax, by - ay), 1)
  })
}

/**
 * Share of a hand-placed unit's base that must rest on the units below; the server's default.
 * The base's centre must also lie over those units, so nothing can tip over.
 */
export const DEFAULT_MIN_SUPPORT = 0.4

/** Why one unit cannot stay where it is, or null when it can. */
export function unitProblem(box: DraftBox, uid: string, minSupport = DEFAULT_MIN_SUPPORT): string | null {
  const p = box.placements.find(item => item.uid === uid)
  if (!p) return null
  if (p.position.some((origin, axis) => origin < -EPS || origin + p.dimensions[axis] > box.dimensions_cm[axis] + EPS)) {
    return 'Sticks out of the box.'
  }
  const others = box.placements.filter(q => q.uid !== uid)
  const hit = others.find(q => intersects(p, q))
  if (hit) return `Overlaps ${hit.name}.`
  if (p.position[2] > EPS) {
    let covered = 0
    const corners: Point[] = []
    for (const q of others) {
      if (Math.abs(q.position[2] + q.dimensions[2] - p.position[2]) > EPS) continue
      const x0 = Math.max(p.position[0], q.position[0]), x1 = Math.min(p.position[0] + p.dimensions[0], q.position[0] + q.dimensions[0])
      const y0 = Math.max(p.position[1], q.position[1]), y1 = Math.min(p.position[1] + p.dimensions[1], q.position[1] + q.dimensions[1])
      if (x1 - x0 <= 1e-9 || y1 - y0 <= 1e-9) continue
      if (q.fragile) return `Rests on ${q.name}, which is fragile.`
      covered += (x1 - x0) * (y1 - y0)
      corners.push([x0, y0], [x1, y0], [x0, y1], [x1, y1])
    }
    const base = p.dimensions[0] * p.dimensions[1]
    const share = Math.round((covered / base) * 100)
    if (covered < Math.min(1, minSupport) * base - EPS) {
      return `Only ${share}% of its base rests on the units below; at least ${Math.round(minSupport * 100)}% is needed.`
    }
    const centre: Point = [p.position[0] + p.dimensions[0] / 2, p.position[1] + p.dimensions[1] / 2]
    if (covered < base - EPS && !insideHull(centre, hull(corners))) return 'Its centre is not over the units below, so it could tip over.'
  }
  return null
}

/** Every unit of the box that cannot stay where it is, with the reason. */
export function layoutProblems(box: DraftBox, minSupport = DEFAULT_MIN_SUPPORT): Record<string, string> {
  const problems: Record<string, string> = {}
  for (const p of box.placements) {
    const reason = unitProblem(box, p.uid, minSupport)
    if (reason) problems[p.uid] = reason
  }
  return problems
}

function withPlacement(box: DraftBox, uid: string, change: Partial<Placement>): DraftBox {
  return { ...box, placements: box.placements.map(p => (p.uid === uid ? { ...p, ...change } : p)) }
}

/**
 * Height the unit comes to rest at: on the floor or on the highest unit under its footprint.
 * Units that lie entirely above the unit (for example the ones resting on it) are ignored.
 */
export function restingHeight(box: DraftBox, unit: Placement): number {
  const top = unit.position[2] + unit.dimensions[2]
  let z = 0
  for (const q of box.placements) {
    if (q.uid === unit.uid || q.position[2] >= top - EPS || footprintOverlap(unit, q) <= 1e-9) continue
    z = Math.max(z, q.position[2] + q.dimensions[2])
  }
  return round(z)
}

/** Apply gravity to one unit. */
export function drop(box: DraftBox, uid: string): DraftBox {
  const unit = box.placements.find(p => p.uid === uid)
  if (!unit) return box
  const position: Vec3 = [unit.position[0], unit.position[1], restingHeight(box, unit)]
  return withPlacement(box, uid, { position })
}

/**
 * Where a move along x (axis 0) or y (axis 1) stops. `snap`: the next wall or face of another
 * unit (aligning either side of the moved unit with it); otherwise a fixed `step` in cm.
 */
export function nextStop(box: DraftBox, unit: Placement, axis: 0 | 1, direction: 1 | -1, snap: boolean, step = 0.5): number {
  const origin = unit.position[axis], size = unit.dimensions[axis], limit = box.dimensions_cm[axis]
  const clamp = (value: number) => round(Math.min(Math.max(value, 0), Math.max(0, limit - size)))
  if (!snap) return clamp(origin + direction * step)
  const stops = new Set<number>([0, limit - size])
  for (const q of box.placements) {
    if (q.uid === unit.uid) continue
    const start = q.position[axis], end = start + q.dimensions[axis]
    for (const value of [start, end, start - size, end - size]) stops.add(round(value))
  }
  const ahead = [...stops].filter(value => value >= 0 - EPS && value <= limit - size + EPS && (direction > 0 ? value > origin + EPS : value < origin - EPS))
  if (!ahead.length) return clamp(origin)
  return clamp(direction > 0 ? Math.min(...ahead) : Math.max(...ahead))
}

/** Move one unit along x or y, then let it settle. */
export function nudge(box: DraftBox, uid: string, axis: 0 | 1, direction: 1 | -1, snap: boolean, step = 0.5): DraftBox {
  const unit = box.placements.find(p => p.uid === uid)
  if (!unit) return box
  const position = [...unit.position] as Vec3
  position[axis] = nextStop(box, unit, axis, direction, snap, step)
  return drop(withPlacement(box, uid, { position }), uid)
}

/**
 * Every orientation a unit may take, in a fixed order whatever way it is turned now, so
 * rotating cycles through all of them. Upright-only products keep their height.
 */
export function orientations(unit: Pick<Placement, 'dimensions' | 'rotation_allowed'>): Vec3[] {
  const [l, w, h] = unit.rotation_allowed === false
    ? [...unit.dimensions.slice(0, 2).sort((a, b) => b - a), unit.dimensions[2]]
    : [...unit.dimensions].sort((a, b) => b - a)
  const candidates: Vec3[] = unit.rotation_allowed === false
    ? [[l, w, h], [w, l, h]]
    : [[l, w, h], [l, h, w], [w, l, h], [w, h, l], [h, l, w], [h, w, l]]
  const seen = new Set<string>()
  return candidates.filter(dims => { const key = dims.join('×'); if (seen.has(key)) return false; seen.add(key); return true })
}

/** Turn a unit to its next allowed orientation, keeping it inside the box where possible, then let it settle. */
export function rotate(box: DraftBox, uid: string): DraftBox {
  const unit = box.placements.find(p => p.uid === uid)
  if (!unit) return box
  const options = orientations(unit)
  if (options.length < 2) return box
  const current = options.findIndex(dims => dims.every((value, axis) => Math.abs(value - unit.dimensions[axis]) < EPS))
  const dimensions = options[(current + 1) % options.length]
  const position = unit.position.map((origin, axis) => round(Math.max(0, Math.min(origin, box.dimensions_cm[axis] - dimensions[axis])))) as Vec3
  return drop(withPlacement(box, uid, { dimensions, position }), uid)
}

/** The draft as the server's layout payload. */
export function toLayout(boxes: DraftBox[]): LayoutBox[] {
  return boxes.map(box => ({
    box_type_id: box.box_type_id,
    placements: box.placements.map(p => ({ sku: p.sku, position: p.position, dimensions: p.dimensions })),
  }))
}
