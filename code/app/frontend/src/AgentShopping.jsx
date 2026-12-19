import React, { useRef, useState } from 'react';
import { ArrowRight, Bot, Copy, Plug } from 'lucide-react';

const TOOL_LABELS = {
  search_products: 'Search frames',
  recommend_similar: 'Recommend similar frames',
  recommend_for_you: 'Recommend frames for you',
  try_on_frames: 'Try frames on your portrait',
  get_product_details: 'Open frame details',
  compare_products: 'Compare frames',
  get_cart: 'View shopping bag',
  set_cart_item: 'Update shopping bag',
  set_cart_items: 'Update multiple bag items',
  get_wallet: 'Check credit balance',
  get_delivery_estimate: 'Estimate delivery by PIN code',
  review_checkout: 'Review checkout',
  get_checkout_options: 'List checkout choices',
  draft_address: 'Fill in a delivery address',
  draft_prescription: 'Fill in a prescription',
  prepare_checkout: 'Prepare an order for confirmation',
  propose_frame_purchase: 'Propose a frame and checkout choices',
  get_shopping_action: 'Check confirmation status',
};

const EXAMPLE = 'Find three aviator sunglasses under 6,000 credits and compare their prices and colors.';

function CopyField({ label, value }) {
  const field = useRef(null);
  const [notice, setNotice] = useState('');

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setNotice('Copied.');
    } catch {
      field.current.select();
      field.current.focus();
      setNotice('Selected. Copy it using your browser.');
    }
  }

  return (
    <div className="agent-copy">
      <label>
        {label}
        <input ref={field} readOnly value={value} onFocus={(event) => event.target.select()} />
      </label>
      <button className="secondary" type="button" onClick={copy} aria-label={`Copy ${label.toLowerCase()}`}>
        <Copy size={15} /> Copy
      </button>
      {notice && <span role="status">{notice}</span>}
    </div>
  );
}

export function AgentShopping({ accountReady, user, tools, browserTools, token, busy, onAccountAction }) {
  const [demoError, setDemoError] = useState('');
  const [trying, setTrying] = useState(false);
  const registered = tools.filter((tool) => browserTools[tool.name]?.registered);
  const browserSupported = tools.some((tool) => browserTools[tool.name]?.supported)
    || typeof document.modelContext?.registerTool === 'function';
  const searchRegistered = registered.some((tool) => tool.name === 'search_products');
  const canTry = searchRegistered && typeof document.modelContext?.getTools === 'function'
    && typeof document.modelContext?.executeTool === 'function';

  async function trySearch() {
    setDemoError('');
    setTrying(true);
    try {
      const context = document.modelContext;
      const tool = (await context.getTools()).find(({ name }) => name === 'search_products');
      if (!tool) {
        throw new Error('The browser search tool is unavailable. Reload the page to register it again.');
      }
      const result = await context.executeTool(tool, { query: 'aviator', category: 'sunglasses' });
      if (JSON.parse(result)?.isError) {
        throw new Error('The browser search could not finish. Try again or search the catalog directly.');
      }
    } catch (error) {
      setDemoError(error.message || 'The browser search could not finish.');
    } finally {
      setTrying(false);
    }
  }

  return (
    <div className="agent-panel">
      <p className="agent-intro">Ask an AI agent to find and compare frames. Sign in to let it manage your bag and check your credits.</p>
      <CopyField label="Example prompt" value={EXAMPLE} />

      <section className="agent-section" aria-labelledby="browser-agent-heading">
        <div className="agent-section-title">
          <Bot size={21} aria-hidden="true" />
          <h3 id="browser-agent-heading">Browser agent <span>WebMCP</span></h3>
        </div>
        <p role="status" className={registered.length ? 'agent-ready' : undefined}>
          {registered.length ? `${registered.length} browser tools ready`
            : !accountReady ? 'Checking browser tools…'
              : browserSupported ? 'Browser tools could not be registered.'
                : 'WebMCP is unavailable on this page.'}
        </p>
        {registered.length > 0 ? <p>Keep this tab open while your browser assistant shops. In Brave Leo, look for this tab under <strong>Tools</strong> or attach it with <code>@</code>.</p>
          : accountReady && !browserSupported && <>
            <p>Some public sites enable WebMCP through an Origin Trial. For this local storefront, open
              {' '}<code>brave://flags/#enable-webmcp-testing</code> in Brave or
              {' '}<code>chrome://flags/#enable-webmcp-testing</code> in Chrome. Choose <strong>Enabled</strong>, relaunch the browser, and reopen the storefront.</p>
            <p><a href="https://support.brave.app/hc/en-us/articles/50132604817165-How-do-I-use-Website-Tools-in-Brave-Leo"
              target="_blank" rel="noreferrer">Brave Leo Website Tools help</a></p>
          </>}
        {canTry && <button className="secondary" onClick={trySearch} disabled={trying}>
          {trying ? 'Running browser search…' : 'Try a browser search'} <ArrowRight size={16} />
        </button>}
        {demoError && <p className="status error" role="alert">{demoError}</p>}
      </section>

      <section className="agent-section" aria-labelledby="external-agent-heading">
        <div className="agent-section-title">
          <Plug size={20} aria-hidden="true" />
          <h3 id="external-agent-heading">External agent <span>MCP</span></h3>
        </div>
        <p>Add this URL to an MCP client that supports Streamable HTTP. Catalog tools work as a guest. An OAuth-capable client opens Google sign-in when it first needs your shopping account.</p>
        <CopyField label="MCP server URL" value={`${location.origin}/mcp`} />
        {accountReady && (user ? <>
          <p>Clients without OAuth can use a 24-hour bearer token. Creating a new manual token replaces the previous manual token.</p>
          <div className="inline-actions">
            <button className="secondary" disabled={busy} onClick={() => onAccountAction('create')}>Create access token</button>
            <button className="text-button" disabled={busy} onClick={() => onAccountAction('revoke')}>Revoke all MCP access</button>
          </div>
          {token && <CopyField key={token} label="Bearer token" value={token} />}
        </> : <a className="secondary" href="/auth/google?return_to=/agent-shopping">Sign in to manage MCP access <ArrowRight size={16} /></a>)}
      </section>

      {tools.length > 0 && <section className="agent-section" aria-labelledby="agent-tools-heading">
        <h3 id="agent-tools-heading">Shopping tools</h3>
        <ul className="agent-tool-list">
          {tools.map((tool) => <li key={tool.name}>
            <strong>{TOOL_LABELS[tool.name] || tool.name}</strong><span>{tool.description}</span>
          </li>)}
        </ul>
      </section>}
    </div>
  );
}
