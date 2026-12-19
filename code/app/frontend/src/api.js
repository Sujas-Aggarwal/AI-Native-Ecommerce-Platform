export async function request(path, { body, method = 'GET', signal } = {}) {
  const response = await fetch(path, {
    method,
    signal,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return null;
  const data = await response.json();
  if (!response.ok) {
    const validation = Array.isArray(data.detail) ? data.detail[0] : null;
    const field = validation?.loc?.slice(1).join(' ').replaceAll('_', ' ');
    const message = validation?.msg?.replace(/^Value error, /, '');
    const error = new Error(typeof data.detail === 'string' ? data.detail
      : message ? (field ? `${field} — ${message}` : message) : 'The shop could not complete that request.');
    error.status = response.status;
    throw error;
  }
  return data;
}

export function invokeTool(name, args = {}, { signal } = {}) {
  return request(`/api/tools/${name}`, { method: 'POST', body: args, signal });
}

export const formatCredits = (value) => new Intl.NumberFormat('en-IN').format(value);

export function frameName(frame) {
  const label = [frame.frame_color, frame.frame_shape].filter(Boolean).join(' ');
  if (label) return `${label} ${frame.category === 'sunglasses' ? 'Sunglasses' : 'Frames'}`;
  return frame.category === 'sunglasses' ? 'Sunglasses' : 'Eyeglasses';
}

const restockDate = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeZone: 'Asia/Kolkata' });

export function stockLabel(frame) {
  if (frame.stock_status === 'limited_stock') return 'Limited stock';
  if (frame.availability === 'in_stock') return 'In stock';
  if (frame.availability === 'restocking' && frame.restock_on) {
    return `Out of stock · Restock expected ${restockDate.format(new Date(frame.restock_on))}`;
  }
  return frame.stock_status === 'out_of_stock' || frame.availability === 'out_of_stock' ? 'Out of stock' : '';
}

export async function uploadFile(path, file, { method = 'POST', signal } = {}) {
  const response = await fetch(path, { method, body: file, signal, headers: { 'Content-Type': file.type } });
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.detail || 'The file could not be uploaded.');
    error.status = response.status;
    throw error;
  }
  return data;
}

export async function assistantChat(payload, signal, onEvent) {
  const response = await fetch('/api/assistant/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || 'The assistant could not start.');
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = '';
  let finished = false;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      pending += value;
      const lines = pending.split('\n');
      pending = lines.pop();
      for (const line of lines) {
        if (!line) continue;
        const event = JSON.parse(line);
        if (event.type === 'error') throw new Error(event.text);
        if (event.type === 'message') finished = true;
        onEvent(event);
      }
    }
    if (!finished) throw new Error('The assistant connection ended early. Try again.');
  } finally {
    await reader.cancel().catch(() => {});
  }
}
