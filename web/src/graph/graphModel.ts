/**
 * The knowledge graph from GET /graph: machines → parts → components → suppliers → contracts.
 * Pure helpers for both views (Network and Path), tested on a graph recorded from the real API.
 */
/** The fact-table types, plus (M12.1) any type the model found in a document: material, tool, procedure, ... */
export type NodeType = string
export type LinkType = string

export type GraphNode = { id: string; type: NodeType; label: string; links: number; props: Record<string, unknown>; sources: string[] }
export type GraphLink = { source: string; target: string; type: LinkType; props: Record<string, unknown>; sources: string[] }
export type Graph = {
  nodes: GraphNode[]
  links: GraphLink[]
  counts: { nodes: number; links: number; by_type: Record<string, number>; found?: number }
  built_from: string
}

/** Left to right: the order a question walks the graph in. */
export const COLUMNS: NodeType[] = ['machine', 'part', 'component', 'supplier', 'contract']
const TYPE_NAMES_KNOWN: Record<string, [string, string]> = {
  machine: ['Machine', 'Machines'], part: ['Part', 'Parts'], component: ['Component', 'Components'],
  supplier: ['Supplier', 'Suppliers'], contract: ['Contract', 'Contracts'],
}
/** "Machine" / "Machines"; a type the model found: "material" → "Material" / "Materials". */
export function typeName(type: NodeType, plural = false): string {
  const known = TYPE_NAMES_KNOWN[type]
  if (known) return known[plural ? 1 : 0]
  const word = type.charAt(0).toUpperCase() + type.slice(1).replace(/_/g, ' ')
  return plural ? word + 's' : word
}
/** The columns of this graph: the fact-table types first, then the others (alphabetical), only those present. */
export function columnsOf(graph: Graph): NodeType[] {
  const present = new Set(graph.nodes.map((n) => n.type))
  return [...COLUMNS.filter((t) => present.has(t)), ...[...present].filter((t) => !COLUMNS.includes(t)).sort()]
}
export const LINK_NAMES: Record<string, string> = {
  has_defects_on: 'has defects on', uses: 'uses', supplied_by: 'supplied by', under_contract: 'under contract',
  related: 'linked in a document',
}
export const LINK_COLORS: Record<string, string> = {
  has_defects_on: 'var(--edge-defects)', uses: 'var(--edge-uses)', supplied_by: 'var(--edge-supplied)',
  under_contract: 'var(--edge-contract)', related: 'var(--edge-related)',
}
export const linkColor = (type: LinkType) => LINK_COLORS[type] ?? 'var(--edge-related)'
/** The words of a document link ("uses, is cooled by"), or the fixed name of a fact link. */
export function linkWords(link: GraphLink): string {
  const words = link.props.relations
  return Array.isArray(words) && words.length ? words.join(', ') : (LINK_NAMES[link.type] ?? link.type)
}

const LEGAL = /,?\s+(pvt\.?\s+ltd\.?|inc\.?|gmbh|s\.?\s?r\.?\s?o\.?|ltd\.?|llc|ag)$/i

/** A label short enough for a node: "Ostrava Precision Castings s.r.o." → "Ostrava Precision Castings",
 *  "Body material cast stainless CF8M" → "CF8M". */
export function shortLabel(node: Pick<GraphNode, 'type' | 'label'>): string {
  if (node.type === 'supplier') return node.label.replace(LEGAL, '').trim()
  if (node.type === 'component') {
    const codes = node.label.split(/\s+/).filter((w) => /\d/.test(w) && /[A-Z]/.test(w))
    return codes.length ? codes[codes.length - 1] : node.label
  }
  return node.label
}

/** Everything upstream and downstream of a node: the chain a question about it would walk. */
export function focusSet(graph: Graph, id: string): { nodes: Set<string>; links: Set<number> } {
  const nodes = new Set([id])
  const links = new Set<number>()
  const walk = (from: string, forward: boolean) => {
    graph.links.forEach((l, i) => {
      const [a, b] = forward ? [l.source, l.target] : [l.target, l.source]
      if (a !== from || links.has(i)) return
      links.add(i)
      nodes.add(b)
      walk(b, forward)
    })
  }
  walk(id, true)
  walk(id, false)
  return { nodes, links }
}

const byId = (graph: Graph) => new Map(graph.nodes.map((n) => [n.id, n]))
/** Mid-sentence names: "Body material cast stainless CF8M" → "body material cast stainless CF8M"; codes stay. */
const inSentence = (label: string) => (/^[A-Z][a-z]/.test(label) && /\s/.test(label) ? label[0].toLowerCase() + label.slice(1) : label)
const names = (list: GraphNode[]) => list.map((n) => (n.type === 'component' ? inSentence(n.label) : n.label)).join(', ')

function neighbours(graph: Graph, id: string, type: LinkType, forward: boolean): GraphNode[] {
  const nodes = byId(graph)
  return graph.links
    .filter((l) => l.type === type && (forward ? l.source : l.target) === id)
    .map((l) => nodes.get(forward ? l.target : l.source))
    .filter((n): n is GraphNode => Boolean(n))
}

function date(iso: unknown): string {
  if (typeof iso !== 'string') return ''
  const d = new Date(iso + 'T00:00:00Z')
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
}

/** A contract's terms in a few words: "no renewal, 12-month warranty, ends 31 Mar 2027". */
export function contractTerms(props: Record<string, unknown>): string {
  const parts = [props.has_renewal_clause ? 'renews' : 'no renewal']
  if (props.has_warranty_clause === false) parts.push('no warranty')
  else if (typeof props.warranty_months === 'number') parts.push(`${props.warranty_months}-month warranty`)
  if (props.end_date) parts.push(`ends ${date(props.end_date)}`)
  return parts.join(', ')
}

/** Defects a machine recorded, worst first: "porosity, 110". */
export function defectSummary(graph: Graph, id: string): string {
  const totals = new Map<string, number>()
  for (const l of graph.links) {
    if (l.source !== id || l.type !== 'has_defects_on') continue
    for (const [kind, n] of Object.entries((l.props.defect_types as Record<string, number>) ?? {})) {
      totals.set(kind, (totals.get(kind) ?? 0) + n)
    }
  }
  const [top] = [...totals.entries()].sort((a, b) => b[1] - a[1])
  return top ? `${top[0]}, ${top[1]}` : ''
}

/** The small grey line under a node in the Path view. */
export function subLabel(graph: Graph, node: GraphNode): string {
  if (node.type === 'machine') return defectSummary(graph, node.id)
  if (node.type === 'supplier') return typeof node.props.country === 'string' ? node.props.country : ''
  if (node.type === 'contract') return contractTerms(node.props)
  if (node.type === 'component' && shortLabel(node) !== node.label) return node.label
  return ''
}

/** The info panel's sentence about one entity, from its links and properties only. */
export function describe(graph: Graph, id: string): string {
  const node = byId(graph).get(id)
  if (!node) return ''
  const docs = `Found in ${node.sources.length} document${node.sources.length === 1 ? '' : 's'}.`
  const hasFacts = graph.links.some((l) => l.type !== 'related' && (l.source === id || l.target === id))
  if (!hasFacts) return `${typeName(node.type)}. ${documentLinks(graph, id) || 'No links.'} ${docs}` // M12.1
  switch (node.type) {
    case 'machine': {
      const parts = neighbours(graph, id, 'has_defects_on', true)
      const top = defectSummary(graph, id)
      return `Machine. Defects recorded on ${names(parts)}${top ? ` (most often ${top.replace(', ', ': ')})` : ''}. ${docs}`
    }
    case 'part': {
      const machines = neighbours(graph, id, 'has_defects_on', false)
      const parts = neighbours(graph, id, 'uses', true)
      return `Part. Uses ${names(parts) || 'no listed components'}; defects recorded on ${names(machines) || 'no machine'}. ${docs}`
    }
    case 'component': {
      const parts = neighbours(graph, id, 'uses', false)
      const suppliers = neighbours(graph, id, 'supplied_by', true)
      return `Component of ${names(parts)}, supplied by ${names(suppliers) || 'no named supplier'}. ${docs}`
    }
    case 'supplier': {
      const country = typeof node.props.country === 'string' ? ` (${node.props.country})` : ''
      const comps = neighbours(graph, id, 'supplied_by', false)
      const contracts = neighbours(graph, id, 'under_contract', true)
      const terms = contracts.map((c) => `${c.label} (${contractTerms(c.props)})`).join(', ')
      return `Supplier${country}. Supplies ${names(comps)}${terms ? ` under ${terms}` : ''}. ${docs}`
    }
    case 'contract': {
      const suppliers = neighbours(graph, id, 'under_contract', false)
      return `Contract with ${names(suppliers) || 'an unnamed supplier'}: ${contractTerms(node.props)}. ${docs}`
    }
  }
  return `${typeName(node.type)}. ${documentLinks(graph, id) || 'No links.'} ${docs}`
}

/** M12.1: "Uses TSC pump; part of Haas ST-20." from the document links of one entity. */
function documentLinks(graph: Graph, id: string): string {
  const nodes = byId(graph)
  const out: string[] = []
  for (const l of graph.links) {
    if (l.type !== 'related') continue
    if (l.source === id && nodes.get(l.target)) out.push(`${linkWords(l)} ${nodes.get(l.target)!.label}`)
    else if (l.target === id && nodes.get(l.source)) out.push(`${nodes.get(l.source)!.label} ${linkWords(l)} it`)
  }
  const shown = out.slice(0, 6).map((t, i) => (i === 0 ? t.charAt(0).toUpperCase() + t.slice(1) : t))
  return shown.length ? shown.join('; ') + (out.length > 6 ? `; and ${out.length - 6} more.` : '.') : ''
}

/**
 * The Path view: one column per type, left to right. Inside a column, nodes sit near the nodes they link to on
 * the left (average position), so lines cross as little as possible.
 */
export function pathColumns(graph: Graph): GraphNode[][] {
  const columns: GraphNode[][] = []
  const rank = new Map<string, number>()
  columnsOf(graph).forEach((type, c) => {
    const here = graph.nodes.filter((n) => n.type === type)
    const score = (n: GraphNode) => {
      const left = graph.links.filter((l) => l.target === n.id && rank.has(l.source)).map((l) => rank.get(l.source) as number)
      return left.length ? left.reduce((a, b) => a + b, 0) / left.length : Number.MAX_SAFE_INTEGER
    }
    const sorted = c === 0
      ? [...here].sort((a, b) => a.label.localeCompare(b.label))
      : [...here].sort((a, b) => score(a) - score(b) || a.label.localeCompare(b.label))
    sorted.forEach((n, i) => rank.set(n.id, i))
    columns.push(sorted)
  })
  // Machines: order them by the part they point at, now that parts have their places
  const partRank = (m: GraphNode) => {
    const ranks = graph.links.filter((l) => l.source === m.id).map((l) => rank.get(l.target) ?? 0)
    return ranks.length ? Math.min(...ranks) : 0
  }
  columns[0]?.sort((a, b) => partRank(a) - partRank(b) || a.label.localeCompare(b.label))
  return columns
}
