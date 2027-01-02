// Operator indices follow the OPM file order: M1, M2, C1, C2.
export const algorithms = [
  { positions: [[40, 90], [196, 90], [118, 90], [274, 90]], edges: [[0, 2], [2, 1], [1, 3]], outputs: [3] },
  { positions: [[40, 55], [185, 90], [40, 125], [265, 90]], edges: [[0, 1], [2, 1], [1, 3]], outputs: [3] },
  { positions: [[40, 55], [150, 125], [40, 125], [265, 90]], edges: [[2, 1], [0, 3], [1, 3]], outputs: [3] },
  { positions: [[40, 55], [150, 125], [150, 55], [265, 90]], edges: [[0, 2], [2, 3], [1, 3]], outputs: [3] },
  { positions: [[40, 55], [40, 125], [175, 55], [175, 125]], edges: [[0, 2], [1, 3]], outputs: [2, 3] },
  { positions: [[40, 90], [185, 90], [185, 45], [185, 135]], edges: [[0, 2], [0, 1], [0, 3]], outputs: [2, 1, 3] },
  { positions: [[40, 45], [185, 90], [185, 45], [185, 135]], edges: [[0, 2]], outputs: [2, 1, 3] },
  { positions: [[185, 45], [185, 115], [185, 80], [185, 150]], edges: [], outputs: [0, 2, 1, 3] },
];

export const operatorDisplayOrder = [0, 2, 1, 3];
export const operatorDisplayNames = ['OP1', 'OP3', 'OP2', 'OP4'];
const ns = 'http://www.w3.org/2000/svg';

function element(name, attributes, text) {
  const node = document.createElementNS(ns, name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

export function renderAlgorithm(svg, algorithm, feedback, selected) {
  const { positions, edges, outputs } = algorithms[algorithm];
  const description = [
    `アルゴリズム ${algorithm}`,
    ...edges.map(([from, to]) => `${operatorDisplayNames[from]}から${operatorDisplayNames[to]}`),
    `出力: ${outputs.map((i) => operatorDisplayNames[i]).join('、')}`,
    `OP1のフィードバック ${feedback}`,
  ].join('。');
  svg.setAttribute('aria-label', description);
  svg.replaceChildren();

  const defs = element('defs', {});
  const marker = element('marker', { id: 'arrow', viewBox: '0 0 8 8', refX: '7', refY: '4', markerWidth: '6', markerHeight: '6', orient: 'auto' });
  marker.append(element('path', { d: 'M 0 0 L 8 4 L 0 8 Z', class: 'arrow-head' }));
  defs.append(marker);
  svg.append(defs);

  for (const [from, to] of edges) {
    const [x1, y1] = positions[from];
    const [x2, y2] = positions[to];
    const start = x1 + 23;
    const end = x2 - 23;
    const middle = (start + end) / 2;
    svg.append(element('path', {
      d: `M ${start} ${y1} H ${middle} V ${y2} H ${end}`,
      class: 'signal-line', 'marker-end': 'url(#arrow)',
    }));
  }

  const bus = 315;
  const outputY = 90;
  if (outputs.length === 1) {
    const [x, y] = positions[outputs[0]];
    svg.append(element('path', { d: `M ${x + 23} ${y} H 352`, class: 'signal-line', 'marker-end': 'url(#arrow)' }));
  } else {
    const ys = outputs.map((i) => positions[i][1]);
    for (const i of outputs) {
      const [x, y] = positions[i];
      svg.append(element('path', { d: `M ${x + 23} ${y} H ${bus}`, class: 'signal-line' }));
      svg.append(element('circle', { cx: bus, cy: y, r: 2, class: 'junction' }));
    }
    svg.append(element('path', { d: `M ${bus} ${Math.min(...ys)} V ${Math.max(...ys)}`, class: 'signal-line' }));
    svg.append(element('path', { d: `M ${bus} ${outputY} H 352`, class: 'signal-line', 'marker-end': 'url(#arrow)' }));
  }

  const [fx, fy] = positions[0];
  svg.append(element('path', {
    d: `M ${fx - 10} ${fy - 13} V ${fy - 29} H ${fx + 10} V ${fy - 13}`,
    class: `feedback-line${feedback ? ' enabled' : ''}`, 'marker-end': 'url(#arrow)',
  }));
  svg.append(element('text', { x: fx + 17, y: fy - 20, class: 'feedback-label' }, `FB ${feedback}`));

  positions.forEach(([x, y], i) => {
    const group = element('g', { class: `algorithm-operator${i === selected ? ' selected' : ''}` });
    group.append(element('rect', { x: x - 23, y: y - 13, width: 46, height: 26, rx: 4 }));
    group.append(element('text', { x, y: y + 4, 'text-anchor': 'middle' }, operatorDisplayNames[i]));
    svg.append(group);
  });
  svg.append(element('text', { x: 352, y: outputY + 19, 'text-anchor': 'end', class: 'output-label' }, 'OUT'));
}
