import { describe, expect, it } from 'vitest'
import graphJson from '../test/fixtures/graph.json'
import { contractTerms, COLUMNS, describe as describeNode, focusSet, pathColumns, shortLabel, subLabel, type Graph } from './graphModel'
import { arc, layoutNetwork } from './networkLayout'

const graph = graphJson as unknown as Graph
const OSTRAVA = 'supplier:ostrava precision castings s r o'
const node = (id: string) => graph.nodes.find((n) => n.id === id)!

describe('graphModel (graph recorded from the real API)', () => {
  it('short labels: legal suffixes off suppliers, the material code for components', () => {
    expect(shortLabel(node(OSTRAVA))).toBe('Ostrava Precision Castings')
    expect(shortLabel(node('supplier:bharat steel plates pvt ltd'))).toBe('Bharat Steel Plates')
    expect(shortLabel(node('component:body material cast stainless cf8m'))).toBe('CF8M')
    expect(shortLabel(node('component:gk-118'))).toBe('GK-118')
  })

  it('focus on Ostrava lights the whole chain: both CNC machines → VB-2207 → CF8M → Ostrava → CTR-2025-021', () => {
    const f = focusSet(graph, OSTRAVA)
    expect([...f.nodes].sort()).toEqual([
      'component:body material cast stainless cf8m', 'contract:ctr-2025-021', 'machine:cnc-07', 'machine:cnc-11',
      'part:vb-2207', OSTRAVA,
    ])
    expect(f.links.size).toBe(5)
  })

  it('focus on a part reaches every supplier and contract behind it, and not the other parts', () => {
    const f = focusSet(graph, 'part:hx-4421')
    expect(f.nodes.has('contract:ctr-2026-009')).toBe(true)
    expect(f.nodes.has('part:vb-2207')).toBe(false)
  })

  it('contract terms and the info sentence come from the facts', () => {
    expect(contractTerms(node('contract:ctr-2025-021').props)).toBe('no renewal, 12-month warranty, ends 31 Mar 2027')
    const text = describeNode(graph, OSTRAVA)
    expect(text).toMatch(/^Supplier \(Czech Republic\)\. Supplies body material cast stainless CF8M under CTR-2025-021/)
    expect(describeNode(graph, 'machine:cnc-07')).toMatch(/porosity: 110/)
  })

  it('Path view: five columns in order, linked nodes kept near each other', () => {
    const cols = pathColumns(graph)
    expect(cols.map((c) => c[0].type)).toEqual(COLUMNS)
    expect(cols.flat()).toHaveLength(graph.nodes.length)
    // Contracts come in the same order as their suppliers, so the lines between the two columns never cross
    const supplierOf = (contract: string) => graph.links.find((l) => l.target === contract)!.source
    const order = cols[4].map((c) => cols[3].findIndex((s) => s.id === supplierOf(c.id)))
    expect(order).toEqual([...order].sort((x, y) => x - y))
    expect(subLabel(graph, node('machine:braze-02'))).toBe('leak, 54')
  })
})

describe('layoutNetwork', () => {
  it('places every node inside the box, the same way every time', () => {
    const a = layoutNetwork(graph, 1100, 560)
    const b = layoutNetwork(graph, 1100, 560)
    expect(a.nodes.map((n) => [n.x, n.y])).toEqual(b.nodes.map((n) => [n.x, n.y]))
    for (const n of a.nodes) {
      expect(n.x).toBeGreaterThanOrEqual(0)
      expect(n.x).toBeLessThanOrEqual(1100)
      expect(n.y).toBeGreaterThanOrEqual(0)
      expect(n.y).toBeLessThanOrEqual(560)
    }
  })

  it('bigger nodes have more links, and links are gentle curves', () => {
    const l = layoutNetwork(graph, 1100, 560)
    expect(l.byId.get('part:hx-4421')!.r).toBeGreaterThan(l.byId.get('machine:cnc-07')!.r)
    expect(arc({ x: 0, y: 0 }, { x: 100, y: 0 })).toBe('M0 0 Q50 12 100 0')
  })
})

describe('M12.1: entities the model found in documents', () => {
  const doc: Graph = {
    nodes: [
      { id: 'machine:st-20', type: 'machine', label: 'ST-20', links: 2, props: {}, sources: ['MFG-005.pdf'] },
      { id: 'material:4140 steel', type: 'material', label: '4140 steel', links: 1, props: {}, sources: ['MFG-005.pdf'] },
      { id: 'tool:boring bar', type: 'tool', label: 'Boring bar', links: 1, props: {}, sources: ['MFG-005.pdf'] },
    ],
    links: [
      { source: 'machine:st-20', target: 'material:4140 steel', type: 'related', props: { relations: ['cuts'] }, sources: ['MFG-005.pdf'] },
      { source: 'machine:st-20', target: 'tool:boring bar', type: 'related', props: { relations: ['uses', 'holds'] }, sources: ['MFG-005.pdf'] },
    ],
    counts: { nodes: 3, links: 2, by_type: {}, found: 3 },
    built_from: 'postgres',
  }

  it('puts the fact types first, then the others, and names them', async () => {
    const { columnsOf, typeName } = await import('./graphModel')
    expect(columnsOf(doc)).toEqual(['machine', 'material', 'tool'])
    expect([typeName('material'), typeName('tool', true)]).toEqual(['Material', 'Tools'])
    expect(pathColumns(doc).map((c) => c.map((n) => n.label))).toEqual([['ST-20'], ['4140 steel'], ['Boring bar']])
  })

  it('describes an entity from the words of its document links', () => {
    expect(describeNode(doc, 'machine:st-20')).toBe('Machine. Cuts 4140 steel; uses, holds Boring bar. Found in 1 document.')
    expect(describeNode(doc, 'tool:boring bar')).toBe('Tool. ST-20 uses, holds it. Found in 1 document.')
  })
})
