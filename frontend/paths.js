// Reconstruct one shortest incoming path per node from server distances.
export function impactPaths(edges, projection) {
  const distances = new Map(Object.entries(projection.impact))
  distances.set(projection.root, 0)
  const next = new Map()
  for (const e of edges) {
    if (
      projection.relationships.includes(e.type) &&
      distances.get(e.source) === distances.get(e.target) + 1 &&
      !next.has(e.source)
    )
      next.set(e.source, e.target)
  }
  return [...next.keys()]
    .sort((a, b) => distances.get(b) - distances.get(a))
    .slice(0, 100)
    .map((id) => {
      const path = [id]
      while (next.has(id)) {
        id = next.get(id)
        path.push(id)
      }
      return path
    })
    .filter((path) => path.at(-1) === projection.root)
}
